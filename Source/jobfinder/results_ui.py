from __future__ import annotations

import json
import re
import secrets
import sqlite3
import threading
from dataclasses import dataclass, replace
from datetime import date
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlparse

from jobfinder.board_job_store import BoardJobStore, resolve_board_job_database_path
from jobfinder.candidate_matching import (
    CandidateMatchError,
    CandidateMatchReportStore,
    MatchReport,
    candidate_evidence_snapshot,
    generate_match_report,
)
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import job_board_database_path
from jobfinder.discovery import DailyDiscoveryResult, run_daily_discovery
from jobfinder.job_descriptions import (
    AcquisitionAttempt,
    MAX_DESCRIPTION_CHARS,
    DescriptionVersion,
    JobDescriptionError,
    JobDescriptionRecord,
    JobDescriptionStore,
    identity_for_application_url,
    normalize_description_text,
    sha256_text,
)
from jobfinder.job_description_acquisition import AcquisitionResult, FetchFunction, acquire_job_description
from jobfinder.job_requirements import (
    OPERATION_TYPE,
    PRIORITIES,
    REQUIREMENT_CATEGORIES,
    DeterministicMockRequirementsProvider,
    ExtractionUsage,
    MockProviderFailure,
    MockProviderTimeout,
    RequirementAnalysis,
    RequirementAnalysisStore,
    RequirementExtractionResponse,
    RequirementError,
    build_extraction_request,
    requirement_from_form,
)
from jobfinder.job_board_site_lists import load_no_auth_sites
from jobfinder.ai.provider_execution import BackgroundProviderExecutor, ProviderExecutionError, ProviderExecutionStore, ProviderRequestJob
from jobfinder.ai.xai_provider import (
    DirectXaiProvider,
    XAI_DEFAULT_ENDPOINT,
    XAI_DEFAULT_MODEL,
    XAI_PROVIDER_ID,
    XaiModelConfig,
    XaiProviderError,
    new_request_id,
    provider_availability,
)
from jobfinder.profile.store import ProfileStore, default_profile_db_path
from jobfinder.resume_versions import (
    DeterministicMockResumeProvider,
    MockResumeProviderFailure,
    MockResumeProviderTimeout,
    ResumeGenerationError,
    ResumeVersion,
    ResumeVersionStore,
    build_generation_payload,
    build_generation_request,
    current_resume_dependencies,
    render_resume_markdown,
    validate_resume_integrity,
)

ProgressCallback = Callable[[str], None]
RefreshAction = Callable[..., DailyDiscoveryResult]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_LIMIT_PER_QUERY = 100
DEFAULT_SEARCH_PAGE_COUNT = 5
_PROGRESS_LIMIT = 40
_MAX_FORM_BYTES = 250_000
XAI_REQUIREMENTS_AUTHORIZATION = "I authorize one potentially billable xAI requirements extraction request"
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


@dataclass(frozen=True)
class DescriptionContext:
    job_identity: str
    job: DailyJobRecord
    record: JobDescriptionRecord | None
    versions: tuple[DescriptionVersion, ...]
    acquisition_attempts: tuple[AcquisitionAttempt, ...]
    in_current_results: bool
    acquisition_running: bool = False


@dataclass(frozen=True)
class RequirementsContext:
    job_identity: str
    job: DailyJobRecord
    description: JobDescriptionRecord | None
    current_description_version: DescriptionVersion | None
    analysis: RequirementAnalysis | None
    analyses: tuple[RequirementAnalysis, ...]
    status: str
    in_current_results: bool
    provider_jobs: tuple[ProviderRequestJob, ...]
    xai_requirements_enabled: bool
    xai_authorization_id: str | None = None


@dataclass(frozen=True)
class CandidateMatchContext:
    job_identity: str
    job: DailyJobRecord
    current_description_version: DescriptionVersion | None
    approved_analysis: RequirementAnalysis | None
    report: MatchReport | None
    reports: tuple[MatchReport, ...]
    status: str
    in_current_results: bool


@dataclass(frozen=True)
class ResumeContext:
    job_identity: str
    job: DailyJobRecord
    current_description_version: DescriptionVersion | None
    approved_analysis: RequirementAnalysis | None
    current_match_report: MatchReport | None
    resume: ResumeVersion | None
    versions: tuple[ResumeVersion, ...]
    status: str
    in_current_results: bool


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
        profile_database_path: Path | None = None,
        refresh_action: RefreshAction | None = None,
        limit_per_query: int = DEFAULT_LIMIT_PER_QUERY,
        search_page_count: int = DEFAULT_SEARCH_PAGE_COUNT,
        xai_requirements_enabled: bool = False,
        xai_provider_factory: Callable[[XaiModelConfig], DirectXaiProvider] | None = None,
        description_acquisition_fetcher: FetchFunction | None = None,
    ) -> None:
        self.output_dir = output_dir
        self.database_path = database_path
        self.profile_database_path = profile_database_path
        self._refresh_action = refresh_action or refresh_saved_board_jobs
        self._limit_per_query = limit_per_query
        self._search_page_count = search_page_count
        self._xai_requirements_enabled = xai_requirements_enabled
        self._xai_provider_factory = xai_provider_factory
        self._description_acquisition_fetcher = description_acquisition_fetcher
        self._lock = threading.Lock()
        self._running = False
        self._message = "Showing saved results."
        self._progress: list[str] = []
        self._error: str | None = None
        self._scanned_sites: tuple[str, ...] = ()
        self._authentication_required_sites: tuple[str, ...] = ()
        self._failed_sites: tuple[tuple[str, str], ...] = ()
        self._collected_count: int | None = None
        self._description_acquisition_running: set[str] = set()
        self._csrf_token = secrets.token_urlsafe(32)
        self.provider_execution_store.mark_interrupted_running()

    @property
    def csrf_token(self) -> str:
        return self._csrf_token

    @property
    def description_store(self) -> JobDescriptionStore:
        return JobDescriptionStore(resolve_board_job_database_path(self.database_path, self.output_dir))

    @property
    def requirement_store(self) -> RequirementAnalysisStore:
        return RequirementAnalysisStore(resolve_board_job_database_path(self.database_path, self.output_dir))

    @property
    def match_store(self) -> CandidateMatchReportStore:
        return CandidateMatchReportStore(resolve_board_job_database_path(self.database_path, self.output_dir))

    @property
    def resume_store(self) -> ResumeVersionStore:
        return ResumeVersionStore(resolve_board_job_database_path(self.database_path, self.output_dir))

    @property
    def provider_execution_store(self) -> ProviderExecutionStore:
        return ProviderExecutionStore(resolve_board_job_database_path(self.database_path, self.output_dir))

    @property
    def profile_store(self) -> ProfileStore:
        return ProfileStore(self.profile_database_path or default_profile_db_path())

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

    def page(self, query: dict[str, list[str]] | None = None) -> str:
        results = load_saved_board_results(self.output_dir, database_path=self.database_path)
        description_status = _description_statuses(results.jobs, self.description_store)
        requirement_status = _requirement_statuses(results.jobs, self.description_store, self.requirement_store, self.provider_execution_store)
        match_status = _match_statuses(results.jobs, self.description_store, self.requirement_store, self.match_store, self.profile_store)
        resume_status = _resume_statuses(results.jobs, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        return render_results_page(
            results,
            self.status(),
            description_status=description_status,
            requirement_status=requirement_status,
            match_status=match_status,
            resume_status=resume_status,
            workspace_metrics=_workspace_metric_counts(
                results.jobs,
                self.description_store,
                self.requirement_store,
                self.match_store,
                self.resume_store,
                self.profile_store,
            ),
            csrf_token=self._csrf_token,
            query=query or {},
            xai_requirements_enabled=self._xai_requirements_enabled,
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

    def _description_context_for_identity(self, identity: str) -> DescriptionContext | None:
        context = _description_context(identity, self.output_dir, self.database_path, self.description_store)
        if context is None:
            return None
        return replace(context, acquisition_running=self._is_description_acquisition_running(identity))

    def _is_description_acquisition_running(self, identity: str) -> bool:
        with self._lock:
            return identity in self._description_acquisition_running

    def _maybe_start_description_acquisition(self, identity: str) -> None:
        context = _description_context(identity, self.output_dir, self.database_path, self.description_store)
        if context is None:
            return
        if context.record is not None and context.record.current_version is not None:
            return
        if context.acquisition_attempts:
            return
        with self._lock:
            if identity in self._description_acquisition_running:
                return
            self._description_acquisition_running.add(identity)
        threading.Thread(target=self._run_background_description_acquisition, args=(identity,), name=f"description-acquisition-{identity[:8]}", daemon=True).start()

    def _run_background_description_acquisition(self, identity: str) -> None:
        try:
            context = _description_context(identity, self.output_dir, self.database_path, self.description_store)
            if context is None:
                return
            if context.record is not None and context.record.current_version is not None:
                return
            result = acquire_job_description(context.job, fetcher=self._description_acquisition_fetcher)
            self.description_store.save_acquisition_attempt(
                job=context.job,
                status=result.status,
                method=result.method,
                original_url=result.original_url,
                final_url=result.final_url,
                completeness=result.completeness,
                source_label=result.source_label,
                description_text=result.description_text,
                warnings=result.warnings,
                diagnostics=result.diagnostics,
            )
        except (JobDescriptionError, sqlite3.Error, ValueError) as exc:
            context = _description_context(identity, self.output_dir, self.database_path, self.description_store)
            if context is not None:
                self.description_store.save_acquisition_attempt(
                    job=context.job,
                    status="failed",
                    method="automatic_acquisition",
                    original_url=context.job.jobUrl or context.job.applicationUrl,
                    final_url=context.job.jobUrl or context.job.applicationUrl,
                    completeness="unavailable",
                    source_label=context.job.source or "Automatic acquisition",
                    warnings=(str(exc),),
                )
        finally:
            with self._lock:
                self._description_acquisition_running.discard(identity)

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
        parsed = urlparse(request.path)
        path = parsed.path
        if path == "/":
            _send_bytes(request, 200, "text/html; charset=utf-8", self.page(parse_qs(parsed.query, keep_blank_values=True)).encode("utf-8"))
            return
        if path == "/status":
            _send_bytes(request, 200, "application/json; charset=utf-8", self.status_json().encode("utf-8"))
            return
        if path.startswith("/job/"):
            self._handle_job_overview_get(request, path.removeprefix("/job/").strip("/"))
            return
        if path.startswith("/description/"):
            self._handle_description_get(request, path.removeprefix("/description/"))
            return
        if path.startswith("/requirements/"):
            remainder = path.removeprefix("/requirements/").strip("/")
            if remainder.endswith("/status"):
                self._handle_requirements_status_get(request, remainder.removesuffix("/status").strip("/"))
                return
            self._handle_requirements_get(request, remainder)
            return
        if path.startswith("/match/"):
            self._handle_match_get(request, path.removeprefix("/match/"))
            return
        if path.startswith("/resume/"):
            self._handle_resume_get(request, path.removeprefix("/resume/"))
            return
        _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")

    def _handle_job_overview_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        self._maybe_start_description_acquisition(identity)
        requirements = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        if requirements is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        match_context = _candidate_match_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.profile_store)
        resume_context = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        page = render_job_overview_page(requirements, match_context, resume_context)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def handle_post(self, request: BaseHTTPRequestHandler) -> None:
        path = urlparse(request.path).path
        if path == "/refresh":
            form, error = _read_form(request)
            if error:
                _send_bytes(request, 413, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
                return
            if not self._valid_csrf(form):
                _send_bytes(request, 403, "text/plain; charset=utf-8", b"Invalid form token\n")
                return
            self.start_refresh()
            request.send_response(303)
            request.send_header("Location", "/")
            request.send_header("Content-Length", "0")
            request.end_headers()
            return
        if path.startswith("/description/") and path.endswith("/save"):
            self._handle_description_save(request, path.removeprefix("/description/").removesuffix("/save").strip("/"))
            return
        if path.startswith("/description/") and path.endswith("/retrieve"):
            self._handle_description_acquire(request, path.removeprefix("/description/").removesuffix("/retrieve").strip("/"), action_label="Retrieve Job Description")
            return
        if path.startswith("/description/") and path.endswith("/refresh"):
            self._handle_description_acquire(request, path.removeprefix("/description/").removesuffix("/refresh").strip("/"), action_label="Refresh Description")
            return
        if path.startswith("/requirements/") and path.endswith("/analyze"):
            self._handle_requirements_analyze(request, path.removeprefix("/requirements/").removesuffix("/analyze").strip("/"))
            return
        if path.startswith("/requirements/") and path.endswith("/save"):
            self._handle_requirements_save(request, path.removeprefix("/requirements/").removesuffix("/save").strip("/"))
            return
        if path.startswith("/requirements/") and path.endswith("/approve"):
            self._handle_requirements_approve(request, path.removeprefix("/requirements/").removesuffix("/approve").strip("/"))
            return
        if path.startswith("/requirements/") and path.endswith("/cancel"):
            self._handle_requirements_cancel(request, path.removeprefix("/requirements/").removesuffix("/cancel").strip("/"))
            return
        if path.startswith("/match/") and path.endswith("/analyze"):
            self._handle_match_analyze(request, path.removeprefix("/match/").removesuffix("/analyze").strip("/"))
            return
        if path.startswith("/resume/") and path.endswith("/generate"):
            self._handle_resume_generate(request, path.removeprefix("/resume/").removesuffix("/generate").strip("/"))
            return
        if path.startswith("/resume/") and path.endswith("/save"):
            self._handle_resume_save(request, path.removeprefix("/resume/").removesuffix("/save").strip("/"))
            return
        if path.startswith("/resume/") and path.endswith("/approve"):
            self._handle_resume_approve(request, path.removeprefix("/resume/").removesuffix("/approve").strip("/"))
            return
        _discard_body(request)
        _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")

    def _handle_description_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        self._maybe_start_description_acquisition(identity)
        context = self._description_context_for_identity(identity)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        page = render_description_page(context, csrf_token=self._csrf_token)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_description_save(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        form, error = _read_form(request)
        if error:
            context = self._description_context_for_identity(identity)
            if context is None:
                _send_bytes(request, 413, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
                return
            page = render_description_page(context, csrf_token=self._csrf_token, errors=(error,))
            _send_bytes(request, 413, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if not self._valid_csrf(form):
            _send_bytes(request, 403, "text/plain; charset=utf-8", b"Invalid form token\n")
            return
        context = self._description_context_for_identity(identity)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        description = _form_value(form, "description")
        acquisition_method = _form_value(form, "acquisition_method")
        acquisition_source_url = _form_value(form, "acquisition_source_url")
        acquisition_source_label = _form_value(form, "acquisition_source_label")
        acquisition_original_sha256 = _form_value(form, "acquisition_original_sha256")
        try:
            if acquisition_method and acquisition_method != "manual_paste":
                save_method = acquisition_method
                save_label = acquisition_source_label or context.job.source or "Acquired description"
                if acquisition_original_sha256 and sha256_text(normalize_description_text(description)) != acquisition_original_sha256:
                    save_method = "manual_correction"
                    save_label = f"Manual correction from {save_label}"
                result = self.description_store.save_description(
                    job=context.job,
                    description_text=description,
                    acquisition_method=save_method,
                    source_url=acquisition_source_url or context.job.applicationUrl or context.job.jobUrl,
                    source_label=save_label,
                )
            else:
                result = self.description_store.save_manual_description(job=context.job, description_text=description)
        except JobDescriptionError as error:
            refreshed = self._description_context_for_identity(identity) or context
            page = render_description_page(refreshed, csrf_token=self._csrf_token, errors=(str(error),), draft_text=description)
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        except sqlite3.Error:
            refreshed = self._description_context_for_identity(identity) or context
            page = render_description_page(
                refreshed,
                csrf_token=self._csrf_token,
                errors=("The description could not be saved. Please try again.",),
                draft_text=description,
            )
            _send_bytes(request, 500, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = self._description_context_for_identity(identity)
        if refreshed is None:
            _send_bytes(request, 500, "text/plain; charset=utf-8", b"Description saved but could not be reloaded.\n")
            return
        if result.created_new_version:
            message = f"Saved version {result.version.version}."
        else:
            message = f"Content already existed as version {result.version.version}; no duplicate version was created."
        page = render_description_page(refreshed, csrf_token=self._csrf_token, message=message)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_description_acquire(self, request: BaseHTTPRequestHandler, identity: str, *, action_label: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        form, error = _read_form(request)
        if error:
            _send_bytes(request, 413, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        if not self._valid_csrf(form):
            _send_bytes(request, 403, "text/plain; charset=utf-8", b"Invalid form token\n")
            return
        context = self._description_context_for_identity(identity)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        if context.acquisition_running:
            page = render_description_page(context, csrf_token=self._csrf_token, message="Automatic acquisition is already in progress.")
            _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        try:
            result = acquire_job_description(context.job, fetcher=self._description_acquisition_fetcher)
            self.description_store.save_acquisition_attempt(
                job=context.job,
                status=result.status,
                method=result.method,
                original_url=result.original_url,
                final_url=result.final_url,
                completeness=result.completeness,
                source_label=result.source_label,
                description_text=result.description_text,
                warnings=result.warnings,
                diagnostics=result.diagnostics,
            )
        except (JobDescriptionError, sqlite3.Error, ValueError) as exc:
            refreshed = self._description_context_for_identity(identity) or context
            page = render_description_page(refreshed, csrf_token=self._csrf_token, errors=(f"{action_label} failed: {exc}",))
            _send_bytes(request, 500, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = self._description_context_for_identity(identity) or context
        if result.description_text:
            message = f"{action_label} found {result.completeness} content. Review and save it before running requirements extraction."
            page = render_description_page(
                refreshed,
                csrf_token=self._csrf_token,
                message=message,
                draft_text=result.description_text,
                acquisition_result=result,
            )
            _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        errors = result.warnings or ("Automatic acquisition did not find a complete public description. Use manual entry as the fallback.",)
        page = render_description_page(refreshed, csrf_token=self._csrf_token, errors=tuple(errors))
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _valid_csrf(self, form: dict[str, list[str]]) -> bool:
        return _form_value(form, "csrf_token") == self._csrf_token

    def _handle_requirements_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        context = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        page = render_requirements_page(context, csrf_token=self._csrf_token)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_requirements_status_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "application/json; charset=utf-8", b'{"error":"not_found"}')
            return
        context = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled, issue_authorization=False)
        if context is None:
            _send_bytes(request, 404, "application/json; charset=utf-8", b'{"error":"not_found"}')
            return
        body = {
            "status": context.status,
            "jobs": [_provider_job_status(job) for job in context.provider_jobs],
            "terminal": not any(job.status in {"queued", "running"} for job in context.provider_jobs),
            "latest_analysis_id": context.analysis.id if context.analysis is not None else None,
        }
        _send_bytes(request, 200, "application/json; charset=utf-8", json.dumps(body).encode("utf-8"))

    def _handle_requirements_analyze(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._requirements_post_context(request, identity)
        if context is None:
            return
        if error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(error,))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if context.current_description_version is None:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("A saved job description is required before requirements can be analyzed.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        provider_choice = _form_value(form, "provider") or "mock"
        if provider_choice == XAI_PROVIDER_ID:
            self._enqueue_xai_requirements(request, identity, context, form)
            return
        if provider_choice != "mock":
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("Unsupported requirements provider selection.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        request_payload = build_extraction_request(
            job_identity=identity,
            description_version=context.current_description_version,
            job_title=context.job.jobTitle,
            company_name=context.job.companyName,
        )
        provider = DeterministicMockRequirementsProvider()
        try:
            response = provider.extract(request_payload)
            result = self.requirement_store.save_response(request=request_payload, response=response)
            message = f"Saved mock analysis version {result.analysis.version}."
        except (MockProviderFailure, MockProviderTimeout, RequirementError) as provider_error:
            result = self.requirement_store.save_failed_extraction(
                request=request_payload,
                provider_id=provider.provider_id,
                error=str(provider_error),
            )
            message = f"Mock extraction failed and was recorded as analysis version {result.analysis.version}."
        refreshed = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        page = render_requirements_page(refreshed or context, csrf_token=self._csrf_token, message=message)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _enqueue_xai_requirements(self, request: BaseHTTPRequestHandler, identity: str, context: RequirementsContext, form: dict[str, list[str]]) -> None:
        if not self._xai_requirements_enabled:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("Live xAI requirements extraction is disabled until explicit production activation is authorized.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if _form_value(form, "xai_authorization") != XAI_REQUIREMENTS_AUTHORIZATION:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("The live xAI authorization phrase did not match.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if not _form_value(form, "xai_authorization_id"):
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("The live xAI authorization transaction is missing. Reload the page and authorize again."))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        current = context.current_description_version
        if current is None:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("A saved job description is required before requirements can be analyzed.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        config = _xai_requirements_config(live_enabled=True)
        dependencies = _requirements_dependencies(identity, current)
        result = self.provider_execution_store.enqueue(
            request_id=new_request_id("requirements"),
            operation_type=OPERATION_TYPE,
            provider_id=XAI_PROVIDER_ID,
            model_id=config.model_id,
            dependencies=dependencies,
            model_config=config.public_dict(),
            authorization_id=_form_value(form, "xai_authorization_id"),
        )
        started = BackgroundProviderExecutor(self.provider_execution_store, self._run_provider_job).start_once()
        refreshed = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        if result.created_new_job:
            message = f"Queued xAI requirements extraction job {result.job.request_id}."
        else:
            message = f"An active xAI requirements extraction already exists with status {result.job.status}."
        if started:
            message += " Background execution started."
        page = render_requirements_page(refreshed or context, csrf_token=self._csrf_token, message=message)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _run_provider_job(self, job: ProviderRequestJob) -> tuple[dict[str, object], dict[str, object], str | None, int | None]:
        if job.operation_type != OPERATION_TYPE or job.provider_id != XAI_PROVIDER_ID:
            raise RequirementError("Unsupported provider execution job.")
        dependencies = job.dependencies_json
        identity = str(dependencies.get("job_identity") or "")
        description_id = int(dependencies.get("description_version_id") or 0)
        description_hash = str(dependencies.get("description_content_sha256") or "")
        record = self.description_store.get(identity)
        versions = self.description_store.list_versions(identity)
        description = next((version for version in versions if version.id == description_id), None)
        if record is None or description is None:
            raise RequirementError("Provider job description dependency could not be loaded.")
        if description.content_sha256 != description_hash:
            raise RequirementError("Provider job description dependency hash changed.")
        request_payload = build_extraction_request(
            job_identity=identity,
            description_version=description,
            job_title=record.job_title,
            company_name=record.company_name,
            timeout_seconds=float(job.model_config_json.get("request_timeout_seconds") or 900),
            request_id=job.request_id,
        )
        config = _xai_requirements_config(live_enabled=self._xai_requirements_enabled)
        provider = self._xai_provider_factory(config) if self._xai_provider_factory is not None else DirectXaiProvider(config=config)
        response = provider.extract_requirements(request_payload)
        latest = self.provider_execution_store.latest_for_request(job.request_id)
        if latest is not None and latest.status in {"cancelled", "interrupted"}:
            raise XaiProviderError("cancellation", "Provider operation was cancelled locally before result persistence.")
        result = self.requirement_store.save_response(request=request_payload, response=response)
        usage = _provider_usage(response)
        estimated_cost = _provider_estimated_cost(response)
        return usage, estimated_cost, "requirements_analysis", result.analysis.id

    def _handle_requirements_save(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._requirements_post_context(request, identity)
        if context is None:
            return
        if error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(error,))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if context.analysis is None or context.current_description_version is None:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("Run mock extraction before saving a review.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        try:
            requirements = _requirements_from_form(form)
            result = self.requirement_store.save_human_revision(
                base=context.analysis,
                description_text=context.current_description_version.description_text,
                requirements=requirements,
            )
            message = (
                f"Saved reviewed analysis version {result.analysis.version}."
                if result.created_new_version
                else f"Reviewed content already exists as analysis version {result.analysis.version}; no duplicate was created."
            )
        except (RequirementError, ValueError) as save_error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(str(save_error),))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        page = render_requirements_page(refreshed or context, csrf_token=self._csrf_token, message=message)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_requirements_approve(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._requirements_post_context(request, identity)
        if context is None:
            return
        if error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(error,))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if context.current_description_version is None:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=("A current job description is required before approval.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        try:
            analysis_id = int(_form_value(form, "analysis_id"))
            approved = self.requirement_store.approve(analysis_id, current_description_version=context.current_description_version)
        except (ValueError, RequirementError) as approve_error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(str(approve_error),))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        page = render_requirements_page(refreshed or context, csrf_token=self._csrf_token, message=f"Approved analysis version {approved.version}.")
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_requirements_cancel(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._requirements_post_context(request, identity)
        if context is None:
            return
        if error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(error,))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        try:
            job_id = int(_form_value(form, "job_id"))
            cancelled = self.provider_execution_store.cancel(job_id)
        except (ValueError, ProviderExecutionError) as cancel_error:
            page = render_requirements_page(context, csrf_token=self._csrf_token, errors=(str(cancel_error),))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        page = render_requirements_page(refreshed or context, csrf_token=self._csrf_token, message=f"Marked provider job {cancelled.request_id} as cancelled locally.")
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _requirements_post_context(
        self,
        request: BaseHTTPRequestHandler,
        identity: str,
    ) -> tuple[RequirementsContext | None, dict[str, list[str]], str | None]:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return None, {}, "Not found."
        form, error = _read_form(request)
        context = _requirements_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.provider_execution_store, self._xai_requirements_enabled)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return None, form, "Unknown job identity."
        if error:
            return context, form, error
        if not self._valid_csrf(form):
            return context, form, "Invalid form token."
        return context, form, None

    def _handle_match_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        context = _candidate_match_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.profile_store)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        page = render_candidate_match_page(context, csrf_token=self._csrf_token)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_match_analyze(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        form, error = _read_form(request)
        context = _candidate_match_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.profile_store)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        if error or not self._valid_csrf(form):
            page = render_candidate_match_page(context, csrf_token=self._csrf_token, errors=(error or "Invalid form token.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        if context.current_description_version is None or context.approved_analysis is None:
            page = render_candidate_match_page(context, csrf_token=self._csrf_token, errors=("A current approved requirements analysis is required before matching.",))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        try:
            report = generate_match_report(
                job_identity=identity,
                description_version=context.current_description_version,
                requirements_analysis=context.approved_analysis,
                profile_store=self.profile_store,
            )
            result = self.match_store.save_report(report)
            message = (
                f"Saved candidate match report version {result.report.version}."
                if result.created_new_version
                else f"Current candidate match already exists as version {result.report.version}; no duplicate was created."
            )
        except (CandidateMatchError, sqlite3.Error) as match_error:
            page = render_candidate_match_page(context, csrf_token=self._csrf_token, errors=(str(match_error),))
            _send_bytes(request, 400, "text/html; charset=utf-8", page.encode("utf-8"))
            return
        refreshed = _candidate_match_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.profile_store)
        page = render_candidate_match_page(refreshed or context, csrf_token=self._csrf_token, message=message)
        _send_bytes(request, 200, "text/html; charset=utf-8", page.encode("utf-8"))

    def _handle_resume_get(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return
        context = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return
        _send_bytes(request, 200, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token).encode("utf-8"))

    def _handle_resume_generate(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._resume_post_context(request, identity)
        if context is None:
            return
        if error:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(error,)).encode("utf-8"))
            return
        if context.current_description_version is None or context.approved_analysis is None or context.current_match_report is None:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=("Current description, approved requirements, and current match report are required.",)).encode("utf-8"))
            return
        try:
            payload = build_generation_payload(self.profile_store, context.current_match_report)
            request_payload = build_generation_request(
                job_identity=identity,
                description_version=context.current_description_version,
                requirements_analysis=context.approved_analysis,
                match_report=context.current_match_report,
                payload=payload,
            )
            response = DeterministicMockResumeProvider().generate(request_payload)
            validation = validate_resume_integrity(response.resume, payload)
            result = self.resume_store.save_generated(request=request_payload, response=response, validation=validation)
            message = f"Saved mock resume version {result.version.version}." if result.created_new_version else f"Current resume already exists as version {result.version.version}; no duplicate was created."
        except (ResumeGenerationError, MockResumeProviderFailure, MockResumeProviderTimeout, sqlite3.Error) as generation_error:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(str(generation_error),)).encode("utf-8"))
            return
        refreshed = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        _send_bytes(request, 200, "text/html; charset=utf-8", render_resume_page(refreshed or context, csrf_token=self._csrf_token, message=message).encode("utf-8"))

    def _handle_resume_save(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._resume_post_context(request, identity)
        if context is None:
            return
        if error or context.resume is None:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(error or "Generate a resume before saving edits.",)).encode("utf-8"))
            return
        try:
            resume = json.loads(_form_value(form, "resume_json"))
            payload = build_generation_payload(self.profile_store, context.current_match_report)  # type: ignore[arg-type]
            validation = validate_resume_integrity(resume, payload)
            result = self.resume_store.save_human_edit(base=context.resume, resume=resume, validation=validation)
            message = f"Saved edited resume version {result.version.version}." if result.created_new_version else f"Edited content already exists as version {result.version.version}; no duplicate was created."
        except (ValueError, TypeError, ResumeGenerationError, sqlite3.Error) as save_error:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(str(save_error),)).encode("utf-8"))
            return
        refreshed = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        _send_bytes(request, 200, "text/html; charset=utf-8", render_resume_page(refreshed or context, csrf_token=self._csrf_token, message=message).encode("utf-8"))

    def _handle_resume_approve(self, request: BaseHTTPRequestHandler, identity: str) -> None:
        context, form, error = self._resume_post_context(request, identity)
        if context is None:
            return
        if error:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(error,)).encode("utf-8"))
            return
        dependencies = current_resume_dependencies(context.current_description_version, context.approved_analysis, context.current_match_report)
        try:
            version_id = int(_form_value(form, "resume_version_id"))
            approved = self.resume_store.approve(version_id, current_dependencies=dependencies or {})
        except (ValueError, ResumeGenerationError, sqlite3.Error) as approve_error:
            _send_bytes(request, 400, "text/html; charset=utf-8", render_resume_page(context, csrf_token=self._csrf_token, errors=(str(approve_error),)).encode("utf-8"))
            return
        refreshed = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        _send_bytes(request, 200, "text/html; charset=utf-8", render_resume_page(refreshed or context, csrf_token=self._csrf_token, message=f"Approved resume version {approved.version}.").encode("utf-8"))

    def _resume_post_context(self, request: BaseHTTPRequestHandler, identity: str) -> tuple[ResumeContext | None, dict[str, list[str]], str | None]:
        if not _valid_identity(identity):
            _send_bytes(request, 404, "text/plain; charset=utf-8", b"Not found\n")
            return None, {}, "Not found."
        form, error = _read_form(request)
        context = _resume_context(identity, self.output_dir, self.database_path, self.description_store, self.requirement_store, self.match_store, self.resume_store, self.profile_store)
        if context is None:
            _send_bytes(request, 404, "text/html; charset=utf-8", _not_found_page("Unknown job identity.").encode("utf-8"))
            return None, form, "Unknown job identity."
        if error:
            return context, form, error
        if not self._valid_csrf(form):
            return context, form, "Invalid form token."
        return context, form, None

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
    xai_requirements_enabled: bool = False,
) -> None:
    app = ResultsApp(output_dir=output_dir, xai_requirements_enabled=xai_requirements_enabled)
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


def render_results_page(
    results: SavedBoardResults,
    status: RefreshStatus,
    *,
    description_status: dict[str, bool] | None = None,
    requirement_status: dict[str, str] | None = None,
    match_status: dict[str, str] | None = None,
    resume_status: dict[str, str] | None = None,
    workspace_metrics: dict[str, int | str] | None = None,
    csrf_token: str = "",
    query: dict[str, list[str]] | None = None,
    xai_requirements_enabled: bool = False,
) -> str:
    title = "Jobs"
    button = "<button type=\"submit\" disabled>Find New Jobs</button>" if status.running else "<button type=\"submit\">Find New Jobs</button>"
    statuses = description_status or {}
    requirement_statuses = requirement_status or {}
    match_statuses = match_status or {}
    resume_statuses = resume_status or {}
    query = query or {}
    filtered = _filter_jobs(results.jobs, statuses, requirement_statuses, match_statuses, resume_statuses, query)
    page_size = _positive_int(_query_value(query, "page_size"), 25, allowed={1, 10, 25, 50, 100})
    page_number = max(_positive_int(_query_value(query, "page"), 1), 1)
    total_pages = max((len(filtered) + page_size - 1) // page_size, 1)
    page_number = min(page_number, total_pages)
    start = (page_number - 1) * page_size
    page_jobs = filtered[start : start + page_size]
    rows = "\n".join(_job_row(job, statuses, requirement_statuses, match_statuses, resume_statuses) for job in page_jobs) or (
        "<tr><td colspan=\"6\">No jobs match the current filters.</td></tr>"
    )
    generated = results.generated_date or "unknown"
    database_error = f"<p class=\"error\">{escape(results.error)}</p>" if results.error else ""
    poll = _poll_script() if status.running else ""
    metrics = workspace_metrics or _workspace_metrics(results.jobs, statuses, requirement_statuses, match_statuses, resume_statuses)
    body = f"""
  <section class="toolbar">
    <div>
      <p class="eyebrow">Application workspace</p>
      <h1>Saved jobs</h1>
      <p class="muted">Updated {escape(generated)}. Find New Jobs scans no-auth boards and never logs in or applies.</p>
    </div>
    <form method="post" action="/refresh">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
      {button}
    </form>
  </section>
  <p class="status">{escape(status.message)}</p>
  {_status_details(status)}
  {database_error}
  {_metric_cards(metrics)}
  {_jobs_filter_form(query, results.jobs, statuses, requirement_statuses, match_statuses, resume_statuses)}
  <div class="table-card">
    <table class="jobs-table">
      <thead>
        <tr>
          <th class="job-primary">Job</th>
          <th>Posted</th>
          <th>Location</th>
          <th>Salary</th>
          <th>Workflow</th>
          <th>Action</th>
        </tr>
      </thead>
      <tbody>{rows}</tbody>
    </table>
  </div>
  <div class="pagination">
    <span>Showing {start + 1 if filtered else 0}-{min(start + page_size, len(filtered))} of {len(filtered)}</span>
    {_pagination_link(query, page_number - 1, "Previous", page_number <= 1)}
    <span>Page {page_number} of {total_pages}</span>
    {_pagination_link(query, page_number + 1, "Next", page_number >= total_pages)}
  </div>
  {_ai_settings_panel(xai_requirements_enabled)}
  {poll}
"""
    return _app_shell(title, "jobs", body)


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


def _ai_settings_panel(xai_requirements_enabled: bool) -> str:
    config = _xai_requirements_config(live_enabled=xai_requirements_enabled)
    availability = provider_availability(config)
    enabled_label = "Enabled" if xai_requirements_enabled else "Disabled by default"
    enabled_class = "ready" if xai_requirements_enabled else "blocked"
    provider_status = _presentation_label(str(availability.get("status") or "unknown"))
    provider_class = "ready" if availability.get("live_enabled") else "neutral"
    activation_note = (
        "Live xAI requirements extraction is available only after explicit app-level activation and per-request authorization."
        if xai_requirements_enabled
        else "Live xAI requirements extraction remains unavailable in the UI until the application is explicitly started with provider execution enabled."
    )
    return f"""
  <section class="section-card" id="ai-settings">
    <p class="eyebrow">AI settings</p>
    <h2>Provider configuration</h2>
    <p>{_status_pill(enabled_label, enabled_class)} {_status_pill(provider_status, provider_class)}</p>
    <div class="grid">
      <div>
        <p><strong>Requirements provider:</strong> {escape(XAI_PROVIDER_ID)}</p>
        <p><strong>Endpoint:</strong> <code>{escape(config.endpoint)}</code></p>
        <p><strong>Model:</strong> {escape(config.model_id)}</p>
      </div>
      <div>
        <p><strong>Reasoning:</strong> {escape(config.reasoning_effort)}</p>
        <p><strong>Max output:</strong> {config.max_output_tokens} tokens</p>
        <p><strong>Estimate threshold:</strong> ${config.request_budget_usd:.2f}</p>
      </div>
    </div>
    <p class="meta">{escape(activation_note)} The threshold is an application estimate, not a provider spending cap.</p>
    <details>
      <summary>Technical Details</summary>
      <dl>
        <dt>Connect timeout</dt><dd><code>{config.connect_timeout_seconds} seconds</code></dd>
        <dt>Response socket timeout</dt><dd><code>{config.request_timeout_seconds} seconds</code></dd>
        <dt>Attempts</dt><dd><code>{config.max_attempts}</code></dd>
        <dt>Tools</dt><dd><code>disabled</code></dd>
        <dt>Parallel tool calls</dt><dd><code>disabled</code></dd>
        <dt>store</dt><dd><code>false</code></dd>
      </dl>
    </details>
  </section>
"""


def _app_shell(title: str, active: str, body: str, *, extra_head: str = "") -> str:
    return f"""<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <script>{_theme_bootstrap_script()}</script>
  {extra_head}
  <title>{escape(title)} - Job Finder</title>
  <style>{_design_css()}</style>
</head>
<body>
  <div class="app-shell">
    <aside class="sidebar">
      <a class="brand" href="/">Job Finder</a>
      <nav>
        <a class="nav-link {'active' if active == 'jobs' else ''}" href="/">Jobs</a>
        <a class="nav-link" href="/#ai-settings">AI settings</a>
      </nav>
      <section class="theme-selector" aria-label="Theme preference">
        <p class="theme-label">Theme</p>
        <div class="theme-options" role="group" aria-label="Theme preference">
          <button type="button" class="theme-button" data-theme-choice="dark" aria-label="Use dark theme">☾ Dark</button>
          <button type="button" class="theme-button" data-theme-choice="light" aria-label="Use light theme">☼ Light</button>
          <button type="button" class="theme-button" data-theme-choice="system" aria-label="Use system theme">◐ System</button>
        </div>
      </section>
    </aside>
    <main class="main-content">{body}</main>
  </div>
  <script>{_theme_control_script()}</script>
</body>
</html>
"""


def _theme_bootstrap_script() -> str:
    return """
(function () {
  try {
    var key = "jobfinder.theme";
    var stored = localStorage.getItem(key);
    var preference = ["dark", "light", "system"].indexOf(stored) >= 0 ? stored : "dark";
    var systemDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
    var resolved = preference === "system" ? (systemDark ? "dark" : "light") : preference;
    document.documentElement.dataset.themePreference = preference;
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
  } catch (_error) {
    document.documentElement.dataset.themePreference = "dark";
    document.documentElement.dataset.theme = "dark";
    document.documentElement.style.colorScheme = "dark";
  }
}());
"""


def _theme_control_script() -> str:
    return """
(function () {
  var key = "jobfinder.theme";
  var choices = ["dark", "light", "system"];
  var media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;

  function storedPreference() {
    try {
      var stored = localStorage.getItem(key);
      return choices.indexOf(stored) >= 0 ? stored : "dark";
    } catch (_error) {
      return "dark";
    }
  }

  function applyTheme(preference) {
    var systemDark = media ? media.matches : true;
    var resolved = preference === "system" ? (systemDark ? "dark" : "light") : preference;
    document.documentElement.dataset.themePreference = preference;
    document.documentElement.dataset.theme = resolved;
    document.documentElement.style.colorScheme = resolved;
    document.querySelectorAll("[data-theme-choice]").forEach(function (button) {
      var active = button.getAttribute("data-theme-choice") === preference;
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  document.querySelectorAll("[data-theme-choice]").forEach(function (button) {
    button.addEventListener("click", function () {
      var preference = button.getAttribute("data-theme-choice") || "dark";
      if (choices.indexOf(preference) < 0) {
        preference = "dark";
      }
      try {
        localStorage.setItem(key, preference);
      } catch (_error) {
        // Keep the page usable when browser storage is unavailable.
      }
      applyTheme(preference);
    });
  });

  if (media) {
    var listener = function () {
      if (storedPreference() === "system") {
        applyTheme("system");
      }
    };
    if (media.addEventListener) {
      media.addEventListener("change", listener);
    } else if (media.addListener) {
      media.addListener(listener);
    }
  }
  applyTheme(storedPreference());
}());
"""


def _design_css() -> str:
    return """
:root {
  color-scheme: light;
  --app-bg: #f5f7fb;
  --sidebar-bg: #0f172a;
  --surface: #ffffff;
  --surface-elevated: #ffffff;
  --surface-hover: #f8fafc;
  --surface-subtle: #f8fafc;
  --text-primary: #172033;
  --text-secondary: #526070;
  --text-muted: #64748b;
  --border: #d9e0ea;
  --divider: #e2e8f0;
  --primary: #1d4ed8;
  --primary-hover: #1e40af;
  --primary-contrast: #ffffff;
  --secondary-button-bg: #ffffff;
  --secondary-button-text: #1d4ed8;
  --secondary-button-border: #bfdbfe;
  --link: #1d4ed8;
  --link-hover: #1e40af;
  --focus: #2563eb;
  --disabled-bg: #eef2f7;
  --disabled-text: #94a3b8;
  --input-bg: #ffffff;
  --input-text: #172033;
  --input-border: #cbd5e1;
  --table-header-bg: #f8fafc;
  --table-row-hover: #f8fafc;
  --success: #166534;
  --warning: #92400e;
  --error: #991b1b;
  --neutral: #475569;
  --success-bg: #ecfdf5;
  --success-border: #bbf7d0;
  --warning-bg: #fffbeb;
  --warning-border: #fde68a;
  --error-bg: #fef2f2;
  --error-border: #fecaca;
  --pending-bg: #eff6ff;
  --pending-border: #bfdbfe;
  --outdated-bg: #fff7ed;
  --outdated-text: #9a3412;
  --outdated-border: #fed7aa;
  --code-bg: #f8fafc;
  --code-text: #172033;
  --technical-bg: #ffffff;
  --resume-page-bg: #ffffff;
  --resume-page-text: #111827;
  --shadow-soft: 0 1px 2px rgba(15, 23, 42, 0.06);
  --sidebar-text: #f8fafc;
  --sidebar-muted: #cbd5e1;
  --sidebar-hover: #1e293b;
  --sidebar-active: #1e293b;
}
html[data-theme="dark"] {
  color-scheme: dark;
  --app-bg: #0d1117;
  --sidebar-bg: #010409;
  --surface: #161b22;
  --surface-elevated: #1c2128;
  --surface-hover: #21262d;
  --surface-subtle: #0d1117;
  --text-primary: #e6edf3;
  --text-secondary: #9da7b3;
  --text-muted: #7d8590;
  --border: #30363d;
  --divider: #30363d;
  --primary: #2563eb;
  --primary-hover: #3b82f6;
  --primary-contrast: #ffffff;
  --secondary-button-bg: #1c2128;
  --secondary-button-text: #58a6ff;
  --secondary-button-border: #30363d;
  --link: #58a6ff;
  --link-hover: #79c0ff;
  --focus: #58a6ff;
  --disabled-bg: #21262d;
  --disabled-text: #6e7681;
  --input-bg: #0d1117;
  --input-text: #e6edf3;
  --input-border: #30363d;
  --table-header-bg: #1c2128;
  --table-row-hover: #21262d;
  --success: #3fb950;
  --warning: #d29922;
  --error: #f85149;
  --neutral: #9da7b3;
  --success-bg: #12331f;
  --success-border: #238636;
  --warning-bg: #3d2f12;
  --warning-border: #9e6a03;
  --error-bg: #3c1518;
  --error-border: #da3633;
  --pending-bg: #0d2d57;
  --pending-border: #1f6feb;
  --outdated-bg: #3b230d;
  --outdated-text: #f0b72f;
  --outdated-border: #9e6a03;
  --code-bg: #0d1117;
  --code-text: #e6edf3;
  --technical-bg: #0d1117;
  --resume-page-bg: #ffffff;
  --resume-page-text: #111827;
  --shadow-soft: none;
  --sidebar-text: #e6edf3;
  --sidebar-muted: #9da7b3;
  --sidebar-hover: #21262d;
  --sidebar-active: #1f6feb;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: "Segoe UI", system-ui, -apple-system, sans-serif; color: var(--text-primary); background: var(--app-bg); }
a { color: var(--link); text-decoration: none; }
a:hover { text-decoration: underline; }
button, .button { border: 1px solid var(--primary); border-radius: 8px; background: var(--primary); color: var(--primary-contrast); padding: 0.55rem 0.9rem; font: inherit; cursor: pointer; display: inline-block; text-align: center; }
button:hover, .button:hover { background: var(--primary-hover); border-color: var(--primary-hover); text-decoration: none; }
button[disabled], input[disabled], select[disabled], textarea[disabled] { background: var(--disabled-bg); color: var(--disabled-text); border-color: var(--border); cursor: not-allowed; opacity: 1; }
input, select, textarea { border: 1px solid var(--input-border); border-radius: 8px; padding: 0.55rem 0.65rem; font: inherit; background: var(--input-bg); color: var(--input-text); }
input:focus-visible, select:focus-visible, textarea:focus-visible, button:focus-visible, a:focus-visible, summary:focus-visible { outline: 2px solid var(--focus); outline-offset: 2px; }
textarea { width: 100%; }
.description-preview { background: var(--surface-elevated); border: 1px solid var(--border); border-radius: 12px; padding: 1rem; line-height: 1.55; margin: 0.75rem 0 1rem; white-space: normal; }
.description-preview h3 { margin: 1rem 0 0.35rem; }
.description-preview p { margin: 0.45rem 0; }
.description-preview ul { margin: 0.45rem 0 0.75rem; padding-left: 1.35rem; }
.description-editor { min-height: 420px; resize: vertical; line-height: 1.45; }
table { border-collapse: collapse; width: 100%; }
th, td { border-bottom: 1px solid var(--border); text-align: left; padding: 0.8rem; vertical-align: top; }
th { color: var(--text-muted); font-size: 0.8rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; background: var(--table-header-bg); }
tbody tr:hover { background: var(--table-row-hover); }
code, pre { background: var(--code-bg); color: var(--code-text); border: 1px solid var(--border); border-radius: 6px; }
code { padding: 0.1rem 0.25rem; }
pre { padding: 0.85rem; overflow-x: auto; }
.app-shell { display: grid; grid-template-columns: 240px minmax(0, 1fr); min-height: 100vh; }
.sidebar { background: var(--sidebar-bg); color: var(--sidebar-text); padding: 1.25rem; display: flex; flex-direction: column; gap: 1rem; }
.brand { display: block; color: var(--sidebar-text); font-weight: 700; font-size: 1.1rem; margin-bottom: 0.5rem; }
.nav-link { display: block; color: var(--sidebar-muted); padding: 0.65rem 0.75rem; border-radius: 8px; margin-bottom: 0.25rem; }
.nav-link.active, .nav-link:hover { background: var(--sidebar-hover); color: var(--sidebar-text); text-decoration: none; }
.nav-link.active { box-shadow: inset 3px 0 0 var(--sidebar-active); }
.theme-selector { margin-top: auto; border-top: 1px solid var(--border); padding-top: 1rem; }
.theme-label { color: var(--sidebar-muted); font-size: 0.78rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; margin: 0 0 0.5rem; }
.theme-options { display: grid; gap: 0.4rem; }
.theme-button { width: 100%; border-color: var(--secondary-button-border); background: transparent; color: var(--sidebar-muted); padding: 0.45rem 0.55rem; text-align: left; }
.theme-button:hover, .theme-button[aria-pressed="true"] { background: var(--sidebar-hover); border-color: var(--focus); color: var(--sidebar-text); }
.main-content { padding: 1.5rem; min-width: 0; }
.toolbar, .page-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 1rem; margin-bottom: 1rem; }
h1 { margin: 0 0 0.25rem; font-size: 1.8rem; }
h2 { margin-top: 1.5rem; }
.eyebrow { margin: 0 0 0.2rem; color: var(--text-muted); font-size: 0.78rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
.muted, .meta, .status { color: var(--text-muted); }
.error { color: var(--error); }
.success { color: var(--success); }
.warning { color: var(--warning); }
.cards { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 0.9rem; margin: 1rem 0; }
.card, .table-card, .filters, .panel, .requirement, .section-card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; box-shadow: var(--shadow-soft); }
.card { padding: 1rem; }
.card strong { display: block; font-size: 1.6rem; margin-top: 0.25rem; }
.section-card, .panel, .requirement { padding: 1rem; margin: 1rem 0; }
.filters { display: grid; grid-template-columns: minmax(260px, 2fr) repeat(5, minmax(130px, 1fr)); gap: 0.75rem; padding: 1rem; align-items: end; margin: 1rem 0; }
.filters button { width: 100%; }
.filters label { display: grid; gap: 0.25rem; color: var(--text-muted); font-size: 0.85rem; }
.table-card { overflow-x: auto; }
.jobs-table { min-width: 960px; table-layout: auto; }
.jobs-table th.job-primary { min-width: 360px; width: 42%; }
.job-title { font-weight: 700; font-size: 1rem; line-height: 1.3; overflow-wrap: anywhere; }
.job-title a { color: var(--text-primary); }
.job-subtitle { color: var(--text-muted); margin-top: 0.25rem; }
.salary { white-space: normal; min-width: 130px; }
.pill { display: inline-flex; align-items: center; border-radius: 999px; padding: 0.2rem 0.55rem; font-size: 0.8rem; border: 1px solid var(--border); background: var(--surface-subtle); color: var(--neutral); white-space: nowrap; }
.pill.ready { background: var(--success-bg); color: var(--success); border-color: var(--success-border); }
.pill.action { background: var(--warning-bg); color: var(--warning); border-color: var(--warning-border); }
.pill.failed { background: var(--error-bg); color: var(--error); border-color: var(--error-border); }
.pill.blocked { background: var(--error-bg); color: var(--error); border-color: var(--error-border); }
.pill.pending { background: var(--pending-bg); color: var(--link); border-color: var(--pending-border); }
.pill.neutral { background: var(--surface-subtle); color: var(--neutral); border-color: var(--border); }
.pill.outdated { background: var(--outdated-bg); color: var(--outdated-text); border-color: var(--outdated-border); }
.workflow-list { display: grid; gap: 0.65rem; margin: 1rem 0; }
.workflow-step { display: grid; grid-template-columns: minmax(180px, 1fr) auto; gap: 0.75rem; align-items: center; padding: 0.8rem; border: 1px solid var(--border); border-radius: 12px; background: var(--surface-elevated); }
.workflow-step:hover { text-decoration: none; border-color: var(--pending-border); background: var(--surface-hover); }
.next-action { background: var(--pending-bg); border: 1px solid var(--pending-border); border-radius: 14px; padding: 1rem; margin: 1rem 0; }
.details { margin: 1rem 0; }
details { border: 1px solid var(--border); border-radius: 12px; background: var(--technical-bg); padding: 0.85rem 1rem; margin: 1rem 0; }
summary { cursor: pointer; font-weight: 700; }
.actions { display: flex; flex-wrap: wrap; gap: 0.65rem; align-items: center; margin: 1rem 0; }
.coverage-summary { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 0.75rem; margin: 1rem 0; }
.coverage-card { border: 1px solid var(--border); border-radius: 12px; padding: 0.85rem; background: var(--surface-elevated); }
.coverage-card strong { display: block; font-size: 1.4rem; }
.resume-preview { background: var(--resume-page-bg); color: var(--resume-page-text); border: 1px solid var(--border); border-radius: 12px; padding: 1rem; line-height: 1.55; }
.resume-preview a { color: #1d4ed8; }
.resume-preview h1, .resume-preview h2, .resume-preview h3 { margin: 0.9rem 0 0.4rem; }
.resume-preview ul { padding-left: 1.25rem; }
.refresh-paused { display: none; background: var(--warning-bg); color: var(--warning); border: 1px solid var(--warning-border); border-radius: 12px; padding: 0.75rem; margin: 1rem 0; }
.pagination { display: flex; gap: 0.75rem; align-items: center; justify-content: flex-end; margin: 1rem 0; color: var(--text-muted); }
.tabs { display: flex; flex-wrap: wrap; gap: 0.4rem; border-bottom: 1px solid var(--border); margin: 1rem 0; }
.tab { padding: 0.65rem 0.85rem; color: var(--text-muted); border-bottom: 2px solid transparent; }
.tab:hover { color: var(--link); text-decoration: none; }
.tab.active { color: var(--link); border-color: var(--link); font-weight: 700; }
.grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
@media (max-width: 1100px) { .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); } .coverage-summary { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 900px) { .app-shell { grid-template-columns: 1fr; } .sidebar { position: static; } .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); } .filters { grid-template-columns: 1fr; } .toolbar, .page-header { display: block; } .workflow-step { grid-template-columns: 1fr; } }
"""


def _metric_cards(metrics: dict[str, int | str]) -> str:
    return (
        '<section class="cards">'
        + "".join(f'<div class="card"><span class="muted">{escape(label)}</span><strong>{escape(str(value))}</strong></div>' for label, value in metrics.items())
        + "</section>"
    )


def _query_value(query: dict[str, list[str]], key: str) -> str:
    return (query.get(key) or [""])[0]


def _positive_int(value: str, default: int, *, allowed: set[int] | None = None) -> int:
    try:
        parsed = int(value)
    except ValueError:
        return default
    if parsed <= 0:
        return default
    if allowed is not None and parsed not in allowed:
        return default
    return parsed


def _filter_jobs(
    jobs: tuple[DailyJobRecord, ...],
    description_status: dict[str, bool],
    requirement_status: dict[str, str],
    match_status: dict[str, str],
    resume_status: dict[str, str],
    query: dict[str, list[str]],
) -> tuple[DailyJobRecord, ...]:
    search = _query_value(query, "q").casefold().strip()
    mode = _query_value(query, "mode").casefold().strip()
    source = _query_value(query, "source").strip()
    workflow = _query_value(query, "workflow").strip()
    filtered = []
    for job in jobs:
        identity = _job_identity_or_none(job)
        label = _workflow_status(identity, description_status, requirement_status, match_status, resume_status) if identity else "Discovered"
        if search and search not in f"{job.jobTitle} {job.companyName}".casefold():
            continue
        if mode and mode != str(job.workMode or "").casefold():
            continue
        if source and source != posting_board_name(job):
            continue
        if workflow and workflow != label:
            continue
        filtered.append(job)
    sort = _query_value(query, "sort") or "posted_desc"
    if sort == "posted_asc":
        return tuple(reversed(sort_jobs_by_posted_date(tuple(filtered))))
    if sort == "company":
        return tuple(sorted(filtered, key=lambda job: (job.companyName.casefold(), job.jobTitle.casefold())))
    return sort_jobs_by_posted_date(tuple(filtered))


def _jobs_filter_form(
    query: dict[str, list[str]],
    jobs: tuple[DailyJobRecord, ...],
    description_status: dict[str, bool],
    requirement_status: dict[str, str],
    match_status: dict[str, str],
    resume_status: dict[str, str],
) -> str:
    sources = sorted({posting_board_name(job) for job in jobs})
    modes = sorted({str(job.workMode) for job in jobs if job.workMode})
    workflows = sorted(
        {
            _workflow_status(identity, description_status, requirement_status, match_status, resume_status)
            for job in jobs
            if (identity := _job_identity_or_none(job)) is not None
        }
    )
    return f"""
<form class="filters" method="get" action="/">
  <label>Search<input name="q" value="{escape(_query_value(query, 'q'), quote=True)}" placeholder="Title or company"></label>
  <label>Work mode{_filter_select('mode', modes, _query_value(query, 'mode'), 'All modes')}</label>
  <label>Source{_filter_select('source', sources, _query_value(query, 'source'), 'All sources')}</label>
  <label>Workflow{_filter_select('workflow', workflows, _query_value(query, 'workflow'), 'All statuses')}</label>
  <label>Sort{_filter_select('sort', ['posted_desc', 'posted_asc', 'company'], _query_value(query, 'sort') or 'posted_desc', 'Sort')}</label>
  <label>Page size{_filter_select('page_size', ['10', '25', '50', '100'], _query_value(query, 'page_size') or '25', 'Size')}</label>
  <button type="submit">Apply Filters</button>
</form>
"""


def _filter_select(name: str, values: list[str], selected: str, empty_label: str) -> str:
    options = [f'<option value="">{escape(empty_label)}</option>']
    for value in values:
        label = {"posted_desc": "Newest posted", "posted_asc": "Oldest posted", "company": "Company"}.get(value, _presentation_label(value))
        options.append(f'<option value="{escape(value, quote=True)}"{" selected" if value == selected else ""}>{escape(label)}</option>')
    return f'<select name="{escape(name, quote=True)}">' + "".join(options) + "</select>"


def _presentation_label(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return "Unavailable"
    return " ".join(part.capitalize() if part.upper() != part else part for part in text.replace("_", " ").split())


def _workflow_badge_class(label: str) -> str:
    return {
        "Resume Ready": "ready",
        "Requirements Approved": "ready",
        "Description Ready": "pending",
        "Analyzing": "pending",
        "Requirements Review": "action",
        "Match Review": "action",
        "Resume Draft": "action",
        "Discovered": "neutral",
    }.get(label, "neutral")


def _status_pill(label: str, css: str | None = None) -> str:
    return f'<span class="pill {escape(css or _workflow_badge_class(label), quote=True)}">{escape(label)}</span>'


def _pagination_link(query: dict[str, list[str]], page: int, label: str, disabled: bool) -> str:
    if disabled:
        return f'<span class="muted">{escape(label)}</span>'
    params = {key: values[0] for key, values in query.items() if values and key != "page"}
    params["page"] = str(page)
    from urllib.parse import urlencode as _urlencode

    return f'<a href="/?{escape(_urlencode(params), quote=True)}">{escape(label)}</a>'


def _workspace_metrics(
    jobs: tuple[DailyJobRecord, ...],
    description_status: dict[str, bool],
    requirement_status: dict[str, str],
    match_status: dict[str, str],
    resume_status: dict[str, str],
) -> dict[str, int | str]:
    return {
        "Saved jobs": len(jobs),
        "Requirements approved": sum(1 for status in requirement_status.values() if status == "approved"),
        "Match reports": sum(1 for status in match_status.values() if status in {"view", "outdated"}),
        "Approved resumes": sum(1 for status in resume_status.values() if status == "approved"),
    }


def _workspace_metric_counts(
    jobs: tuple[DailyJobRecord, ...],
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    match_store: CandidateMatchReportStore,
    resume_store: ResumeVersionStore,
    profile_store: ProfileStore,
) -> dict[str, int | str]:
    approved_requirements = 0
    match_reports = 0
    approved_resumes = 0
    try:
        fingerprint = candidate_evidence_snapshot(profile_store).fingerprint
    except Exception:  # noqa: BLE001 - missing profile makes matching unavailable, not the dashboard.
        fingerprint = None
    for job in jobs:
        identity = _job_identity_or_none(job)
        if identity is None:
            continue
        record = description_store.get(identity)
        current = record.current_version if record is not None else None
        approved = _approved_analysis_for_current_description(identity, current, requirement_store)
        if approved is not None:
            approved_requirements += 1
        match_status = match_store.status_for_job(
            identity,
            current_description=current,
            approved_analysis=approved,
            evidence_fingerprint=fingerprint,
        )
        if match_status in {"view", "outdated"}:
            match_reports += 1
        resume_context = _resume_context(identity, None, description_store.database_path, description_store, requirement_store, match_store, resume_store, profile_store)
        if resume_context is not None and resume_context.status == "approved":
            approved_resumes += 1
    return {
        "Saved jobs": len(jobs),
        "Requirements approved": approved_requirements,
        "Match reports": match_reports,
        "Approved resumes": approved_resumes,
    }


def _workflow_status(
    identity: str,
    description_status: dict[str, bool],
    requirement_status: dict[str, str],
    match_status: dict[str, str],
    resume_status: dict[str, str],
) -> str:
    resume = resume_status.get(identity, "unavailable")
    match = match_status.get(identity, "unavailable")
    requirements = requirement_status.get(identity, "unavailable")
    if resume == "approved":
        return "Resume Ready"
    if resume in {"review", "validation_failed", "outdated"}:
        return "Resume Draft"
    if match in {"view", "outdated"}:
        return "Match Review"
    if requirements in {"queued", "running"}:
        return "Analyzing"
    if requirements == "approved":
        return "Requirements Approved"
    if requirements in {"review", "failed", "outdated", "cancelled", "interrupted"}:
        return "Requirements Review"
    if description_status.get(identity):
        return "Description Ready"
    return "Discovered"


def _job_identity_or_none(job: DailyJobRecord) -> str | None:
    try:
        return identity_for_application_url(job.applicationUrl or job.jobUrl).identity
    except JobDescriptionError:
        return None


def _job_header(identity: str, job: DailyJobRecord) -> str:
    href = _safe_href(job.applicationUrl or job.jobUrl)
    posting = f'<a href="{escape(href, quote=True)}" target="_blank" rel="noreferrer">Open original posting</a>' if href else ""
    location = short_location(job.location)
    work_mode = (job.workMode or "").strip()
    details = [
        escape(job.companyName or "Unknown company"),
        escape(location),
        escape(_presentation_label(work_mode)) if work_mode and not _same_location_mode(location, work_mode) else "",
        escape(format_usd_salary(job.salary)),
        escape(format_posted_date(job.datePosted)),
        escape(posting_board_name(job)),
    ]
    return (
        '<section class="page-header">'
        "<div>"
        '<p><a href="/">Return to jobs</a></p>'
        f"<h1>{escape(job.jobTitle or 'Untitled')}</h1>"
        f"<p class=\"muted\">{' · '.join(item for item in details if item)}</p>"
        f"<p>{posting}</p>"
        "</div>"
        "</section>"
    )


def _job_tabs(identity: str, active: str) -> str:
    tabs = (
        ("overview", "Overview", f"/job/{identity}"),
        ("description", "Description", f"/description/{identity}"),
        ("requirements", "Requirements", f"/requirements/{identity}"),
        ("match", "Match", f"/match/{identity}"),
        ("resume", "Resume", f"/resume/{identity}"),
        ("application", "Application", f"/job/{identity}#application"),
    )
    return '<nav class="tabs">' + "".join(
        f'<a class="tab {"active" if key == active else ""}" href="{escape(href, quote=True)}">{escape(label)}</a>'
        for key, label, href in tabs
    ) + "</nav>"


def render_job_overview_page(
    requirements: RequirementsContext,
    match_context: CandidateMatchContext | None,
    resume_context: ResumeContext | None,
) -> str:
    identity = requirements.job_identity
    job = requirements.job
    stages = _workflow_steps(requirements, match_context, resume_context)
    next_action = _next_workflow_action(stages)
    body = f"""
  {_job_header(identity, job)}
  {_job_tabs(identity, "overview")}
  <section class="section-card">
    <h2>Workflow Overview</h2>
    <p class="muted">These stages are derived from the current saved description, approved requirements, match report, and resume records.</p>
    {_workflow_step_cards(stages)}
    <div class="next-action">
      <strong>Recommended next action</strong>
      <p>{escape(next_action["message"])}</p>
      <a class="button" href="{escape(str(next_action["href"]), quote=True)}">{escape(str(next_action["label"]))}</a>
    </div>
  </section>
  <section id="application" class="section-card">
    <h2>Application</h2>
    <p class="muted">Application tracking is a future milestone. This workspace does not submit applications or imply application automation is available.</p>
  </section>
"""
    return _app_shell(f"{job.jobTitle or 'Job'} - Overview", "jobs", body)


def _workflow_steps(
    requirements: RequirementsContext,
    match_context: CandidateMatchContext | None,
    resume_context: ResumeContext | None,
) -> tuple[dict[str, str], ...]:
    identity = requirements.job_identity
    description_done = requirements.current_description_version is not None
    req_status = requirements.status
    match_status = match_context.status if match_context is not None else "unavailable"
    resume_status = resume_context.status if resume_context is not None else "unavailable"
    return (
        {
            "name": "Description",
            "status": "completed" if description_done else "pending",
            "label": "Ready" if description_done else "Needs description",
            "href": f"/description/{identity}",
        },
        {
            "name": "Requirements",
            "status": _stage_state(req_status, completed={"approved"}, pending={"analyze", "review", "queued", "running"}, outdated={"outdated"}, blocked={"unavailable", "failed", "cancelled", "interrupted"}),
            "label": _presentation_label(req_status),
            "href": f"/requirements/{identity}",
        },
        {
            "name": "Candidate Match",
            "status": _stage_state(match_status, completed={"view"}, pending={"analyze"}, outdated={"outdated"}, blocked={"unavailable", "failed"}),
            "label": _presentation_label(match_status),
            "href": f"/match/{identity}",
        },
        {
            "name": "Resume",
            "status": _stage_state(resume_status, completed={"approved"}, pending={"generate", "review", "validation_failed"}, outdated={"outdated"}, blocked={"unavailable", "failed"}),
            "label": _presentation_label(resume_status),
            "href": f"/resume/{identity}",
        },
        {
            "name": "Application",
            "status": "blocked",
            "label": "Future milestone",
            "href": "#application",
        },
    )


def _stage_state(value: str, *, completed: set[str], pending: set[str], outdated: set[str], blocked: set[str]) -> str:
    if value in completed:
        return "completed"
    if value in outdated:
        return "outdated"
    if value in pending:
        return "pending"
    if value in blocked:
        return "blocked"
    return "pending"


def _workflow_step_cards(stages: tuple[dict[str, str], ...]) -> str:
    css = {"completed": "ready", "pending": "pending", "outdated": "outdated", "blocked": "blocked"}
    return '<div class="workflow-list">' + "".join(
        f'<a class="workflow-step" href="{escape(stage["href"], quote=True)}"><span><strong>{escape(stage["name"])}</strong><br><span class="muted">{escape(stage["label"])}</span></span>{_status_pill(_presentation_label(stage["status"]), css.get(stage["status"], "neutral"))}</a>'
        for stage in stages
    ) + "</div>"


def _next_workflow_action(stages: tuple[dict[str, str], ...]) -> dict[str, str]:
    for stage in stages:
        if stage["name"] == "Application":
            continue
        if stage["status"] in {"pending", "outdated", "blocked"}:
            return {
                "message": f"Review {stage['name'].lower()} to move the workflow forward.",
                "href": stage["href"],
                "label": f"Open {stage['name']}",
            }
    return {"message": "All implemented stages are complete. Application tracking is not implemented yet.", "href": "#application", "label": "View application note"}


def render_description_page(
    context: DescriptionContext,
    *,
    csrf_token: str,
    errors: tuple[str, ...] = (),
    message: str | None = None,
    draft_text: str | None = None,
    acquisition_result: AcquisitionResult | None = None,
) -> str:
    record = context.record
    current = record.current_version if record else None
    review_attempt = None if current else _latest_reviewable_attempt(context.acquisition_attempts)
    description = draft_text if draft_text is not None else (current.description_text if current else (review_attempt.description_text if review_attempt else ""))
    title = escape(context.job.jobTitle or "Untitled")
    original_url = context.job.applicationUrl or context.job.jobUrl
    href = _safe_href(original_url)
    link = f'<a href="{escape(href, quote=True)}">{escape(original_url)}</a>' if href else escape(original_url)
    saved_status = "saved" if current else "not saved"
    method_value = current.acquisition_method if current else (review_attempt.method if review_attempt else (acquisition_result.method if acquisition_result else "manual_paste"))
    saved_at = current.created_at if current else "not saved yet"
    version = str(current.version) if current else "none"
    history = _version_history(context.versions, current.id if current else None)
    attempt_history = _acquisition_attempt_history(context.acquisition_attempts)
    warning = "" if context.in_current_results else "<p class=\"warning\">This job is no longer present in the current board results. Saved metadata is shown.</p>"
    running_notice = "<p class=\"meta\">Automatic acquisition is in progress. You can continue navigating; refresh this page to review the result.</p>" if context.acquisition_running else ""
    if message is None and review_attempt is not None and draft_text is None:
        message = "Retrieved content is awaiting review. Save it before running requirements extraction."
    messages = _messages(errors, message)
    acquisition_hidden = ""
    if acquisition_result is not None:
        acquisition_hidden = (
            f'<input type="hidden" name="acquisition_method" value="{escape(acquisition_result.method, quote=True)}">'
            f'<input type="hidden" name="acquisition_source_url" value="{escape(acquisition_result.final_url or acquisition_result.original_url, quote=True)}">'
            f'<input type="hidden" name="acquisition_source_label" value="{escape(acquisition_result.source_label, quote=True)}">'
            f'<input type="hidden" name="acquisition_original_sha256" value="{escape(acquisition_result.content_sha256 or "", quote=True)}">'
        )
    elif review_attempt is not None:
        acquisition_hidden = (
            f'<input type="hidden" name="acquisition_method" value="{escape(review_attempt.method, quote=True)}">'
            f'<input type="hidden" name="acquisition_source_url" value="{escape(review_attempt.final_url or review_attempt.original_url, quote=True)}">'
            f'<input type="hidden" name="acquisition_source_label" value="{escape(review_attempt.source_label, quote=True)}">'
            f'<input type="hidden" name="acquisition_original_sha256" value="{escape(review_attempt.content_sha256 or "", quote=True)}">'
        )
    retrieve_action = "Refresh Description" if current else "Retrieve Job Description"
    retrieve_path = "refresh" if current else "retrieve"
    acquisition_status = _latest_acquisition_status(context.acquisition_attempts)
    description_preview = _description_preview(description) if description else "<p class=\"meta\">No description text is available yet. Retrieve it automatically or use manual entry.</p>"
    editor_open = " open" if errors or not description else ""
    body = f"""
  {_job_header(context.job_identity, context.job)}
  {_job_tabs(context.job_identity, "description")}
  <section class="section-card">
  <h2>Description</h2>
  <p class="meta">Original application link: {link}</p>
  <p class="meta">Status: {escape(_presentation_label(saved_status))}. Acquisition method: {escape(_presentation_label(method_value))}. Acquisition status: {escape(acquisition_status)}. Last saved: {escape(saved_at)}. Current version: {escape(version)}.</p>
  {warning}
  {messages}
  {running_notice}
  <div class="actions">
    <form method="post" action="/description/{escape(context.job_identity, quote=True)}/{retrieve_path}">
      <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
      <button type="submit"{" disabled" if context.acquisition_running else ""}>{escape(retrieve_action)}</button>
    </form>
    <a class="button secondary" href="{escape(href, quote=True)}" target="_blank" rel="noreferrer">Open Original Posting</a>
  </div>
  <form method="post" action="/description/{escape(context.job_identity, quote=True)}/save">
    <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
    {acquisition_hidden}
    <h3>Description preview</h3>
    <div class="description-preview">{description_preview}</div>
    <details class="description-editor-details"{editor_open}>
      <summary>Edit Description</summary>
      <label for="description">Canonical description text</label>
      <textarea id="description" class="description-editor" name="description" maxlength="{MAX_DESCRIPTION_CHARS}" required>{escape(description)}</textarea>
    </details>
    <p class="meta">Automatic retrieval is reviewed before saving. Manual paste remains available when public acquisition is partial, unavailable, or needs correction.</p>
    <button type="submit">Save Description</button>
    <a href="/">Cancel</a>
  </form>
  </section>
  <details class="technical-details">
    <summary>Technical Details</summary>
    {attempt_history}
  </details>
  <h2>Version history</h2>
  {history}
"""
    return _app_shell(f"Job Description - {title}", "jobs", body)


def _messages(errors: tuple[str, ...], message: str | None) -> str:
    parts = [f'<p class="error">{escape(error)}</p>' for error in errors]
    if message:
        parts.append(f'<p class="success">{escape(message)}</p>')
    return "\n".join(parts)


def _description_preview(description: str) -> str:
    blocks: list[str] = []
    current_list: list[str] = []

    def flush_list() -> None:
        if current_list:
            blocks.append("<ul>" + "".join(f"<li>{escape(item)}</li>" for item in current_list) + "</ul>")
            current_list.clear()

    for paragraph in re.split(r"\n\s*\n", normalize_description_text(description)):
        lines = [line.strip() for line in paragraph.splitlines() if line.strip()]
        if not lines:
            continue
        bullet_lines = [_bullet_text(line) for line in lines]
        if all(item is not None for item in bullet_lines):
            current_list.extend(item or "" for item in bullet_lines)
            continue
        flush_list()
        if len(lines) > 1 and _looks_like_description_heading(lines[0]):
            trailing_bullets = [_bullet_text(line) for line in lines[1:]]
            if all(item is not None for item in trailing_bullets):
                blocks.append(f"<h3>{escape(_heading_text(lines[0]))}</h3>")
                blocks.append("<ul>" + "".join(f"<li>{escape(item or '')}</li>" for item in trailing_bullets) + "</ul>")
                continue
        if len(lines) == 1 and _looks_like_description_heading(lines[0]):
            blocks.append(f"<h3>{escape(_heading_text(lines[0]))}</h3>")
        else:
            blocks.append("<p>" + "<br>".join(escape(line) for line in lines) + "</p>")
    flush_list()
    return "\n".join(blocks) or "<p class=\"meta\">No description text is available yet.</p>"


def _bullet_text(line: str) -> str | None:
    match = re.match(r"^(?:[-*•]|\d+[.)])\s+(.+)$", line)
    return match.group(1).strip() if match else None


def _looks_like_description_heading(line: str) -> bool:
    text = _heading_text(line)
    return len(text) <= 90 and not text.endswith((".", ",", ";")) and len(text.split()) <= 12


def _heading_text(line: str) -> str:
    return re.sub(r"^#{1,6}\s+", "", line).strip().rstrip(":")


def _version_history(versions: tuple[DescriptionVersion, ...], current_id: int | None) -> str:
    if not versions:
        return "<p class=\"meta\">No saved versions yet.</p>"
    rows = []
    for version in versions:
        marker = "current" if version.id == current_id else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(version.version))}</td>"
            f"<td>{escape(version.created_at)}</td>"
            f"<td>{escape(version.acquisition_method)}</td>"
            f"<td><code>{escape(version.content_sha256)}</code></td>"
            f"<td>{escape(marker)}</td>"
            "</tr>"
        )
    return (
        "<table>"
        "<thead><tr><th>Version</th><th>Saved</th><th>Method</th><th>SHA-256</th><th>Status</th></tr></thead>"
        "<tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _latest_acquisition_status(attempts: tuple[AcquisitionAttempt, ...]) -> str:
    if not attempts:
        return "Not attempted"
    latest = attempts[0]
    return f"{_presentation_label(latest.status)} via {_presentation_label(latest.method)}"


def _latest_reviewable_attempt(attempts: tuple[AcquisitionAttempt, ...]) -> AcquisitionAttempt | None:
    for attempt in attempts:
        if attempt.description_text and attempt.status in {"complete", "partial"}:
            return attempt
    return None


def _acquisition_attempt_history(attempts: tuple[AcquisitionAttempt, ...]) -> str:
    if not attempts:
        return "<p class=\"meta\">No automatic acquisition attempts recorded.</p>"
    rows: list[str] = []
    for attempt in attempts:
        warnings = "; ".join(attempt.warnings)
        rows.append(
            "<tr>"
            f"<td>{escape(attempt.created_at)}</td>"
            f"<td>{escape(_presentation_label(attempt.status))}</td>"
            f"<td>{escape(_presentation_label(attempt.completeness))}</td>"
            f"<td>{escape(_presentation_label(attempt.method))}</td>"
            f"<td>{escape(attempt.source_label)}</td>"
            f"<td><code>{escape(attempt.content_sha256 or '')}</code></td>"
            f"<td>{escape(warnings)}</td>"
            "</tr>"
        )
    return (
        "<table>"
        "<thead><tr><th>Attempted</th><th>Status</th><th>Completeness</th><th>Method</th><th>Source</th><th>SHA-256</th><th>Warnings</th></tr></thead>"
        "<tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def render_requirements_page(
    context: RequirementsContext,
    *,
    csrf_token: str,
    errors: tuple[str, ...] = (),
    message: str | None = None,
) -> str:
    title = escape(context.job.jobTitle or "Untitled")
    current = context.current_description_version
    analysis = context.analysis
    messages = _messages(errors, message)
    description_note = "No saved job description is available. Save a description before analyzing requirements." if current is None else f"Current description version {current.version}."
    status_label = _presentation_label(context.status)
    production_provider = provider_availability(_xai_requirements_config(live_enabled=context.xai_requirements_enabled))
    action = _requirements_action_panel(context, csrf_token)
    editor = _requirements_editor(context, csrf_token)
    history = _analysis_history(context.analyses, analysis.id if analysis else None)
    executions = _requirements_execution_panel(context, csrf_token)
    warning = "" if context.in_current_results else "<p class=\"warning\">This job is no longer present in the current board results. Saved metadata is shown.</p>"
    body = f"""
  {_job_header(context.job_identity, context.job)}
  {_job_tabs(context.job_identity, "requirements")}
  <section class="section-card">
  <h2>Requirements</h2>
  <p>Status: {_status_pill(status_label, _workflow_badge_class("Requirements Approved") if context.status == "approved" else ("pending" if context.status in {"queued", "running", "analyze"} else "action"))}</p>
  <p class="meta">{escape(description_note)}</p>
  <p class="meta">Provider: Deterministic mock by default. xAI live execution remains disabled unless explicitly configured.</p>
  {warning}
  {messages}
  {action}
  {executions}
  {_requirements_technical_details(context, production_provider)}
  </section>
  {editor}
  <h2>Analysis history</h2>
  {history}
"""
    refresh = _safe_requirements_refresh_script(f"/requirements/{context.job_identity}/status") if any(job.status in {"queued", "running"} for job in context.provider_jobs) else ""
    return _app_shell(f"Job Requirements - {title}", "jobs", body, extra_head=refresh)


def _requirements_action_panel(context: RequirementsContext, csrf_token: str) -> str:
    if context.current_description_version is None:
        return "<p class=\"warning\">Requirements are unavailable until a job description is saved.</p>"
    xai_config = _xai_requirements_config(live_enabled=context.xai_requirements_enabled)
    disabled = "" if context.xai_requirements_enabled else " disabled"
    disabled_note = "" if context.xai_requirements_enabled else "<p class=\"warning\">Live xAI execution is disabled by default. Credentials alone do not enable production execution.</p>"
    return f"""
<div class="actions">
<form method="post" action="/requirements/{escape(context.job_identity, quote=True)}/analyze">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <input type="hidden" name="provider" value="mock">
  <button type="submit">Analyze Requirements</button>
</form>
</div>
<section class="section-card">
  <h3>xAI Provider</h3>
  <p><strong>Model:</strong> {escape(xai_config.model_id)}. <strong>Estimated request threshold:</strong> ${xai_config.request_budget_usd:.2f}.</p>
  <p class="meta">The estimate is an application-side threshold, not a provider-enforced spending cap.</p>
  {disabled_note}
  <form method="post" action="/requirements/{escape(context.job_identity, quote=True)}/analyze">
    <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
    <input type="hidden" name="provider" value="{escape(XAI_PROVIDER_ID, quote=True)}">
    <input type="hidden" name="xai_authorization_id" value="{escape(context.xai_authorization_id or '', quote=True)}">
    <label>Authorization phrase<input name="xai_authorization" value=""{disabled}></label>
    <p class="meta">Required phrase: <code>{escape(XAI_REQUIREMENTS_AUTHORIZATION)}</code></p>
    <button type="submit"{disabled}>Queue xAI requirements extraction</button>
  </form>
</section>
"""


def _requirements_editor(context: RequirementsContext, csrf_token: str) -> str:
    analysis = context.analysis
    if analysis is None:
        return "<p class=\"meta\">No requirements analysis has been saved for this job.</p>"
    if analysis.review_status == "failed":
        return _analysis_errors(analysis)
    parts = [
        f"<h2>Review analysis version {escape(str(analysis.version))}</h2>",
        f"<p class=\"meta\">Provider: {escape(analysis.provider_id)}. Approval: {escape(analysis.approval_status)}.</p>",
        _analysis_warnings(analysis),
        f'<form method="post" action="/requirements/{escape(context.job_identity, quote=True)}/save">',
        f'<input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">',
        f'<input type="hidden" name="analysis_id" value="{escape(str(analysis.id), quote=True)}">',
        f'<input type="hidden" name="requirement_count" value="{len(analysis.requirements)}">',
    ]
    for index, requirement in enumerate(analysis.requirements):
        parts.append(_requirement_fields(index, requirement))
    parts.append(_new_requirement_fields())
    parts.append('<button type="submit">Save reviewed analysis</button>')
    parts.append("</form>")
    parts.append(
        f"""
<form method="post" action="/requirements/{escape(context.job_identity, quote=True)}/approve">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <input type="hidden" name="analysis_id" value="{escape(str(analysis.id), quote=True)}">
  <button type="submit">Approve this analysis version</button>
</form>
"""
    )
    return "\n".join(parts)


def _requirements_execution_panel(context: RequirementsContext, csrf_token: str) -> str:
    if not context.provider_jobs:
        return "<p class=\"meta\">No provider execution has been recorded for this description version.</p>"
    rows = []
    for job in context.provider_jobs:
        usage = _summary_json(job.usage_json)
        cost = _summary_json(job.estimated_cost_json)
        cancel = ""
        if job.status in {"queued", "running"}:
            cancel = (
                f'<form method="post" action="/requirements/{escape(context.job_identity, quote=True)}/cancel">'
                f'<input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">'
                f'<input type="hidden" name="job_id" value="{escape(str(job.id), quote=True)}">'
                '<button type="submit">Cancel locally</button></form>'
            )
        rows.append(
            "<tr>"
            f"<td>{escape(job.request_id)}</td>"
            f"<td>{escape(job.provider_id)}</td>"
            f"<td>{escape(str(job.model_id or ''))}</td>"
            f"<td>{escape(job.status)}</td>"
            f"<td>{escape(job.created_at)}</td>"
            f"<td>{escape(str(job.completed_at or ''))}</td>"
            f"<td>{escape(str(job.error_classification or ''))}</td>"
            f"<td>{escape(usage)}</td>"
            f"<td>{escape(cost)}</td>"
            f"<td>{cancel}</td>"
            "</tr>"
        )
    return (
        "<h3>Execution Progress</h3>"
        "<p class=\"meta\">Queued/running jobs refresh only when forms have no unsaved input. Local cancellation does not prove provider-side cancellation or charge avoidance after transmission.</p>"
        "<table><thead><tr><th>Request</th><th>Provider</th><th>Model</th><th>Status</th><th>Created</th><th>Completed</th><th>Error</th><th>Usage</th><th>Cost</th><th>Action</th></tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _provider_job_status(job: ProviderRequestJob) -> dict[str, object]:
    return {
        "request_id": job.request_id,
        "status": job.status,
        "provider_id": job.provider_id,
        "model_id": job.model_id,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "completed_at": job.completed_at,
        "usage": job.usage_json,
        "estimated_cost": job.estimated_cost_json,
        "result_kind": job.result_kind,
        "result_id": job.result_id,
        "error_classification": job.error_classification,
        "error_message": job.error_message,
    }


def _requirements_technical_details(context: RequirementsContext, production_provider: dict[str, object]) -> str:
    current = context.current_description_version
    xai_config = _xai_requirements_config(live_enabled=context.xai_requirements_enabled)
    description_hash = current.content_sha256 if current is not None else "unavailable"
    rows = [
        ("Production provider status", str(production_provider["status"])),
        ("Production provider message", str(production_provider["message"])),
        ("Internal provider id", XAI_PROVIDER_ID),
        ("Endpoint", xai_config.endpoint),
        ("Reasoning effort", xai_config.reasoning_effort),
        ("Max output tokens", str(xai_config.max_output_tokens)),
        ("Connect timeout", f"{xai_config.connect_timeout_seconds} seconds"),
        ("Response socket timeout", f"{xai_config.request_timeout_seconds} seconds"),
        ("Description SHA-256", description_hash),
    ]
    if context.provider_jobs:
        rows.append(("Execution identifiers", ", ".join(job.request_id for job in context.provider_jobs)))
    return (
        '<details class="details"><summary>Technical Details</summary><dl>'
        + "".join(f"<dt>{escape(label)}</dt><dd><code>{escape(value)}</code></dd>" for label, value in rows)
        + "</dl></details>"
    )


def _safe_requirements_refresh_script(status_path: str) -> str:
    return f"""
<script>
document.addEventListener("DOMContentLoaded", () => {{
  const statusPath = "{escape(status_path, quote=True)}";
  const initial = new Map(Array.from(document.querySelectorAll("input, textarea, select")).map((node, index) => [index, node.value]));
  const dirty = () => Array.from(document.querySelectorAll("input, textarea, select")).some((node, index) => initial.get(index) !== node.value);
  const showPaused = () => {{
    if (document.querySelector(".refresh-paused")) {{
      return;
    }}
    const warning = document.createElement("div");
    warning.className = "refresh-paused";
    warning.style.display = "block";
    warning.textContent = "Status polling continues, but page replacement is paused because this page has unsaved input.";
    document.querySelector(".main-content")?.prepend(warning);
  }};
  const poll = async () => {{
    if (dirty()) {{
      showPaused();
      window.setTimeout(poll, 2000);
      return;
    }}
    try {{
      const response = await fetch(statusPath, {{cache: "no-store"}});
      const data = await response.json();
      if (!data.terminal) {{
        window.setTimeout(poll, 2000);
        return;
      }}
      window.location.reload();
    }} catch (_error) {{
      window.setTimeout(poll, 5000);
    }}
  }};
  window.setTimeout(poll, 2000);
}});
</script>
"""


def _requirement_fields(index: int, requirement: dict[str, object]) -> str:
    prefix = f"req_{index}_"
    return f"""
<section class="requirement">
  <h3>Requirement {index + 1}</h3>
  <input type="hidden" name="{prefix}id" value="{escape(_requirement_value(requirement, 'id'), quote=True)}">
  <label>Name<input name="{prefix}name" value="{escape(_requirement_value(requirement, 'name'), quote=True)}"></label>
  <div class="grid">
    <label>Category{_select(prefix + 'category', sorted(REQUIREMENT_CATEGORIES), _requirement_value(requirement, 'category'))}</label>
    <label>Priority{_select(prefix + 'priority', sorted(PRIORITIES), _requirement_value(requirement, 'priority'))}</label>
  </div>
  <label>Original wording<textarea name="{prefix}original_wording">{escape(_requirement_value(requirement, 'original_wording'))}</textarea></label>
  <label>Normalized representation<input name="{prefix}normalized" value="{escape(_requirement_value(requirement, 'normalized'), quote=True)}"></label>
  <label>Supporting source excerpt<textarea name="{prefix}source_excerpt">{escape(_requirement_value(requirement, 'source_excerpt'))}</textarea></label>
  <div class="grid">
    <label>Minimum years, if explicit<input name="{prefix}minimum_years" value="{escape(_minimum_years(requirement), quote=True)}"></label>
    <label>Alternatives, pipe-separated<input name="{prefix}alternatives" value="{escape(_alternatives(requirement), quote=True)}"></label>
  </div>
  <label>Other constraints<textarea name="{prefix}constraints">{escape(_constraints(requirement))}</textarea></label>
  <label>Review notes<textarea name="{prefix}notes">{escape(_requirement_value(requirement, 'notes'))}</textarea></label>
  <label><input type="checkbox" name="{prefix}remove" value="1"> Remove this requirement from the reviewed analysis</label>
</section>
"""


def _new_requirement_fields() -> str:
    return f"""
<section class="requirement">
  <h3>Add missing requirement</h3>
  <p class="meta">Leave name blank if no requirement should be added. Supporting excerpt must come from the saved description.</p>
  <label>Name<input name="new_name"></label>
  <div class="grid">
    <label>Category{_select('new_category', sorted(REQUIREMENT_CATEGORIES), 'other')}</label>
    <label>Priority{_select('new_priority', sorted(PRIORITIES), 'unclear')}</label>
  </div>
  <label>Original wording<textarea name="new_original_wording"></textarea></label>
  <label>Normalized representation<input name="new_normalized"></label>
  <label>Supporting source excerpt<textarea name="new_source_excerpt"></textarea></label>
  <div class="grid">
    <label>Minimum years, if explicit<input name="new_minimum_years"></label>
    <label>Alternatives, pipe-separated<input name="new_alternatives"></label>
  </div>
  <label>Other constraints<textarea name="new_constraints"></textarea></label>
  <label>Review notes<textarea name="new_notes"></textarea></label>
</section>
"""


def _select(name: str, values: list[str], selected: str) -> str:
    options = [
        f'<option value="{escape(value, quote=True)}"{" selected" if value == selected else ""}>{escape(_presentation_label(value))}</option>'
        for value in values
    ]
    return f'<select name="{escape(name, quote=True)}">' + "".join(options) + "</select>"


def _analysis_warnings(analysis: RequirementAnalysis) -> str:
    if not analysis.warnings:
        return ""
    return "<ul>" + "".join(f"<li>{escape(warning)}</li>" for warning in analysis.warnings) + "</ul>"


def _analysis_errors(analysis: RequirementAnalysis) -> str:
    errors = analysis.errors or ("Analysis failed.",)
    return "<div class=\"error\"><h2>Extraction failed</h2><ul>" + "".join(f"<li>{escape(error)}</li>" for error in errors) + "</ul></div>"


def _analysis_history(analyses: tuple[RequirementAnalysis, ...], current_id: int | None) -> str:
    if not analyses:
        return "<p class=\"meta\">No analyses yet.</p>"
    rows = []
    for analysis in analyses:
        status = "current" if analysis.id == current_id else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(analysis.version))}</td>"
            f"<td>{escape(str(analysis.description_version_id))}</td>"
            f"<td>{escape(analysis.provider_id)}</td>"
            f"<td>{escape(analysis.review_status)}</td>"
            f"<td>{escape(analysis.approval_status)}</td>"
            f"<td>{escape(analysis.created_at)}</td>"
            f"<td>{escape(status)}</td>"
            "</tr>"
        )
    return (
        "<table><thead><tr><th>Version</th><th>Description version id</th><th>Provider</th>"
        "<th>Review</th><th>Approval</th><th>Created</th><th>Status</th></tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _summary_json(value: dict[str, object]) -> str:
    if not value:
        return ""
    keys = (
        "input_tokens",
        "output_tokens",
        "cached_input_tokens",
        "reasoning_tokens",
        "total_tokens",
        "estimated_usd",
        "pricing_version",
        "provider_response_id",
        "provider_status",
        "attempts",
    )
    summary = {key: value[key] for key in keys if key in value and value[key] is not None}
    if not summary:
        return json.dumps(value, sort_keys=True)
    return json.dumps(summary, sort_keys=True)


def render_candidate_match_page(
    context: CandidateMatchContext,
    *,
    csrf_token: str,
    errors: tuple[str, ...] = (),
    message: str | None = None,
) -> str:
    title = escape(context.job.jobTitle or "Untitled")
    report = context.report
    messages = _messages(errors, message)
    if context.current_description_version is None:
        prerequisite = "No current job description is saved."
    elif context.approved_analysis is None:
        prerequisite = "No current approved requirements analysis is available."
    else:
        prerequisite = f"Description version {context.current_description_version.version}; requirements analysis version {context.approved_analysis.version}."
    action = _match_action_panel(context, csrf_token)
    body = _match_report_body(report) if report else "<p class=\"meta\">No candidate match report has been generated for this job.</p>"
    history = _match_history(context.reports, report.id if report else None)
    status = _presentation_label(context.status)
    page_body = f"""
  {_job_header(context.job_identity, context.job)}
  {_job_tabs(context.job_identity, "match")}
  <section class="section-card">
  <h2>Candidate Match</h2>
  <p>Status: {_status_pill(status, "ready" if context.status == "view" else ("outdated" if context.status == "outdated" else "pending"))}</p>
  <p class="meta">{escape(prerequisite)}</p>
  <p class="meta">This is deterministic evidence coverage, not an ATS score, hiring probability, or resume draft.</p>
  {messages}
  {action}
  </section>
  {body}
  <h2>Historical match reports</h2>
  {history}
"""
    return _app_shell(f"Candidate Match - {title}", "jobs", page_body)


def _match_action_panel(context: CandidateMatchContext, csrf_token: str) -> str:
    if context.current_description_version is None or context.approved_analysis is None:
        return "<p class=\"warning\">Candidate matching is unavailable until current requirements are approved.</p>"
    return f"""
<form method="post" action="/match/{escape(context.job_identity, quote=True)}/analyze">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <button type="submit">Generate deterministic candidate match</button>
</form>
"""


def _match_report_body(report: MatchReport) -> str:
    return (
        f"<h2>Match report version {escape(str(report.version))}</h2>"
        f"<p class=\"meta\">Created {escape(report.created_at)}.</p>"
        f"{_coverage_summary(report.coverage)}"
        f"{_coverage_table(report.coverage)}"
        f"{_evaluation_table(report.evaluations)}"
        f"<h2>Confirmation queue</h2>{_confirmation_queue(report.confirmation_queue)}"
        f"<details><summary>Technical Details</summary><p class=\"meta\">Evidence fingerprint <code>{escape(report.evidence_fingerprint)}</code>.</p></details>"
    )


def _coverage_summary(coverage: dict[str, object]) -> str:
    totals = {"confirmed": 0, "partial": 0, "confirmation": 0, "none": 0, "gap": 0}
    for key in ("required", "preferred", "responsibilities", "employment_constraints"):
        bucket = coverage.get(key)
        if not isinstance(bucket, dict):
            continue
        totals["confirmed"] += int(bucket.get("confirmed_matches", 0) or 0)
        totals["partial"] += int(bucket.get("partial_matches", 0) or 0)
        totals["confirmation"] += int(bucket.get("confirmation_needed", 0) or 0)
        totals["none"] += int(bucket.get("no_supporting_evidence", 0) or 0)
        totals["gap"] += int(bucket.get("confirmed_gaps", 0) or 0)
    cards = (
        ("Confirmed evidence", totals["confirmed"], "ready"),
        ("Partial evidence", totals["partial"], "pending"),
        ("Confirmation needed", totals["confirmation"], "action"),
        ("No supporting evidence", totals["none"], "neutral"),
        ("Confirmed gaps", totals["gap"], "failed"),
    )
    return '<section class="coverage-summary">' + "".join(
        f'<div class="coverage-card"><span class="muted">{escape(label)}</span><strong>{escape(str(value))}</strong>{_status_pill(label, css)}</div>'
        for label, value, css in cards
    ) + "</section>"


def _coverage_table(coverage: dict[str, object]) -> str:
    rows = []
    for key in ("required", "preferred", "responsibilities", "employment_constraints"):
        bucket = coverage.get(key)
        if not isinstance(bucket, dict):
            continue
        rows.append(
            "<tr>"
            f"<td>{escape(_presentation_label(key))}</td>"
            f"<td>{escape(str(bucket.get('total', 0)))}</td>"
            f"<td>{escape(str(bucket.get('confirmed_matches', 0)))}</td>"
            f"<td>{escape(str(bucket.get('partial_matches', 0)))}</td>"
            f"<td>{escape(str(bucket.get('confirmation_needed', 0)))}</td>"
            f"<td>{escape(str(bucket.get('no_supporting_evidence', 0)))}</td>"
            f"<td>{escape(str(bucket.get('confirmed_percent', 0)))}</td>"
            "</tr>"
        )
    return (
        "<h2>Coverage metrics</h2>"
        "<table><thead><tr><th>Bucket</th><th>Total</th><th>Confirmed</th><th>Partial</th>"
        "<th>Confirmation needed</th><th>No evidence</th><th>Confirmed %</th></tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
        f"<p class=\"meta\">{escape(str(coverage.get('notes', '')))}</p>"
    )


def _evaluation_table(evaluations: tuple[dict[str, object], ...]) -> str:
    rows = []
    for evaluation in evaluations:
        rows.append(
            "<tr>"
            f"<td>{escape(str(evaluation.get('requirement_name', '')))}</td>"
            f"<td>{escape(_presentation_label(evaluation.get('requirement_priority', '')))}</td>"
            f"<td>{escape(_presentation_label(evaluation.get('match_status', '')))}</td>"
            f"<td>{escape(_presentation_label(evaluation.get('evidence_eligibility', '')))}</td>"
            f"<td>{escape(str(evaluation.get('match_explanation', '')))}</td>"
            f"<td>{escape(_evidence_list(evaluation.get('supporting_evidence')))}</td>"
            "</tr>"
        )
    return (
        "<h2>Requirement evaluations</h2>"
        "<table><thead><tr><th>Requirement</th><th>Priority</th><th>Status</th>"
        "<th>Evidence eligibility</th><th>Explanation</th><th>Supporting evidence</th></tr></thead><tbody>"
        + "\n".join(rows)
        + "</tbody></table>"
    )


def _evidence_list(value: object) -> str:
    if not isinstance(value, list):
        return ""
    return "; ".join(str(item.get("description", "")) for item in value if isinstance(item, dict))


def _confirmation_queue(items: tuple[dict[str, object], ...]) -> str:
    if not items:
        return "<p class=\"meta\">No confirmation questions were generated.</p>"
    return "<ul>" + "".join(
        f"<li>{escape(str(item.get('requirement_name', '')))}: {escape(str(item.get('information_needed', '')))}</li>"
        for item in items
    ) + "</ul>"


def _match_history(reports: tuple[MatchReport, ...], current_id: int | None) -> str:
    if not reports:
        return "<p class=\"meta\">No historical reports yet.</p>"
    rows = []
    for report in reports:
        marker = "current" if report.id == current_id else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(report.version))}</td>"
            f"<td>{escape(str(report.description_version_id))}</td>"
            f"<td>{escape(str(report.requirements_analysis_id))}</td>"
            f"<td>{escape(report.created_at)}</td>"
            f"<td>{escape(marker)}</td>"
            "</tr>"
        )
    return "<table><thead><tr><th>Version</th><th>Description</th><th>Requirements</th><th>Created</th><th>Status</th></tr></thead><tbody>" + "\n".join(rows) + "</tbody></table>"


def render_resume_page(
    context: ResumeContext,
    *,
    csrf_token: str,
    errors: tuple[str, ...] = (),
    message: str | None = None,
) -> str:
    title = escape(context.job.jobTitle or "Untitled")
    resume = context.resume
    messages = _messages(errors, message)
    if context.current_description_version is None or context.approved_analysis is None or context.current_match_report is None:
        prerequisite = "Missing current description, approved requirements, or current match report."
    else:
        prerequisite = f"Description {context.current_description_version.version}; requirements {context.approved_analysis.version}; match {context.current_match_report.version}."
    production_provider = provider_availability()
    action = _resume_action_panel(context, csrf_token)
    body = _resume_body(resume, context, csrf_token) if resume else "<p class=\"meta\">No resume version has been generated for this job.</p>"
    history = _resume_history(context.versions, resume.id if resume else None)
    page_body = f"""
  {_job_header(context.job_identity, context.job)}
  {_job_tabs(context.job_identity, "resume")}
  <section class="section-card">
  <h2>Resume</h2>
  <p>Status: {_status_pill(_presentation_label(context.status), "ready" if context.status == "approved" else ("outdated" if context.status == "outdated" else "pending"))}</p>
  <p class="meta">{escape(prerequisite)}</p>
  <p class="meta">Mock output is for development and is not application-ready.</p>
  <p class="meta">Production provider: {escape(str(production_provider["status"]))}. {escape(str(production_provider["message"]))}</p>
  {messages}
  {action}
  </section>
  {body}
  <h2>Resume version history</h2>
  {history}
"""
    return _app_shell(f"Resume - {title}", "jobs", page_body)


def _resume_action_panel(context: ResumeContext, csrf_token: str) -> str:
    if context.current_description_version is None or context.approved_analysis is None or context.current_match_report is None:
        return "<p class=\"warning\">Resume generation is unavailable until the current match report is available.</p>"
    return f"""
<form method="post" action="/resume/{escape(context.job_identity, quote=True)}/generate">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <button type="submit">Generate deterministic mock resume</button>
</form>
"""


def _resume_body(resume: ResumeVersion, context: ResumeContext, csrf_token: str) -> str:
    rendered = render_resume_markdown(resume.resume_json)
    validation = resume.validation
    validation_html = _resume_validation(validation)
    resume_json = json.dumps(resume.resume_json, indent=2, sort_keys=True)
    return f"""
<h2>Resume version {escape(str(resume.version))}</h2>
<section class="cards">
  <div class="card"><span class="muted">Version</span><strong>{escape(str(resume.version))}</strong></div>
  <div class="card"><span class="muted">Approval</span><strong>{escape(_presentation_label(resume.approval_status))}</strong></div>
  <div class="card"><span class="muted">Readiness</span><strong>{escape(_presentation_label(resume.application_readiness_status))}</strong></div>
  <div class="card"><span class="muted">Provider</span><strong>{escape(_presentation_label(resume.provider_id))}</strong></div>
</section>
{validation_html}
<h2>Preview</h2>
<div class="resume-preview">{_markdown_to_html(rendered)}</div>
<details>
<summary>Advanced Editor</summary>
<p class="meta">The canonical structured JSON editor remains available temporarily. A full structured resume editor is deferred to R5.3.</p>
<form method="post" action="/resume/{escape(context.job_identity, quote=True)}/save">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <textarea name="resume_json">{escape(resume_json)}</textarea>
  <button type="submit">Save edited resume version</button>
</form>
</details>
<form method="post" action="/resume/{escape(context.job_identity, quote=True)}/approve">
  <input type="hidden" name="csrf_token" value="{escape(csrf_token, quote=True)}">
  <input type="hidden" name="resume_version_id" value="{escape(str(resume.id), quote=True)}">
  <button type="submit">Approve this exact version</button>
</form>
"""


def _resume_validation(validation) -> str:
    def section(title: str, items: tuple[str, ...], css: str) -> str:
        if not items:
            return ""
        return f"<h3>{escape(title)}</h3><ul class=\"{css}\">" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"

    return (
        "<h2>Integrity validation</h2>"
        + section("Blocking errors", validation.errors, "error")
        + section("Warnings", validation.warnings, "warning")
        + section("Application-readiness blockers", validation.readiness_blockers, "warning")
        + section("Info", validation.info, "meta")
    )


def _markdown_to_html(markdown: str) -> str:
    parts: list[str] = []
    in_list = False
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line or line == "#":
            if in_list:
                parts.append("</ul>")
                in_list = False
            continue
        if line.startswith("### "):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<h3>{_markdown_inline(line[4:])}</h3>")
        elif line.startswith("## "):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<h2>{_markdown_inline(line[3:])}</h2>")
        elif line.startswith("# "):
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<h1>{_markdown_inline(line[2:])}</h1>")
        elif line.startswith("- "):
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{_markdown_inline(line[2:])}</li>")
        else:
            if in_list:
                parts.append("</ul>")
                in_list = False
            parts.append(f"<p>{_markdown_inline(line)}</p>")
    if in_list:
        parts.append("</ul>")
    return "\n".join(parts)


def _markdown_inline(text: str) -> str:
    escaped = escape(text)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)


def _resume_history(versions: tuple[ResumeVersion, ...], current_id: int | None) -> str:
    if not versions:
        return "<p class=\"meta\">No resume versions yet.</p>"
    rows = []
    for version in versions:
        marker = "current" if version.id == current_id else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(version.version))}</td>"
            f"<td>{escape(version.provider_id)}</td>"
            f"<td>{escape(version.review_status)}</td>"
            f"<td>{escape(version.approval_status)}</td>"
            f"<td>{escape(version.application_readiness_status)}</td>"
            f"<td>{escape(version.created_at)}</td>"
            f"<td>{escape(marker)}</td>"
            "</tr>"
        )
    return "<table><thead><tr><th>Version</th><th>Provider</th><th>Review</th><th>Approval</th><th>Readiness</th><th>Created</th><th>Status</th></tr></thead><tbody>" + "\n".join(rows) + "</tbody></table>"


def _requirements_from_form(form: dict[str, list[str]]) -> tuple[dict[str, object], ...]:
    try:
        count = int(_form_value(form, "requirement_count"))
    except ValueError as error:
        raise RequirementError("Invalid requirement form.") from error
    requirements: list[dict[str, object]] = []
    for index in range(count):
        prefix = f"req_{index}_"
        if _form_value(form, prefix + "remove"):
            continue
        requirements.append(_requirement_from_form(form, prefix))
    if _form_value(form, "new_name").strip():
        requirements.append(_requirement_from_form(form, "new_"))
    return tuple(requirements)


def _requirement_from_form(form: dict[str, list[str]], prefix: str) -> dict[str, object]:
    return requirement_from_form(
        requirement_id=_form_value(form, prefix + "id"),
        name=_form_value(form, prefix + "name"),
        original_wording=_form_value(form, prefix + "original_wording"),
        normalized=_form_value(form, prefix + "normalized"),
        category=_form_value(form, prefix + "category"),
        priority=_form_value(form, prefix + "priority"),
        source_excerpt=_form_value(form, prefix + "source_excerpt"),
        minimum_years=_form_value(form, prefix + "minimum_years"),
        constraints=_form_value(form, prefix + "constraints"),
        notes=_form_value(form, prefix + "notes"),
        alternatives=_form_value(form, prefix + "alternatives"),
    )


def _requirement_value(requirement: dict[str, object], key: str) -> str:
    value = requirement.get(key)
    return value if isinstance(value, str) else ""


def _minimum_years(requirement: dict[str, object]) -> str:
    value = requirement.get("minimum_years")
    return "" if value is None else str(value)


def _constraints(requirement: dict[str, object]) -> str:
    value = requirement.get("constraints")
    if not isinstance(value, list):
        return ""
    return "\n".join(str(item) for item in value)


def _alternatives(requirement: dict[str, object]) -> str:
    value = requirement.get("alternatives")
    if not isinstance(value, list) or not value:
        return ""
    first = value[0]
    if not isinstance(first, list):
        return ""
    return " | ".join(str(item) for item in first)


def _description_context(
    identity: str,
    output_dir: Path | None,
    database_path: Path | None,
    store: JobDescriptionStore,
) -> DescriptionContext | None:
    results = load_saved_board_results(output_dir, database_path=database_path)
    for job in results.jobs:
        try:
            if identity_for_application_url(job.applicationUrl or job.jobUrl).identity == identity:
                return DescriptionContext(identity, job, store.get(identity), store.list_versions(identity), store.list_acquisition_attempts(identity), True)
        except JobDescriptionError:
            continue

    record = store.get(identity)
    if record is None:
        return None
    job = DailyJobRecord(
        companyName=record.company_name,
        jobTitle=record.job_title,
        jobUrl=record.original_application_url,
        applicationUrl=record.original_application_url,
        source="Saved description",
    )
    return DescriptionContext(identity, job, record, store.list_versions(identity), store.list_acquisition_attempts(identity), False)


def _description_statuses(jobs: tuple[DailyJobRecord, ...], store: JobDescriptionStore) -> dict[str, bool]:
    statuses: dict[str, bool] = {}
    for job in jobs:
        try:
            identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
        except JobDescriptionError:
            continue
        statuses[identity] = store.has_current_description(identity)
    return statuses


def _requirements_context(
    identity: str,
    output_dir: Path | None,
    database_path: Path | None,
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    provider_execution_store: ProviderExecutionStore | None = None,
    xai_requirements_enabled: bool = False,
    issue_authorization: bool = True,
) -> RequirementsContext | None:
    description_context = _description_context(identity, output_dir, database_path, description_store)
    if description_context is None:
        return None
    record = description_context.record
    current = record.current_version if record is not None else None
    analysis = requirement_store.latest_for_job(identity)
    analyses = requirement_store.list_for_job(identity)
    status = requirement_store.status_for_job(identity, current)
    provider_jobs = _requirements_provider_jobs(identity, current, provider_execution_store) if provider_execution_store is not None else ()
    authorization_id = None
    if issue_authorization and xai_requirements_enabled and current is not None and provider_execution_store is not None:
        xai_config = _xai_requirements_config(live_enabled=True)
        authorization_id = provider_execution_store.issue_authorization(
            operation_type=OPERATION_TYPE,
            provider_id=XAI_PROVIDER_ID,
            model_id=xai_config.model_id,
            job_identity=identity,
            description_version_id=current.id,
            description_content_sha256=current.content_sha256,
            dependencies=_requirements_dependencies(identity, current),
            model_config=xai_config.public_dict(),
        )
    return RequirementsContext(
        identity,
        description_context.job,
        record,
        current,
        analysis,
        analyses,
        status,
        description_context.in_current_results,
        provider_jobs,
        xai_requirements_enabled,
        authorization_id,
    )


def _xai_requirements_config(*, live_enabled: bool) -> XaiModelConfig:
    return XaiModelConfig(
        model_id=XAI_DEFAULT_MODEL,
        endpoint=XAI_DEFAULT_ENDPOINT,
        reasoning_effort="medium",
        max_output_tokens=4096,
        connect_timeout_seconds=10,
        request_timeout_seconds=900,
        request_budget_usd=0.05,
        max_attempts=1,
        live_requests_enabled=live_enabled,
    )


def _requirements_dependencies(job_identity: str, description: DescriptionVersion) -> dict[str, object]:
    return {
        "job_identity": job_identity,
        "description_version_id": description.id,
        "description_content_sha256": description.content_sha256,
        "operation_type": OPERATION_TYPE,
    }


def _requirements_provider_jobs(
    job_identity: str,
    description: DescriptionVersion | None,
    provider_execution_store: ProviderExecutionStore,
) -> tuple[ProviderRequestJob, ...]:
    if description is None:
        return ()
    dependencies = _requirements_dependencies(job_identity, description)
    jobs = [
        job
        for job in provider_execution_store.list_jobs()
        if job.operation_type == OPERATION_TYPE
        and job.provider_id == XAI_PROVIDER_ID
        and job.dependencies_json.get("job_identity") == dependencies["job_identity"]
        and job.dependencies_json.get("description_version_id") == dependencies["description_version_id"]
        and job.dependencies_json.get("description_content_sha256") == dependencies["description_content_sha256"]
    ]
    return tuple(jobs)


def _provider_usage(response: RequirementExtractionResponse) -> dict[str, object]:
    usage = response.diagnostics.get("usage")
    if isinstance(usage, dict):
        result = dict(usage)
    else:
        result = {"input_tokens": response.usage.input_units, "output_tokens": response.usage.output_units}
    for key in ("provider_response_id", "provider_status", "requested_model", "provider_model", "attempts"):
        if key in response.diagnostics:
            result[key] = response.diagnostics[key]
    transport = response.diagnostics.get("transport")
    if isinstance(transport, dict):
        result["transport"] = transport
    return result


def _provider_estimated_cost(response: RequirementExtractionResponse) -> dict[str, object]:
    cost = response.diagnostics.get("estimated_cost")
    return dict(cost) if isinstance(cost, dict) else {}


def _requirement_statuses(
    jobs: tuple[DailyJobRecord, ...],
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    provider_execution_store: ProviderExecutionStore | None = None,
) -> dict[str, str]:
    statuses: dict[str, str] = {}
    for job in jobs:
        try:
            identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
        except JobDescriptionError:
            continue
        record = description_store.get(identity)
        current = record.current_version if record is not None else None
        provider_jobs = _requirements_provider_jobs(identity, current, provider_execution_store) if provider_execution_store is not None else ()
        active = next((job for job in provider_jobs if job.status in {"queued", "running"}), None)
        statuses[identity] = active.status if active is not None else requirement_store.status_for_job(identity, current)
    return statuses


def _approved_analysis_for_current_description(
    job_identity: str,
    current: DescriptionVersion | None,
    requirement_store: RequirementAnalysisStore,
) -> RequirementAnalysis | None:
    if current is None:
        return None
    for analysis in requirement_store.list_for_job(job_identity):
        if (
            analysis.description_version_id == current.id
            and analysis.approval_status == "approved"
            and analysis.review_status == "approved"
        ):
            return analysis
    return None


def _candidate_match_context(
    identity: str,
    output_dir: Path | None,
    database_path: Path | None,
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    match_store: CandidateMatchReportStore,
    profile_store: ProfileStore,
) -> CandidateMatchContext | None:
    requirements_context = _requirements_context(identity, output_dir, database_path, description_store, requirement_store)
    if requirements_context is None:
        return None
    current = requirements_context.current_description_version
    approved = _approved_analysis_for_current_description(identity, current, requirement_store)
    fingerprint = None
    if approved is not None:
        try:
            fingerprint = candidate_evidence_snapshot(profile_store).fingerprint
        except Exception:  # noqa: BLE001 - UI reports unavailable instead of exposing profile internals.
            fingerprint = None
    status = match_store.status_for_job(
        identity,
        current_description=current,
        approved_analysis=approved,
        evidence_fingerprint=fingerprint,
    )
    return CandidateMatchContext(
        identity,
        requirements_context.job,
        current,
        approved,
        match_store.latest_for_job(identity),
        match_store.list_for_job(identity),
        status,
        requirements_context.in_current_results,
    )


def _match_statuses(
    jobs: tuple[DailyJobRecord, ...],
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    match_store: CandidateMatchReportStore,
    profile_store: ProfileStore,
) -> dict[str, str]:
    statuses: dict[str, str] = {}
    try:
        fingerprint = candidate_evidence_snapshot(profile_store).fingerprint
    except Exception:  # noqa: BLE001 - missing profile makes matching unavailable.
        fingerprint = None
    for job in jobs:
        try:
            identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
        except JobDescriptionError:
            continue
        record = description_store.get(identity)
        current = record.current_version if record is not None else None
        approved = _approved_analysis_for_current_description(identity, current, requirement_store)
        statuses[identity] = match_store.status_for_job(
            identity,
            current_description=current,
            approved_analysis=approved,
            evidence_fingerprint=fingerprint,
        )
    return statuses


def _resume_context(
    identity: str,
    output_dir: Path | None,
    database_path: Path | None,
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    match_store: CandidateMatchReportStore,
    resume_store: ResumeVersionStore,
    profile_store: ProfileStore,
) -> ResumeContext | None:
    match_context = _candidate_match_context(identity, output_dir, database_path, description_store, requirement_store, match_store, profile_store)
    if match_context is None:
        return None
    dependencies = current_resume_dependencies(
        match_context.current_description_version,
        match_context.approved_analysis,
        match_context.report,
    )
    status = resume_store.status_for_job(identity, dependencies)
    return ResumeContext(
        identity,
        match_context.job,
        match_context.current_description_version,
        match_context.approved_analysis,
        match_context.report,
        resume_store.latest_for_job(identity),
        resume_store.list_for_job(identity),
        status,
        match_context.in_current_results,
    )


def _resume_statuses(
    jobs: tuple[DailyJobRecord, ...],
    description_store: JobDescriptionStore,
    requirement_store: RequirementAnalysisStore,
    match_store: CandidateMatchReportStore,
    resume_store: ResumeVersionStore,
    profile_store: ProfileStore,
) -> dict[str, str]:
    statuses: dict[str, str] = {}
    for job in jobs:
        try:
            identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
        except JobDescriptionError:
            continue
        context = _resume_context(identity, None, description_store.database_path, description_store, requirement_store, match_store, resume_store, profile_store)
        statuses[identity] = "unavailable" if context is None else context.status
    return statuses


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


def _job_row(
    job: DailyJobRecord,
    description_status: dict[str, bool] | None = None,
    requirement_status: dict[str, str] | None = None,
    match_status: dict[str, str] | None = None,
    resume_status: dict[str, str] | None = None,
) -> str:
    title = escape(job.jobTitle or "Untitled")
    href = _safe_href(job.applicationUrl or job.jobUrl)
    posting = f'<a href="{escape(href, quote=True)}" target="_blank" rel="noreferrer">Original posting</a>' if href else ""
    identity = _job_identity_or_none(job)
    if identity is None:
        open_link = '<span class="error">Invalid URL</span>'
        workflow = "Unavailable"
        title_html = title
    else:
        open_link = f'<a class="button" href="/job/{escape(identity, quote=True)}">Open</a>'
        workflow = _workflow_status(identity, description_status or {}, requirement_status or {}, match_status or {}, resume_status or {})
        title_html = f'<a href="/job/{escape(identity, quote=True)}">{title}</a>'
    location = short_location(job.location)
    work_mode = (job.workMode or "").strip()
    work_mode_html = "" if _same_location_mode(location, work_mode) else f'<div class="job-subtitle">{escape(_presentation_label(work_mode))}</div>'
    location_title = f' title="{escape(job.location or "", quote=True)}"' if job.location else ""
    salary_text = format_usd_salary(job.salary)
    salary = " &ndash; ".join(escape(line.strip(" -")) for line in salary_text.split("\n") if line.strip()) or '<span class="muted">Not listed</span>'
    source = escape(posting_board_name(job))
    pill_class = "failed" if workflow == "Requirements Review" and (requirement_status or {}).get(identity or "") == "failed" else _workflow_badge_class(workflow)
    return (
        "<tr>"
        f'<td class="job-primary"><div class="job-title">{title_html}</div><div class="job-subtitle">{escape(job.companyName)} · {source}</div><div class="job-subtitle">{posting}</div></td>'
        f'<td class="posted">{escape(format_posted_date(job.datePosted))}</td>'
        f'<td class="location"{location_title}>{escape(location)}{work_mode_html}</td>'
        f'<td class="salary">{salary}</td>'
        f'<td><span class="pill {pill_class}">{escape(workflow)}</span></td>'
        f"<td>{open_link}</td>"
        "</tr>"
    )


def _description_action(job: DailyJobRecord, description_status: dict[str, bool]) -> str:
    try:
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
    except JobDescriptionError:
        return '<span class="error">Invalid URL</span>'
    label = "View / Edit" if description_status.get(identity) else "Add"
    return f'<a href="/description/{escape(identity, quote=True)}">{label}</a>'


def _requirements_action(job: DailyJobRecord, requirement_status: dict[str, str]) -> str:
    try:
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
    except JobDescriptionError:
        return '<span class="error">Unavailable</span>'
    status = requirement_status.get(identity, "unavailable")
    labels = {
        "unavailable": "Unavailable",
        "analyze": "Analyze",
        "review": "Review",
        "approved": "Approved",
        "outdated": "Outdated",
        "failed": "Failed",
        "queued": "Queued",
        "running": "Running",
        "cancelled": "Cancelled",
        "interrupted": "Interrupted",
    }
    label = labels.get(status, "Review")
    if status == "unavailable":
        return f'<span class="meta">{label}</span>'
    return f'<a href="/requirements/{escape(identity, quote=True)}">{label}</a>'


def _match_action(job: DailyJobRecord, match_status: dict[str, str]) -> str:
    try:
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
    except JobDescriptionError:
        return '<span class="error">Unavailable</span>'
    status = match_status.get(identity, "unavailable")
    labels = {
        "unavailable": "Unavailable",
        "analyze": "Analyze",
        "view": "View Match",
        "outdated": "Outdated",
        "failed": "Failed",
    }
    label = labels.get(status, "View Match")
    if status == "unavailable":
        return f'<span class="meta">{label}</span>'
    return f'<a href="/match/{escape(identity, quote=True)}">{label}</a>'


def _resume_action(job: DailyJobRecord, resume_status: dict[str, str]) -> str:
    try:
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl).identity
    except JobDescriptionError:
        return '<span class="error">Unavailable</span>'
    status = resume_status.get(identity, "unavailable")
    labels = {
        "unavailable": "Unavailable",
        "generate": "Generate",
        "review": "Review",
        "validation_failed": "Validation Failed",
        "approved": "Approved",
        "outdated": "Outdated",
        "failed": "Failed",
    }
    label = labels.get(status, "Review")
    if status == "unavailable":
        return f'<span class="meta">{label}</span>'
    return f'<a href="/resume/{escape(identity, quote=True)}">{label}</a>'


def _usd_amount(amount: int | float) -> str:
    if isinstance(amount, float) and not amount.is_integer():
        return f"${amount:,.2f}"
    return f"${int(amount):,}"


def _same_location_mode(location: str, work_mode: str) -> bool:
    location_text = location.casefold().strip()
    mode_text = work_mode.casefold().strip()
    if not location_text or not mode_text:
        return False
    return location_text == mode_text or location_text.startswith(f"{mode_text} ") or location_text.startswith(f"{mode_text}+")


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


def _read_form(request: BaseHTTPRequestHandler) -> tuple[dict[str, list[str]], str | None]:
    try:
        length = int(request.headers.get("Content-Length", "0") or 0)
    except ValueError:
        _discard_body(request)
        return {}, "Invalid request length."
    if length > _MAX_FORM_BYTES:
        _discard_body(request)
        return {}, f"Request body must be {_MAX_FORM_BYTES:,} bytes or less."
    if length <= 0:
        return {}, None
    body = request.rfile.read(length)
    try:
        return parse_qs(body.decode("utf-8"), keep_blank_values=True), None
    except UnicodeDecodeError:
        return {}, "Request body must be UTF-8 form data."


def _form_value(form: dict[str, list[str]], key: str) -> str:
    values = form.get(key) or [""]
    return values[0]


def _valid_identity(value: str) -> bool:
    return bool(re.fullmatch(r"[0-9a-f]{64}", value))


def _not_found_page(message: str) -> str:
    return (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>Not found</title></head>"
        f"<body><p>{escape(message)}</p><p><a href=\"/\">Return to results</a></p></body></html>"
    )


def _send_bytes(request: BaseHTTPRequestHandler, status: int, content_type: str, payload: bytes) -> None:
    request.send_response(status)
    request.send_header("Content-Type", content_type)
    request.send_header("Content-Length", str(len(payload)))
    request.send_header("Cache-Control", "no-store")
    request.end_headers()
    request.wfile.write(payload)
