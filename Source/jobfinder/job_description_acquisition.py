from __future__ import annotations

import ipaddress
import json
import re
import socket
import ssl
from http.client import HTTPConnection, HTTPResponse, HTTPSConnection
from dataclasses import dataclass, field
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, unquote, urljoin, urlparse

from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_descriptions import MAX_DESCRIPTION_CHARS, normalize_description_text, sha256_text
from jobfinder.sources.web_boards import JsonLdParser, html_to_text

ACQUISITION_STATUSES = {"complete", "partial", "unavailable", "failed"}
COMPLETENESS_VALUES = {"complete", "partial", "unavailable"}
DEFAULT_TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 1_000_000
MAX_REDIRECTS = 5
READ_CHUNK_BYTES = 64_000
ALLOWED_CONTENT_TYPES = ("text/html", "text/plain", "application/json", "application/ld+json")

FetchFunction = Callable[[str], "FetchResponse"]


class JobDescriptionAcquisitionError(ValueError):
    """Raised when acquisition cannot safely retrieve or parse a source."""


@dataclass(frozen=True)
class FetchResponse:
    url: str
    text: str
    status_code: int = 200
    content_type: str = "text/html"
    final_url: str | None = None


@dataclass(frozen=True)
class AcquisitionResult:
    status: str
    method: str
    original_url: str
    final_url: str
    description_text: str = ""
    completeness: str = "unavailable"
    source_label: str = ""
    warnings: tuple[str, ...] = ()
    diagnostics: dict[str, object] = field(default_factory=dict)

    @property
    def content_sha256(self) -> str | None:
        return sha256_text(self.description_text) if self.description_text else None


def acquire_job_description(
    job: DailyJobRecord,
    *,
    fetcher: FetchFunction | None = None,
) -> AcquisitionResult:
    """Retrieve a job description without using candidate data or AI providers."""

    stored = _stored_discovery_description(job)
    if stored:
        return stored

    candidates = _candidate_urls(job)
    if not candidates:
        return AcquisitionResult(
            status="unavailable",
            method="manual_fallback",
            original_url="",
            final_url="",
            completeness="unavailable",
            source_label=job.source or "Unknown source",
            warnings=("No usable source URL is available for automatic acquisition.",),
        )

    fetch = fetcher or fetch_public_text
    warnings: list[str] = []
    for url in candidates:
        try:
            validate_public_url(url)
        except JobDescriptionAcquisitionError as error:
            warnings.append(str(error))
            continue

        for endpoint in _ats_endpoint_candidates(url):
            try:
                response = fetch(endpoint)
                validate_public_url(response.final_url or response.url)
                result = _extract_ats_response(response, original_url=url, source_label=_source_label(job, endpoint))
                if result.status in {"complete", "partial"}:
                    return result
                warnings.extend(result.warnings)
            except (JobDescriptionAcquisitionError, HTTPError, URLError, OSError, ValueError) as error:
                warnings.append(f"{_host_label(endpoint)} endpoint unavailable: {error}")

        try:
            response = fetch(url)
            validate_public_url(response.final_url or response.url)
        except (JobDescriptionAcquisitionError, HTTPError, URLError, OSError, ValueError) as error:
            warnings.append(f"{_host_label(url)} unavailable: {error}")
            continue

        structured = _extract_json_ld(response, job)
        if structured.status == "complete":
            return structured
        warnings.extend(structured.warnings)

        html_result = _extract_html(response, job)
        if html_result.status in {"complete", "partial"}:
            html_warnings = tuple([*warnings, *html_result.warnings])
            return AcquisitionResult(
                status=html_result.status,
                method=html_result.method,
                original_url=html_result.original_url,
                final_url=html_result.final_url,
                description_text=html_result.description_text,
                completeness=html_result.completeness,
                source_label=html_result.source_label,
                warnings=html_warnings,
                diagnostics=html_result.diagnostics,
            )
        warnings.extend(html_result.warnings)

    return AcquisitionResult(
        status="unavailable",
        method="manual_fallback",
        original_url=candidates[0],
        final_url=candidates[0],
        completeness="unavailable",
        source_label=job.source or "Unknown source",
        warnings=tuple(warnings) or ("No complete public description could be acquired.",),
    )


def fetch_public_text(url: str, *, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, max_bytes: int = MAX_RESPONSE_BYTES) -> FetchResponse:
    current_url = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        validate_public_url(current_url)
        response = _open_public_http_response(current_url, timeout_seconds=timeout_seconds)
        with response:
            status_code = int(response.status)
            if 300 <= status_code < 400:
                location = response.headers.get("location")
                if not location:
                    raise JobDescriptionAcquisitionError("Redirect response did not include a Location header.")
                next_url = urljoin(current_url, location)
                validate_public_url(next_url)
                if redirect_count >= MAX_REDIRECTS:
                    raise JobDescriptionAcquisitionError("Redirect limit exceeded while retrieving description.")
                current_url = next_url
                continue
            if status_code >= 400:
                raise JobDescriptionAcquisitionError(f"Description source returned HTTP {status_code}.")
            content_type = response.headers.get("content-type", "")
            _validate_content_type(content_type)
            body = _read_limited(response, max_bytes=max_bytes)
            return FetchResponse(
                url=url,
                final_url=current_url,
                status_code=status_code,
                content_type=content_type,
                text=body.decode(_charset(content_type), errors="replace"),
            )
    raise JobDescriptionAcquisitionError("Redirect limit exceeded while retrieving description.")


def validate_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise JobDescriptionAcquisitionError("Only http and https description URLs are allowed.")
    if parsed.username or parsed.password:
        raise JobDescriptionAcquisitionError("Description URL must not include credentials.")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise JobDescriptionAcquisitionError("Description URL must include a host.")
    if parsed.port not in {None, 80, 443}:
        raise JobDescriptionAcquisitionError("Description URL uses a disallowed port.")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise JobDescriptionAcquisitionError("Local description URLs are not allowed.")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if _non_public_ip(address):
        raise JobDescriptionAcquisitionError("Private or local network description URLs are not allowed.")


def resolve_public_host(host: str, port: int) -> tuple[str, int]:
    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise JobDescriptionAcquisitionError(f"Could not resolve description host: {host}") from error
    addresses: list[str] = []
    blocked: list[str] = []
    for _family, _type, _proto, _canonname, sockaddr in records:
        address_text = str(sockaddr[0])
        try:
            address = ipaddress.ip_address(address_text)
        except ValueError:
            blocked.append(address_text)
            continue
        if _non_public_ip(address):
            blocked.append(address_text)
            continue
        addresses.append(address_text)
    if blocked:
        raise JobDescriptionAcquisitionError("Description host resolves to a non-public network address.")
    if not addresses:
        raise JobDescriptionAcquisitionError("Description host did not resolve to a public address.")
    return addresses[0], port


class _ResolvedHTTPConnection(HTTPConnection):
    def __init__(self, host: str, port: int, resolved_host: str, timeout: int) -> None:
        super().__init__(host=host, port=port, timeout=timeout)
        self._resolved_host = resolved_host

    def connect(self) -> None:
        self.sock = socket.create_connection((self._resolved_host, self.port), self.timeout, self.source_address)


class _ResolvedHTTPSConnection(HTTPSConnection):
    def __init__(self, host: str, port: int, resolved_host: str, timeout: int) -> None:
        super().__init__(host=host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._resolved_host = resolved_host

    def connect(self) -> None:
        sock = socket.create_connection((self._resolved_host, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def _open_public_http_response(url: str, *, timeout_seconds: int) -> HTTPResponse:
    parsed = urlparse(url)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    resolved_host, resolved_port = resolve_public_host(host, port)
    connection: HTTPConnection
    if parsed.scheme == "https":
        connection = _ResolvedHTTPSConnection(host, resolved_port, resolved_host, timeout_seconds)
    else:
        connection = _ResolvedHTTPConnection(host, resolved_port, resolved_host, timeout_seconds)
    path = parsed.path or "/"
    if parsed.params:
        path += f";{parsed.params}"
    if parsed.query:
        path += f"?{parsed.query}"
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; JobFinder/0.1; +https://local.invalid/jobfinder)",
        "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        "Host": host,
    }
    connection.request("GET", path, headers=headers)
    return connection.getresponse()


def _read_limited(response: HTTPResponse, *, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(READ_CHUNK_BYTES)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise JobDescriptionAcquisitionError("Response exceeds configured size limit.")
        chunks.append(chunk)
    return b"".join(chunks)


def _validate_content_type(content_type: str) -> None:
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type and media_type not in ALLOWED_CONTENT_TYPES:
        raise JobDescriptionAcquisitionError(f"Unsupported description response content type: {media_type}")


def _non_public_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        address.is_private
        or address.is_loopback
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    )


def _stored_discovery_description(job: DailyJobRecord) -> AcquisitionResult | None:
    raw = getattr(job, "description", None)
    if not isinstance(raw, str):
        return None
    description = normalize_description_text(raw)
    if not description:
        return None
    return AcquisitionResult(
        status="complete",
        method="stored_discovery_description",
        original_url=job.jobUrl or job.applicationUrl,
        final_url=job.jobUrl or job.applicationUrl,
        description_text=_bounded(description),
        completeness="complete",
        source_label=job.source or "Stored discovery",
    )


def _candidate_urls(job: DailyJobRecord) -> list[str]:
    urls: list[str] = []
    for raw_url in (job.jobUrl, job.applicationUrl):
        for url in _expanded_url_candidates(raw_url):
            if url and url not in urls:
                urls.append(url)
    return urls


def _expanded_url_candidates(url: str | None) -> list[str]:
    if not url:
        return []
    candidates = [url.strip()]
    parsed = urlparse(url)
    for values in parse_qs(parsed.query).values():
        for value in values:
            decoded = unquote(value)
            if decoded.startswith(("http://", "https://")):
                candidates.append(decoded)
    if parsed.netloc.endswith("doubleclick.net") and parsed.query:
        decoded_query = unquote(parsed.query)
        index = min((pos for pos in (decoded_query.find("http://"), decoded_query.find("https://")) if pos >= 0), default=-1)
        if index >= 0:
            candidates.append(decoded_query[index:])
    return candidates


def _ats_endpoint_candidates(url: str) -> list[str]:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.strip("/")
    parts = path.split("/")
    if host in {"boards.greenhouse.io", "job-boards.greenhouse.io"} and len(parts) >= 3 and parts[-2] == "jobs":
        return [f"https://boards-api.greenhouse.io/v1/boards/{parts[0]}/jobs/{parts[-1]}"]
    if host == "jobs.lever.co" and len(parts) >= 2:
        return [f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}"]
    return []


def _extract_ats_response(response: FetchResponse, *, original_url: str, source_label: str) -> AcquisitionResult:
    payload = json.loads(response.text)
    method = ""
    title = ""
    description = ""
    if "greenhouse" in urlparse(response.url).netloc:
        method = "greenhouse_public_api"
        title = str(payload.get("title") or "").strip()
        description = html_to_text(str(payload.get("content") or ""))
    elif "lever.co" in urlparse(response.url).netloc:
        method = "lever_public_api"
        title = str(payload.get("text") or "").strip()
        description = str(payload.get("descriptionPlain") or "").strip() or html_to_text(str(payload.get("description") or ""))
        lists = payload.get("lists")
        if isinstance(lists, list):
            description = "\n".join([description, *_lever_lists(lists)]).strip()
    if not description:
        return AcquisitionResult("unavailable", method or "ats_public_api", original_url, response.final_url or response.url, source_label=source_label, warnings=("ATS response did not contain description text.",))
    return AcquisitionResult(
        status="complete",
        method=method or "ats_public_api",
        original_url=original_url,
        final_url=response.final_url or response.url,
        description_text=_bounded("\n".join(part for part in (title, description) if part)),
        completeness="complete",
        source_label=source_label,
        diagnostics={"status_code": response.status_code, "content_type": response.content_type},
    )


def _extract_json_ld(response: FetchResponse, job: DailyJobRecord) -> AcquisitionResult:
    for raw_json in JsonLdParser.collect(response.text):
        for item in _flatten_json_ld(raw_json):
            if item.get("@type") != "JobPosting":
                continue
            description = html_to_text(str(item.get("description") or ""))
            if not description:
                continue
            title = str(item.get("title") or job.jobTitle or "").strip()
            return AcquisitionResult(
                status="complete",
                method="schema_org_jobposting",
                original_url=response.url,
                final_url=response.final_url or response.url,
                description_text=_bounded("\n".join(part for part in (title, description) if part)),
                completeness="complete",
                source_label=_source_label(job, response.final_url or response.url),
                diagnostics={"status_code": response.status_code, "content_type": response.content_type},
            )
    return AcquisitionResult("unavailable", "schema_org_jobposting", response.url, response.final_url or response.url, source_label=_source_label(job, response.url), warnings=("No Schema.org JobPosting description was found.",))


def _extract_html(response: FetchResponse, job: DailyJobRecord) -> AcquisitionResult:
    text = _main_text(response.text)
    if not text:
        return AcquisitionResult("unavailable", "html_text", response.url, response.final_url or response.url, source_label=_source_label(job, response.url), warnings=("No readable public HTML description text was found.",))
    warnings = ("Generic HTML extraction should be reviewed for completeness before requirements analysis.",)
    return AcquisitionResult(
        status="partial",
        method="html_text",
        original_url=response.url,
        final_url=response.final_url or response.url,
        description_text=_bounded(text),
        completeness="partial",
        source_label=_source_label(job, response.final_url or response.url),
        warnings=warnings,
        diagnostics={"status_code": response.status_code, "content_type": response.content_type},
    )


def _main_text(page_html: str) -> str:
    cleaned = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page_html)
    for pattern in (
        r"(?is)<main[^>]*>(.*?)</main>",
        r"(?is)<article[^>]*>(.*?)</article>",
        r"(?is)<section[^>]*(?:job|description)[^>]*>(.*?)</section>",
    ):
        match = re.search(pattern, cleaned)
        if match:
            text = html_to_text(match.group(1))
            if _looks_like_description(text):
                return text
    text = html_to_text(cleaned[:200_000])
    return text if _looks_like_description(text) else ""


def _looks_like_description(text: str) -> bool:
    lowered = text.lower()
    return len(text) >= 120 and any(marker in lowered for marker in ("responsibilities", "requirements", "qualifications", "experience", "software", "engineer", "developer"))


def _flatten_json_ld(item: dict[str, object]) -> list[dict[str, object]]:
    graph = item.get("@graph")
    if isinstance(graph, list):
        return [entry for entry in graph if isinstance(entry, dict)]
    return [item]


def _lever_lists(lists: list[object]) -> list[str]:
    sections: list[str] = []
    for item in lists:
        if not isinstance(item, dict):
            continue
        text = html_to_text(str(item.get("text") or ""))
        content = item.get("content")
        bullets = []
        if isinstance(content, str):
            bullets.append(html_to_text(content))
        elif isinstance(content, list):
            bullets.extend(html_to_text(str(entry)) for entry in content)
        section = "\n".join(part for part in [text, *bullets] if part)
        if section:
            sections.append(section)
    return sections


def _bounded(text: str) -> str:
    normalized = normalize_description_text(text)
    return normalized[:MAX_DESCRIPTION_CHARS]


def _charset(content_type: str) -> str:
    match = re.search(r"charset=([\w-]+)", content_type, flags=re.IGNORECASE)
    return match.group(1) if match else "utf-8"


def _source_label(job: DailyJobRecord, url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    return host or job.source or "Unknown source"


def _host_label(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.") or url
