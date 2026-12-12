from __future__ import annotations

import json
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import unquote, urlparse

from jobfinder.board_job_store import BoardJobStore, resolve_board_job_database_path
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import job_board_database_path
from jobfinder.discovery import DailyDiscoveryResult, run_daily_discovery
from jobfinder.job_board_site_lists import load_no_auth_sites

ProgressCallback = Callable[[str], None]
RefreshAction = Callable[..., DailyDiscoveryResult]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_LIMIT_PER_QUERY = 100
DEFAULT_SEARCH_PAGE_COUNT = 5
_PROGRESS_LIMIT = 40
_US_STATES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
    "district of columbia": "DC",
}
_SALARY_UNITS = {
    "YEAR": "annual",
    "HOUR": "hour",
    "MONTH": "month",
    "WEEK": "week",
    "DAY": "day",
}
_POSTING_BOARDS = (
    ("linkedin.com", "LinkedIn"),
    ("dice.com", "Dice"),
    ("ziprecruiter.com", "ZipRecruiter"),
    ("monster.com", "Monster"),
    ("builtin.com", "Built In"),
    ("greenhouse.io", "Greenhouse"),
    ("ashbyhq.com", "Ashby"),
    ("lever.co", "Lever"),
    ("myworkdayjobs.com", "Workday"),
    ("icims.com", "iCIMS"),
    ("smartrecruiters.com", "SmartRecruiters"),
    ("bamboohr.com", "BambooHR"),
    ("breezy.hr", "Breezy"),
    ("zohorecruit.com", "Zoho Recruit"),
    ("applytojob.com", "JazzHR"),
    ("adp.com", "ADP"),
)


@dataclass(frozen=True)
class SavedBoardResults:
    path: Path
    generated_date: str | None
    jobs: tuple[DailyJobRecord, ...]
    error: str | None = None


@dataclass(frozen=True)
class RefreshStatus:
    running: bool
    message: str
    progress: tuple[str, ...]
    error: str | None
    scanned_sites: tuple[str, ...]
    authentication_required_sites: tuple[str, ...]
    failed_sites: tuple[tuple[str, str], ...]
    collected_count: int | None


def refresh_saved_board_jobs(
    *,
    output_dir: Path | None = None,
    database_path: Path | None = None,
    limit_per_query: int = DEFAULT_LIMIT_PER_QUERY,
    search_page_count: int = DEFAULT_SEARCH_PAGE_COUNT,
    progress: ProgressCallback | None = None,
) -> DailyDiscoveryResult:
    """Run the same no-auth board scan as ``discover-job-boards`` and merge stage 1."""
    sites = load_no_auth_sites()
    result = run_daily_discovery(
        output_dir=output_dir,
        limit_per_query=limit_per_query,
        search_page_count=search_page_count,
        source_names=[site.name for site in sites],
        stop_on_authentication_required=False,
        progress=progress,
    )
    store = BoardJobStore(resolve_board_job_database_path(database_path, output_dir))
    store.initialize()
    store.import_json_if_empty(job_board_database_path(output_dir=output_dir))
    store.merge(result.jobs)
    return result


def load_saved_board_results(
    output_dir: Path | None = None,
    *,
    database_path: Path | None = None,
) -> SavedBoardResults:
    path = resolve_board_job_database_path(database_path, output_dir)
    try:
        store = BoardJobStore(path)
        store.initialize()
        store.import_json_if_empty(job_board_database_path(output_dir=output_dir))
        jobs = sort_jobs_by_posted_date(store.list_jobs())
        return SavedBoardResults(path, store.generated_date(), jobs)
    except (OSError, sqlite3.Error, ValueError) as error:
        return SavedBoardResults(path, None, (), error=str(error))


class ResultsApp:
    def __init__(
        self,
        *,
        output_dir: Path | None = None,
        database_path: Path | None = None,
        refresh_action: RefreshAction | None = None,
        limit_per_query: int = DEFAULT_LIMIT_PER_QUERY,
        search_page_count: int = DEFAULT_SEARCH_PAGE_COUNT,
    ) -> None:
        self.output_dir = output_dir
        self.database_path = database_path
        self._refresh_action = refresh_action or refresh_saved_board_jobs
        self._limit_per_query = limit_per_query
        self._search_page_count = search_page_count
        self._lock = threading.Lock()
        self._running = False
        self._message = "Showing saved results."
        self._progress: list[str] = []
        self._error: str | None = None
        self._scanned_sites: tuple[str, ...] = ()
        self._authentication_required_sites: tuple[str, ...] = ()
        self._failed_sites: tuple[tuple[str, str], ...] = ()
        self._collected_count: int | None = None

    def status(self) -> RefreshStatus:
        with self._lock:
            return RefreshStatus(
                running=self._running,
                message=self._message,
                progress=tuple(self._progress),
                error=self._error,
                scanned_sites=self._scanned_sites,
                authentication_required_sites=self._authentication_required_sites,
                failed_sites=self._failed_sites,
                collected_count=self._collected_count,
            )

    def start_refresh(self) -> bool:
        with self._lock:
            if self._running:
                return False
            self._running = True
            self._message = "Starting refresh."
            self._progress.clear()
            self._error = None
            self._scanned_sites = ()
            self._authentication_required_sites = ()
            self._failed_sites = ()
            self._collected_count = None

        threading.Thread(target=self._refresh, name="jobfinder-refresh", daemon=True).start()
        return True

    def page(self) -> str:
        return render_results_page(
            load_saved_board_results(self.output_dir, database_path=self.database_path),
            self.status(),
        )

    def status_json(self) -> str:
        current = self.status()
        return json.dumps(
            {
                "running": current.running,
                "message": current.message,
                "progress": list(current.progress),
                "error": current.error,
            }
        )

    def handler_class(self) -> type[BaseHTTPRequestHandler]:
        app = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                app.handle_get(self)

            def do_POST(self) -> None:  # noqa: N802
                app.handle_post(self)

            def log_message(self, format: str, *args: object) -> None:
                return

        return Handler

    def handle_get(self, request: BaseHTTPRequestHandler) -> None:
        path = urlparse(request.path).path
        if path == "/":
            _send_bytes(request, 200, "text/html; charset=utf-8", self.page().encode("utf-8"))
            return
        if path == "/status":
            _send_bytes(request, 200, "application/json; charset=utf-8", self.status_json().encode("utf-8"))
            return
        _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")

    def handle_post(self, request: BaseHTTPRequestHandler) -> None:
        _discard_body(request)
        path = urlparse(request.path).path
        if path != "/refresh":
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        self.start_refresh()
        request.send_response(303)
        request.send_header("Location", "/")
        request.send_header("Content-Length", "0")
        request.end_headers()

    def _refresh(self) -> None:
        try:
            result = self._refresh_action(
                output_dir=self.output_dir,
                database_path=self.database_path,
                limit_per_query=self._limit_per_query,
                search_page_count=self._search_page_count,
                progress=self._note,
            )
        except Exception as error:  # noqa: BLE001 - the page must report a failed scan instead of dying.
            with self._lock:
                self._error = str(error)
                self._message = f"Refresh failed: {error}"
                self._running = False
            return

        with self._lock:
            self._scanned_sites = tuple(result.scanned_sites)
            self._authentication_required_sites = tuple(result.authentication_required_sites)
            self._failed_sites = tuple(result.failed_sites.items())
            self._collected_count = len(result.jobs)
            self._error = None
            self._message = _finished_message(result)
            self._running = False

    def _note(self, message: str) -> None:
        with self._lock:
            self._progress.append(message)
            if len(self._progress) > _PROGRESS_LIMIT:
                del self._progress[: len(self._progress) - _PROGRESS_LIMIT]
            self._message = message


def serve_results_ui(
    *,
    output_dir: Path | None = None,
    port: int = DEFAULT_PORT,
    host: str = DEFAULT_HOST,
) -> None:
    app = ResultsApp(output_dir=output_dir)
    server = ThreadingHTTPServer((host, port), app.handler_class())
    bound_host, bound_port = server.server_address[:2]
    print(f"Job results: http://{bound_host}:{bound_port}/", flush=True)
    print("Refresh runs the no-auth job-board scan (100 links per page, 5 pages).", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    finally:
        server.server_close()


def render_results_page(results: SavedBoardResults, status: RefreshStatus) -> str:
    title = "Job Finder"
    button = "<button type=\"submit\" disabled>Refresh</button>" if status.running else "<button type=\"submit\">Refresh</button>"
    rows = "\n".join(_job_row(job) for job in results.jobs) or (
        "<tr><td colspan=\"7\">No saved jobs yet.</td></tr>"
    )
    generated = escape(results.generated_date or "unknown")
    database_error = f"<p class=\"error\">{escape(results.error)}</p>" if results.error else ""
    poll = _poll_script() if status.running else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{title}</title>
  <style>
    body {{ font-family: "Segoe UI", sans-serif; margin: 24px; color: #1a1a1a; }}
    h1 {{ font-size: 1.4rem; margin-bottom: 0.2rem; }}
    p, li {{ line-height: 1.4; }}
    form {{ margin: 16px 0; }}
    button {{ font: inherit; padding: 8px 16px; }}
    table {{ border-collapse: collapse; width: 100%; table-layout: fixed; }}
    th, td {{ border-bottom: 1px solid #ddd; text-align: left; padding: 8px; vertical-align: top; }}
    th.posted, td.posted {{ width: 7rem; white-space: nowrap; }}
    th.company, td.company {{ width: 12%; }}
    th.source, td.source {{ width: 12rem; }}
    th.location, td.location {{ width: 16rem; max-width: 16rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    th.mode, td.mode {{ width: 6rem; }}
    th.salary, td.salary {{ width: 11rem; max-width: 11rem; white-space: normal; }}
    th {{ background: #f6f6f6; }}
    a {{ color: #0b4f8a; }}
    .meta, .status {{ color: #333; }}
    .error {{ color: #8a1f1f; }}
  </style>
</head>
<body>
  <h1>{title}</h1>
  <p class="meta">{len(results.jobs)} saved jobs. Updated {generated}.</p>
  <p class="meta">{escape(str(results.path))}</p>
  <p class="status">{escape(status.message)}</p>
  {_status_details(status)}
  {database_error}
  <form method="post" action="/refresh">
    {button}
  </form>
  <p class="meta">Refresh scans the no-auth boards and merges matches into this database. It does not log in or apply.</p>
  <table>
    <thead>
      <tr>
        <th class="posted">Posted</th>
        <th class="title">Title</th>
        <th class="company">Company</th>
        <th class="source">Source</th>
        <th class="location">Location</th>
        <th class="mode">Work mode</th>
        <th class="salary">Salary</th>
      </tr>
    </thead>
    <tbody>
      {rows}
    </tbody>
  </table>
  {poll}
</body>
</html>
"""


def _status_details(status: RefreshStatus) -> str:
    parts: list[str] = []
    if status.scanned_sites:
        parts.append(f"<li>Scanned: {escape(', '.join(status.scanned_sites))}</li>")
    if status.authentication_required_sites:
        names = escape(", ".join(status.authentication_required_sites))
        parts.append(f"<li>Login required, scan stopped: {names}</li>")
    for site, reason in status.failed_sites:
        parts.append(f"<li>Failed {escape(site)}: {escape(reason)}</li>")
    if status.collected_count is not None:
        parts.append(f"<li>Collected this refresh: {status.collected_count}</li>")
    if not parts:
        return ""
    return "<ul>\n" + "\n".join(parts) + "\n</ul>"


def posting_board_name(job: DailyJobRecord) -> str:
    """Return the board that hosts the application, not the board that was scanned."""
    destination = _destination_url(job.applicationUrl or job.jobUrl)
    host = urlparse(destination).netloc.lower().removeprefix("www.")
    for suffix, name in _POSTING_BOARDS:
        if host == suffix or host.endswith(f".{suffix}"):
            return name
    if host:
        return host
    return job.source or "Unknown"


def format_usd_salary(value: str | None) -> str:
    """Show a stored salary string as US dollars."""
    if not value or not value.strip():
        return ""
    text = value.strip()
    currency = re.match(r"^([A-Za-z]{3})\b", text)
    if currency and currency.group(1).upper() != "USD":
        return text

    amounts: list[int | float] = []
    for match in re.finditer(
        r"\$?\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(\.[0-9]+)?\s*(k)?",
        text,
        flags=re.IGNORECASE,
    ):
        number = match.group(1).replace(",", "")
        decimals = match.group(2) or ""
        amount: int | float = float(f"{number}{decimals}") if decimals else int(number)
        if match.group(3):
            amount *= 1000
        amounts.append(amount)
    if not amounts:
        return text

    shown = [_usd_amount(amount) for amount in amounts[:2]]
    if len(shown) == 2 and shown[0] == shown[1]:
        body = shown[0]
    elif len(shown) == 2:
        body = f"{shown[0]} -\n{shown[1]}"
    else:
        body = shown[0]
    unit = _salary_unit(text)
    return f"{body} / {unit}" if unit else body


def posted_on(value: str | None) -> date | None:
    """Return the calendar date the origin site says the job was posted."""
    if not value or not str(value).strip():
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def sort_jobs_by_posted_date(jobs: list[DailyJobRecord] | tuple[DailyJobRecord, ...]) -> tuple[DailyJobRecord, ...]:
    """Newest origin posted date first. Jobs with no posted date stay at the end."""

    def key(job: DailyJobRecord) -> tuple[bool, int, str, str]:
        posted = posted_on(job.datePosted)
        return (
            posted is None,
            -(posted.toordinal()) if posted is not None else 0,
            job.companyName.casefold(),
            job.jobTitle.casefold(),
        )

    return tuple(sorted(jobs, key=key))


def format_posted_date(value: str | None) -> str:
    posted = posted_on(value)
    return f"{posted.month}-{posted.day:02d}-{posted.year}" if posted is not None else ""


def short_location(value: str | None) -> str:
    """Keep the first place, abbreviated, when a job lists several locations."""
    if not value or not value.strip():
        return ""
    places: list[str] = []
    for part in value.split(";"):
        place = _short_place(part)
        if place and place not in places:
            places.append(place)
    if not places:
        return ""
    if len(places) == 1:
        return places[0]
    return f"{places[0]} +{len(places) - 1}"


def _job_row(job: DailyJobRecord) -> str:
    title = escape(job.jobTitle or "Untitled")
    href = _safe_href(job.applicationUrl or job.jobUrl)
    title_cell = f'<a href="{escape(href, quote=True)}">{title}</a>' if href else title
    location = short_location(job.location)
    location_title = f' title="{escape(job.location or "", quote=True)}"' if job.location else ""
    salary = "<br>".join(escape(line) for line in format_usd_salary(job.salary).split("\n"))
    return (
        "<tr>"
        f'<td class="posted">{escape(format_posted_date(job.datePosted))}</td>'
        f'<td class="title">{title_cell}</td>'
        f'<td class="company">{escape(job.companyName)}</td>'
        f'<td class="source">{escape(posting_board_name(job))}</td>'
        f'<td class="location"{location_title}>{escape(location)}</td>'
        f'<td class="mode">{escape(job.workMode)}</td>'
        f'<td class="salary">{salary}</td>'
        "</tr>"
    )


def _usd_amount(amount: int | float) -> str:
    if isinstance(amount, float) and not amount.is_integer():
        return f"${amount:,.2f}"
    return f"${int(amount):,}"


def _salary_unit(text: str) -> str:
    match = re.search(r"\b(YEAR|HOUR|MONTH|WEEK|DAY)\b", text, flags=re.IGNORECASE)
    if match:
        return _SALARY_UNITS[match.group(1).upper()]
    if re.search(r"/hr\b|\bhourly\b|\bper hour\b", text, flags=re.IGNORECASE):
        return "hour"
    if re.search(r"/yr\b|\byearly\b|\bper year\b|\ba year\b", text, flags=re.IGNORECASE):
        return "year"
    return ""


def _short_place(place: str) -> str:
    text = place.strip()
    text = re.sub(r",?\s*(USA|U\.S\.A\.|United States|US|U\.S\.)\s*$", "", text, flags=re.IGNORECASE).strip(" ,")
    if not text:
        return "USA"
    match = re.match(r"^(.*?),\s*([A-Za-z .]+)$", text)
    if match:
        city = match.group(1).strip(" ,")
        region = match.group(2).strip()
        abbreviation = _US_STATES.get(region.casefold())
        if abbreviation:
            return f"{city}, {abbreviation}" if city else abbreviation
        if re.fullmatch(r"[A-Za-z]{2}", region):
            return f"{city}, {region.upper()}" if city else region.upper()
    abbreviation = _US_STATES.get(text.casefold())
    if abbreviation:
        return abbreviation
    return text


def _destination_url(url: str) -> str:
    decoded = unquote(url.strip())
    starts = [match.start() for match in re.finditer(r"https?://", decoded, flags=re.IGNORECASE)]
    if len(starts) >= 2:
        return decoded[starts[-1] :].split()[0].rstrip(").,]")
    return decoded


def _safe_href(url: str) -> str | None:
    parsed = urlparse(url.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return url.strip()
    return None


def _poll_script() -> str:
    return """
<script>
const timer = setInterval(async () => {
  const response = await fetch("/status");
  const status = await response.json();
  const node = document.querySelector(".status");
  if (node) node.textContent = status.message;
  if (!status.running) {
    clearInterval(timer);
    location.reload();
  }
}, 2000);
</script>
"""


def _finished_message(result: DailyDiscoveryResult) -> str:
    scanned = ", ".join(result.scanned_sites) or "none"
    return f"Refresh finished. Collected {len(result.jobs)} jobs. Scanned: {scanned}."


def _discard_body(request: BaseHTTPRequestHandler) -> None:
    length = int(request.headers.get("Content-Length", "0") or 0)
    if length > 0:
        request.rfile.read(length)


def _send_bytes(request: BaseHTTPRequestHandler, status: int, content_type: str, payload: bytes) -> None:
    request.send_response(status)
    request.send_header("Content-Type", content_type)
    request.send_header("Content-Length", str(len(payload)))
    request.send_header("Cache-Control", "no-store")
    request.end_headers()
    request.wfile.write(payload)
