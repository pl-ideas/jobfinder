from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import job_board_database_path, load_daily_jobs, parse_daily_database
from jobfinder.discovery import DailyDiscoveryResult, run_daily_discovery
from jobfinder.job_board_site_lists import load_no_auth_sites, move_site_to_auth_required

ProgressCallback = Callable[[str], None]
RefreshAction = Callable[..., DailyDiscoveryResult]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_LIMIT_PER_QUERY = 100
DEFAULT_SEARCH_PAGE_COUNT = 5
_PROGRESS_LIMIT = 40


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
        stop_on_authentication_required=True,
        progress=progress,
    )
    for site in result.authentication_required_sites:
        move_site_to_auth_required(site)
    return result


def load_saved_board_results(output_dir: Path | None = None) -> SavedBoardResults:
    path = job_board_database_path(output_dir=output_dir)
    if not path.exists():
        return SavedBoardResults(path, None, ())

    try:
        payload = parse_daily_database(path)
        generated = payload.get("generatedDate")
        generated_date = str(generated) if generated else None
        jobs = tuple(load_daily_jobs(path))
    except (OSError, json.JSONDecodeError, ValueError) as error:
        return SavedBoardResults(path, None, (), error=str(error))

    return SavedBoardResults(path, generated_date, jobs)


class ResultsApp:
    def __init__(
        self,
        *,
        output_dir: Path | None = None,
        refresh_action: RefreshAction | None = None,
        limit_per_query: int = DEFAULT_LIMIT_PER_QUERY,
        search_page_count: int = DEFAULT_SEARCH_PAGE_COUNT,
    ) -> None:
        self.output_dir = output_dir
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
        return render_results_page(load_saved_board_results(self.output_dir), self.status())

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
        "<tr><td colspan=\"8\">No saved jobs yet.</td></tr>"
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
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ border-bottom: 1px solid #ddd; text-align: left; padding: 8px; vertical-align: top; }}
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
  <p class="meta">Refresh scans the no-auth boards and merges matches into this file. It does not log in or apply.</p>
  <table>
    <thead>
      <tr>
        <th>Rank</th>
        <th>Title</th>
        <th>Company</th>
        <th>Source</th>
        <th>Location</th>
        <th>Work mode</th>
        <th>Classification</th>
        <th>Salary</th>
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


def _job_row(job: DailyJobRecord) -> str:
    title = escape(job.jobTitle or "Untitled")
    href = _safe_href(job.applicationUrl or job.jobUrl)
    title_cell = f'<a href="{escape(href, quote=True)}">{title}</a>' if href else title
    salary = escape(job.salary or "")
    location = escape(job.location or "")
    return (
        "<tr>"
        f"<td>{job.rank}</td>"
        f"<td>{title_cell}</td>"
        f"<td>{escape(job.companyName)}</td>"
        f"<td>{escape(job.source)}</td>"
        f"<td>{location}</td>"
        f"<td>{escape(job.workMode)}</td>"
        f"<td>{escape(job.classification)}</td>"
        f"<td>{salary}</td>"
        "</tr>"
    )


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
