from __future__ import annotations

import http.client
import json
import re
import threading
import time
import unittest
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from io import StringIO
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlencode

from jobfinder import cli as jobfinder_cli
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import merge_and_save_daily_jobs
from jobfinder.discovery import DailyDiscoveryResult
from jobfinder.job_board_site_lists import JobBoardSite
from jobfinder.job_description_acquisition import FetchResponse
from jobfinder.job_descriptions import identity_for_application_url, sha256_text
from jobfinder.profile.models import EvidenceSource, ExperienceCategory, ExperienceRecord, ExperienceScope, TechnologyLink, VerificationStatus
from jobfinder.profile.store import ProfileStore
from jobfinder.board_job_store import BoardJobStore
from jobfinder.results_ui import (
    XAI_REQUIREMENTS_AUTHORIZATION,
    RefreshStatus,
    ResultsApp,
    SavedBoardResults,
    format_posted_date,
    format_usd_salary,
    load_saved_board_results,
    sort_jobs_by_posted_date,
    posting_board_name,
    refresh_saved_board_jobs,
    render_results_page,
    short_location,
)


def _hidden_value(body: bytes, name: str) -> str:
    match = re.search(rb'name="' + re.escape(name.encode("utf-8")) + rb'" value="([^"]*)"', body)
    if not match:
        raise AssertionError(f"Hidden field {name!r} was not found.")
    return match.group(1).decode("utf-8")
from jobfinder.ai.xai_provider import XAI_PROVIDER_ID
from jobfinder.job_requirements import OPERATION_TYPE, EXTRACTION_SCHEMA_VERSION, ExtractionUsage, RequirementExtractionResponse


def _job(company: str, title: str, url: str = "https://example.com/jobs/1") -> DailyJobRecord:
    return DailyJobRecord(
        companyName=company,
        jobTitle=title,
        jobUrl=url,
        applicationUrl=url,
        source="Built In",
        location="Remote",
        salary="100000",
        workMode="remote",
        classification="INCLUDE",
        rank=8,
    )


def _experience(description: str, technologies: tuple[str, ...]) -> ExperienceRecord:
    identifier = description.lower().replace(" ", "-")
    return ExperienceRecord(
        id=f"synthetic-{identifier}",
        scope=ExperienceScope.CAREER_WIDE.value,
        category=ExperienceCategory.SKILL.value,
        description=description,
        employment_id=None,
        verification_status=VerificationStatus.CANDIDATE_CONFIRMED.value,
        evidence_source=EvidenceSource.CANDIDATE_CONFIRMATION.value,
        source_ref="synthetic",
        source_text=description,
        date_start=None,
        date_end=None,
        date_text=None,
        notes=None,
        protected=True,
        import_key=f"synthetic:{identifier}",
        technologies=tuple(TechnologyLink(name, None, description) for name in technologies),
    )


def _xai_requirements_response(request_id: str) -> RequirementExtractionResponse:
    requirement = {
        "id": "req-csharp",
        "name": "C#",
        "original_wording": "Required: C#.",
        "normalized": "C#",
        "category": "programming_languages",
        "priority": "required",
        "source_excerpt": "Required: C#.",
        "minimum_years": None,
        "constraints": [],
        "alternatives": [],
        "notes": "",
        "review_status": "pending",
    }
    return RequirementExtractionResponse(
        request_id=request_id,
        schema_version=EXTRACTION_SCHEMA_VERSION,
        provider_id=XAI_PROVIDER_ID,
        model_id="grok-4.7",
        requirements=(requirement,),
        warnings=("synthetic xAI fixture",),
        errors=(),
        duration_ms=25,
        usage=ExtractionUsage(input_units=100, output_units=20),
        diagnostics={
            "provider_response_id": "resp-synthetic",
            "provider_status": "completed",
            "requested_model": "grok-4.7",
            "provider_model": "grok-4.7",
            "attempts": 1,
            "usage": {
                "input_tokens": 100,
                "output_tokens": 20,
                "cached_input_tokens": 0,
                "reasoning_tokens": 5,
                "total_tokens": 120,
                "provider_reported_cost_ticks": None,
            },
            "estimated_cost": {
                "estimated_usd": 0.001,
                "pricing_version": "xai.docs.2026-12-08",
                "source": "application_estimate_not_provider_bill",
            },
            "transport": {"events": [{"stage": "response_headers_received", "status": 200}]},
        },
    )


class RefreshFunctionTests(unittest.TestCase):
    @patch("jobfinder.results_ui.run_daily_discovery")
    @patch("jobfinder.results_ui.load_no_auth_sites")
    def test_refresh_uses_the_no_auth_board_scan(self, load_sites, run_discovery) -> None:
        load_sites.return_value = [JobBoardSite(name="Built In"), JobBoardSite(name="Dice")]
        run_discovery.return_value = DailyDiscoveryResult(
            jobs=[_job("Acme", "Software Engineer")],
            output_path=Path("jobs.json"),
            scanned_sites=["Built In"],
            authentication_required_sites=["Dice"],
        )
        messages: list[str] = []
        with TemporaryDirectory() as temporary:
            output_dir = Path(temporary)
            result = refresh_saved_board_jobs(output_dir=output_dir, progress=messages.append)
            saved = BoardJobStore(output_dir / "job-board.sqlite3").list_jobs()

        self.assertEqual(result.scanned_sites, ["Built In"])
        self.assertEqual([job.companyName for job in saved], ["Acme"])
        run_discovery.assert_called_once_with(
            output_dir=output_dir,
            limit_per_query=100,
            search_page_count=5,
            source_names=["Built In", "Dice"],
            stop_on_authentication_required=False,
            progress=messages.append,
        )


class CliActivationTests(unittest.TestCase):
    def test_ui_command_keeps_xai_requirements_disabled_by_default(self) -> None:
        with patch("jobfinder.cli.serve_results_ui") as serve_ui:
            jobfinder_cli.main(["ui"])

        serve_ui.assert_called_once_with(output_dir=None, port=8765, xai_requirements_enabled=False)

    def test_ui_command_propagates_explicit_xai_requirements_activation(self) -> None:
        with patch("jobfinder.cli.serve_results_ui") as serve_ui:
            jobfinder_cli.main(["ui", "--enable-xai-requirements"])

        serve_ui.assert_called_once_with(output_dir=None, port=8765, xai_requirements_enabled=True)

    def test_ui_command_help_documents_process_local_activation(self) -> None:
        output = StringIO()
        with patch("sys.stdout", output), self.assertRaises(SystemExit):
            jobfinder_cli.main(["ui", "--help"])

        help_text = output.getvalue()
        self.assertIn("--enable-xai-requirements", help_text)
        self.assertIn("Enable live xAI requirements extraction", help_text)
        self.assertIn("process. Still requires per-request authorization", help_text)
        self.assertIn("--output-dir", help_text)
        self.assertIn("--port", help_text)


class ResultsPageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.output_dir = Path(self.temporary.name)
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=5)
        self.temporary.cleanup()

    def test_page_lists_saved_jobs_and_escapes_text(self) -> None:
        merge_and_save_daily_jobs(
            [_job("<script>", "Senior Software Engineer", "https://jobs.example/apply/1")],
            output_dir=self.output_dir,
            generated_on=date(2026, 12, 11),
        )
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))

        status, _location, body = self._request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b"Senior Software Engineer", body)
        self.assertIn(b"https://jobs.example/apply/1", body)
        self.assertIn(b"Find New Jobs", body)
        self.assertIn(b"2026-12-11", body)
        self.assertNotIn(b"<script> \xc2\xb7", body)
        self.assertIn(b"&lt;script&gt;", body)

    def test_app_shell_initializes_persistent_theme_selector(self) -> None:
        merge_and_save_daily_jobs(
            [_job("Acme", "Senior Platform Engineer", "https://jobs.example/apply/theme")],
            output_dir=self.output_dir,
            generated_on=date(2026, 12, 11),
        )
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))

        status, _location, body = self._request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b'<html lang="en" data-theme="dark">', body)
        self.assertIn(b'localStorage.getItem(key)', body)
        self.assertIn(b'localStorage.setItem(key, preference)', body)
        self.assertIn(b'prefers-color-scheme: dark', body)
        self.assertIn(b'data-theme-choice="dark"', body)
        self.assertIn(b'data-theme-choice="light"', body)
        self.assertIn(b'data-theme-choice="system"', body)
        self.assertIn(b'aria-label="Use system theme"', body)

    def test_theme_css_uses_shared_tokens_and_resume_preview_exception(self) -> None:
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))

        status, _location, body = self._request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b"--app-bg: #0d1117;", body)
        self.assertIn(b"--sidebar-bg: #010409;", body)
        self.assertIn(b"--surface: #161b22;", body)
        self.assertIn(b"--text-primary: #e6edf3;", body)
        self.assertIn(b"--link: #58a6ff;", body)
        self.assertIn(b"html[data-theme=\"dark\"]", body)
        self.assertIn(b"background: var(--surface)", body)
        self.assertIn(b"background: var(--input-bg)", body)
        self.assertIn(b"outline: 2px solid var(--focus)", body)
        self.assertIn(b"--resume-page-bg: #ffffff;", body)
        self.assertIn(b"background: var(--resume-page-bg)", body)

    def test_saved_jobs_exposes_themed_ai_settings_panel(self) -> None:
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))

        status, _location, body = self._request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b'id="ai-settings"', body)
        self.assertIn(b"Provider configuration", body)
        self.assertIn(b"xai_direct_responses", body)
        self.assertIn(b"Disabled by default", body)
        self.assertIn(b"Response socket timeout", body)

    def test_refresh_merges_new_jobs_without_removing_saved_jobs(self) -> None:
        merge_and_save_daily_jobs(
            [_job("Saved Co", "Saved Role", "https://jobs.example/saved")],
            output_dir=self.output_dir,
            generated_on=date(2026, 12, 11),
        )

        def refresh_action(**kwargs):
            self.assertEqual(kwargs["limit_per_query"], 100)
            self.assertEqual(kwargs["search_page_count"], 5)
            added = _job("New Co", "New Role", "https://jobs.example/new")
            merge_and_save_daily_jobs([added], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
            kwargs["progress"]("Scanning Built In.")
            return DailyDiscoveryResult(
                jobs=[added],
                output_path=self.output_dir / "01-job-board-results" / "jobs.json",
                scanned_sites=["Built In"],
            )

        app = ResultsApp(output_dir=self.output_dir, refresh_action=refresh_action)
        self._serve(app)

        status, location, _body = self._request("POST", "/refresh", body=self._form({"csrf_token": app.csrf_token}))
        self.assertEqual(status, 303)
        self.assertEqual(location, "/")
        self._wait_until_idle(app)

        _status, _location, body = self._request("GET", "/")
        self.assertIn(b"Saved Role", body)
        self.assertIn(b"New Role", body)
        self.assertIn(b"Refresh finished. Collected 1 jobs. Scanned: Built In.", body)

    def test_second_refresh_does_not_start_another_scan(self) -> None:
        started = threading.Event()
        release = threading.Event()
        calls = {"count": 0}

        def refresh_action(**_kwargs):
            calls["count"] += 1
            started.set()
            self.assertTrue(release.wait(5))
            return DailyDiscoveryResult(jobs=[], output_path=self.output_dir / "jobs.json")

        app = ResultsApp(output_dir=self.output_dir, refresh_action=refresh_action)
        self._serve(app)

        first_status, _location, _body = self._request("POST", "/refresh", body=self._form({"csrf_token": app.csrf_token}))
        self.assertEqual(first_status, 303)
        self.assertTrue(started.wait(5))
        second_status, _location, _body = self._request("POST", "/refresh", body=self._form({"csrf_token": app.csrf_token}))
        self.assertEqual(second_status, 303)
        self.assertEqual(calls["count"], 1)
        self.assertTrue(app.status().running)

        release.set()
        self._wait_until_idle(app)
        self.assertEqual(calls["count"], 1)
        self.assertFalse(app.status().running)

    def test_failed_refresh_is_shown_and_can_be_tried_again(self) -> None:
        def refresh_action(**_kwargs):
            raise RuntimeError("board unavailable")

        app = ResultsApp(output_dir=self.output_dir, refresh_action=refresh_action)
        self._serve(app)
        self._request("POST", "/refresh", body=self._form({"csrf_token": app.csrf_token}))
        self._wait_until_idle(app)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Refresh failed: board unavailable", body)
        self.assertIn(b"<button type=\"submit\">Find New Jobs</button>", body)

    def test_unknown_path_is_not_found(self) -> None:
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))
        status, _location, body = self._request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertIn(b"Not found", body)

    def test_missing_database_renders_an_empty_list(self) -> None:
        results = load_saved_board_results(self.output_dir)
        self.assertEqual(results.jobs, ())
        self.assertIsNone(results.error)
        self.assertTrue(results.path.name == "job-board.sqlite3")

    def test_description_action_opens_editor_and_saves_manual_description(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/1?req=abc")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(f"/job/{identity}".encode("utf-8"), body)
        self.assertIn(b">Open<", body)

        status, _location, body = self._request("GET", f"/description/{identity}")
        self.assertEqual(status, 200)
        self.assertIn(b"Description preview", body)
        self.assertIn(b"Edit Description", body)
        self.assertIn(b"Manual paste", body)
        self.assertNotIn(b"<script>alert", body)

        description = "Line one\nLine two <script>alert(1)</script>"
        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form({"csrf_token": app.csrf_token, "description": description}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved version 1.", body)
        self.assertIn(b"Line two &lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn(b"Line two <script>", body)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Description Ready", body)

    def test_description_save_rejects_empty_and_duplicate_content(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/1")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form({"csrf_token": app.csrf_token, "description": "   "}),
        )
        self.assertEqual(status, 400)
        self.assertIn(b"Description text is required.", body)

        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form({"csrf_token": app.csrf_token, "description": "First version"}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved version 1.", body)
        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form({"csrf_token": app.csrf_token, "description": "First version"}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"no duplicate version was created", body)
        self.assertEqual(len(app.description_store.list_versions(identity)), 1)

    def test_description_retrieve_reviews_acquired_content_before_saving(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/retrieve")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        html = """
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"JobPosting","title":"Software Engineer",
         "description":"<p>Responsibilities include services.</p><p>Requirements include Python testing.</p>"}
        </script></head></html>
        """
        calls: list[str] = []

        def fetch(url: str) -> FetchResponse:
            calls.append(url)
            return FetchResponse(url=url, text=html)

        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh, description_acquisition_fetcher=fetch)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/retrieve",
            body=self._form({"csrf_token": app.csrf_token}),
        )

        self.assertEqual(status, 200)
        self.assertEqual(calls, [job.jobUrl])
        self.assertIn(b"Review and save", body)
        self.assertIn(b"Acquisition method: Schema Org Jobposting", body)
        self.assertNotIn(b"Acquisition method: Manual Paste", body)
        self.assertIn(b"Description preview", body)
        self.assertIn(b"Edit Description", body)
        self.assertIn(b"Requirements include Python testing", body)
        self.assertIn(b"schema_org_jobposting", body)
        self.assertFalse(app.description_store.has_current_description(identity))
        self.assertEqual(len(app.description_store.list_acquisition_attempts(identity)), 1)

        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "description": "Responsibilities include services.\nRequirements include Python testing.",
                    "acquisition_method": "schema_org_jobposting",
                    "acquisition_source_url": job.jobUrl,
                    "acquisition_source_label": "jobs.example",
                }
            ),
        )
        self.assertEqual(status, 200)
        version = app.description_store.get(identity).current_version  # type: ignore[union-attr]
        self.assertEqual(version.acquisition_method, "schema_org_jobposting")  # type: ignore[union-attr]

    def test_description_edited_acquisition_draft_is_saved_as_manual_correction(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/corrected")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        original = "Responsibilities include services.\nRequirements include Python testing."
        edited = original + "\nCorrection: posting also mentions API design."
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request(
            "POST",
            f"/description/{identity}/save",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "description": edited,
                    "acquisition_method": "schema_org_jobposting",
                    "acquisition_source_url": job.jobUrl,
                    "acquisition_source_label": "jobs.example",
                    "acquisition_original_sha256": sha256_text(original),
                }
            ),
        )

        self.assertEqual(status, 200)
        version = app.description_store.get(identity).current_version  # type: ignore[union-attr]
        self.assertEqual(version.acquisition_method, "manual_correction")  # type: ignore[union-attr]
        self.assertEqual(version.source_label, "Manual correction from jobs.example")  # type: ignore[union-attr]

    def test_description_preview_formats_and_sanitizes_review_draft(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/preview")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        app.description_store.save_acquisition_attempt(
            job=job,
            status="complete",
            method="schema_org_jobposting",
            original_url=job.jobUrl,
            final_url=job.jobUrl,
            completeness="complete",
            source_label="jobs.example",
            description_text="\n\n".join(
                [
                    "Role Overview",
                    "Build reliable services for internal teams.",
                    "Requirements",
                    "- Python",
                    "- Testing <script>alert(1)</script>",
                ]
            ),
        )
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", f"/description/{identity}")

        self.assertEqual(status, 200)
        self.assertIn(b"<h3>Role Overview</h3>", body)
        self.assertIn(b"<li>Python</li>", body)
        self.assertIn(b"Testing &lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn(b"<script>alert", body)
        self.assertIn(b"Canonical description text", body)

    def test_description_auto_acquisition_starts_once_and_keeps_review_draft_unsaved(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/auto")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        started = threading.Event()
        release = threading.Event()
        calls: list[str] = []
        html = """
        <html><head><script type="application/ld+json">
        {"@context":"https://schema.org","@type":"JobPosting","title":"Software Engineer",
         "description":"<p>Responsibilities include platform services.</p><p>Requirements include Python and tests.</p>"}
        </script></head></html>
        """

        def fetch(url: str) -> FetchResponse:
            calls.append(url)
            started.set()
            release.wait(timeout=5)
            return FetchResponse(url=url, text=html)

        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh, description_acquisition_fetcher=fetch)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", f"/description/{identity}")

        self.assertEqual(status, 200)
        self.assertTrue(started.wait(timeout=2))
        self.assertIn(b"Automatic acquisition is in progress", body)
        status, _location, body = self._request("GET", f"/description/{identity}")
        self.assertEqual(status, 200)
        self.assertEqual(calls, [job.jobUrl])

        release.set()
        for _ in range(50):
            attempts = app.description_store.list_acquisition_attempts(identity)
            if attempts:
                break
            time.sleep(0.05)
        self.assertEqual(len(app.description_store.list_acquisition_attempts(identity)), 1)
        self.assertFalse(app.description_store.has_current_description(identity))

        status, _location, body = self._request("GET", f"/description/{identity}")
        self.assertEqual(status, 200)
        self.assertIn(b"Retrieved content is awaiting review", body)
        self.assertIn(b"Requirements include Python and tests", body)
        self.assertEqual(calls, [job.jobUrl])

    def test_description_refresh_does_not_execute_on_page_load_when_saved(self) -> None:
        job = _job("Acme", "Software Engineer", "https://jobs.example/apply/refresh")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        calls: list[str] = []
        app = ResultsApp(
            output_dir=self.output_dir,
            refresh_action=self._unused_refresh,
            description_acquisition_fetcher=lambda url: calls.append(url) or FetchResponse(url=url, text=""),
        )
        app.description_store.save_manual_description(job=job, description_text="Manual correction")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", f"/description/{identity}")

        self.assertEqual(status, 200)
        self.assertIn(b"Refresh Description", body)
        self.assertEqual(calls, [])

    def test_description_requires_valid_token_and_known_job(self) -> None:
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)
        unknown = "0" * 64

        status, _location, body = self._request(
            "POST",
            f"/description/{unknown}/save",
            body=self._form({"csrf_token": "bad", "description": "text"}),
        )
        self.assertEqual(status, 403)
        self.assertIn(b"Invalid form token", body)

        status, _location, body = self._request("GET", f"/description/{unknown}")
        self.assertEqual(status, 404)
        self.assertIn(b"Unknown job identity", body)

    def test_requirements_action_runs_mock_review_approve_and_marks_outdated(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/1?req=r2")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(
            job=job,
            description_text="\n".join(
                [
                    "Required: 5 years of software development experience.",
                    "Preferred: React or Angular.",
                    "Responsibilities: Build APIs.",
                    "Remote in the United States only.",
                ]
            ),
        )
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(f"/job/{identity}".encode("utf-8"), body)
        self.assertIn(b"Description Ready", body)

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form({"csrf_token": app.csrf_token}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved mock analysis version 1.", body)
        self.assertIn(b"React or Angular", body)
        self.assertIn(b"deterministic_mock_requirements", body)

        analysis = app.requirement_store.latest_for_job(identity)
        self.assertIsNotNone(analysis)
        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/approve",
            body=self._form({"csrf_token": app.csrf_token, "analysis_id": str(analysis.id)}),  # type: ignore[union-attr]
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Approved analysis version 1.", body)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Requirements Approved", body)

        app.description_store.save_manual_description(job=job, description_text="Required: SQL.")
        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Requirements Review", body)

    def test_requirements_review_saves_human_correction_and_escapes_output(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/2?req=r2")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(
            job=job,
            description_text="Required: 3 years of C# experience.\nPreferred: React or Angular.",
        )
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        self._request("POST", f"/requirements/{identity}/analyze", body=self._form({"csrf_token": app.csrf_token}))
        analysis = app.requirement_store.latest_for_job(identity)
        self.assertIsNotNone(analysis)
        requirement = analysis.requirements[0]  # type: ignore[union-attr]

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/save",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "analysis_id": str(analysis.id),  # type: ignore[union-attr]
                    "requirement_count": "1",
                    "req_0_id": str(requirement["id"]),
                    "req_0_name": "C# <script>",
                    "req_0_original_wording": str(requirement["original_wording"]),
                    "req_0_normalized": "c sharp",
                    "req_0_category": "programming_languages",
                    "req_0_priority": "required",
                    "req_0_source_excerpt": "Required: 3 years of C# experience.",
                    "req_0_minimum_years": "3",
                    "req_0_constraints": "",
                    "req_0_notes": "reviewed",
                    "req_0_alternatives": "",
                }
            ),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved reviewed analysis version 2.", body)
        self.assertIn(b"C# &lt;script&gt;", body)
        self.assertNotIn(b"C# <script>", body)

    def test_requirements_unavailable_without_description_and_requires_token(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/3?req=r2")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Discovered", body)

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form({"csrf_token": "bad"}),
        )
        self.assertEqual(status, 400)
        self.assertIn(b"Invalid form token", body)

    def test_xai_requirements_provider_is_disabled_by_default(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/xai-disabled")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "provider": XAI_PROVIDER_ID,
                    "xai_authorization": XAI_REQUIREMENTS_AUTHORIZATION,
                }
            ),
        )

        self.assertEqual(status, 400)
        self.assertIn(b"Live xAI requirements extraction is disabled", body)
        self.assertEqual(app.provider_execution_store.list_jobs(), ())

    def test_cli_activation_exposes_xai_controls_without_bypassing_authorization(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/xai-enabled-auth")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh, xai_requirements_enabled=True)
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", f"/requirements/{identity}")

        self.assertEqual(status, 200)
        self.assertIn(b"Queue xAI requirements extraction", body)
        self.assertNotIn(b"Live xAI execution is disabled by default", body)
        self.assertEqual(app.provider_execution_store.list_jobs(), ())

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "provider": XAI_PROVIDER_ID,
                    "xai_authorization": "not the authorization phrase",
                }
            ),
        )

        self.assertEqual(status, 400)
        self.assertIn(b"The live xAI authorization phrase did not match.", body)
        self.assertEqual(app.provider_execution_store.list_jobs(), ())

    def test_xai_requirements_background_execution_persists_analysis_usage_and_cost(self) -> None:
        release = threading.Event()
        test_case = self
        provider_calls: list[str] = []

        class FakeXaiProvider:
            def __init__(self, config):
                self.config = config

            def extract_requirements(self, request):
                self.config.validate()
                provider_calls.append(request.request_id)
                test_case.assertTrue(release.wait(5))
                return _xai_requirements_response(request.request_id)

        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/xai-success")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(
            output_dir=self.output_dir,
            refresh_action=self._unused_refresh,
            xai_requirements_enabled=True,
            xai_provider_factory=FakeXaiProvider,
        )
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        status, _location, body = self._request("GET", f"/requirements/{identity}")
        self.assertEqual(status, 200)
        authorization_id = _hidden_value(body, "xai_authorization_id")

        status, _location, body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "provider": XAI_PROVIDER_ID,
                    "xai_authorization": XAI_REQUIREMENTS_AUTHORIZATION,
                    "xai_authorization_id": authorization_id,
                }
            ),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Queued xAI requirements extraction", body)
        jobs = app.provider_execution_store.list_jobs()
        self.assertEqual(len(jobs), 1)
        self.assertIn(jobs[0].status, {"queued", "running"})

        duplicate_status, _location, duplicate_body = self._request(
            "POST",
            f"/requirements/{identity}/analyze",
            body=self._form(
                {
                    "csrf_token": app.csrf_token,
                    "provider": XAI_PROVIDER_ID,
                    "xai_authorization": XAI_REQUIREMENTS_AUTHORIZATION,
                    "xai_authorization_id": authorization_id,
                }
            ),
        )
        self.assertEqual(duplicate_status, 200)
        self.assertIn(b"active xAI requirements extraction already exists", duplicate_body)
        self.assertEqual(len(app.provider_execution_store.list_jobs()), 1)

        release.set()
        self._wait_for(lambda: app.provider_execution_store.list_jobs()[0].status == "completed")
        completed = app.provider_execution_store.list_jobs()[0]
        analysis = app.requirement_store.latest_for_job(identity)
        self.assertIsNotNone(analysis)
        self.assertEqual(analysis.provider_id, XAI_PROVIDER_ID)  # type: ignore[union-attr]
        self.assertEqual(completed.result_kind, "requirements_analysis")
        self.assertEqual(completed.result_id, analysis.id)  # type: ignore[union-attr]
        self.assertEqual(completed.usage_json["input_tokens"], 100)
        self.assertEqual(completed.usage_json["provider_response_id"], "resp-synthetic")
        self.assertEqual(completed.estimated_cost_json["estimated_usd"], 0.001)
        self.assertEqual(provider_calls, [completed.request_id])

    def test_xai_requirements_requires_single_use_authorization_transaction(self) -> None:
        calls: list[str] = []

        class FakeXaiProvider:
            def __init__(self, config):
                self.config = config

            def extract_requirements(self, request):
                calls.append(request.request_id)
                return _xai_requirements_response(request.request_id)

        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/xai-single-use")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(
            output_dir=self.output_dir,
            refresh_action=self._unused_refresh,
            xai_requirements_enabled=True,
            xai_provider_factory=FakeXaiProvider,
        )
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        status, _location, body = self._request("GET", f"/requirements/{identity}")
        self.assertEqual(status, 200)
        authorization_id = _hidden_value(body, "xai_authorization_id")

        form = {
            "csrf_token": app.csrf_token,
            "provider": XAI_PROVIDER_ID,
            "xai_authorization": XAI_REQUIREMENTS_AUTHORIZATION,
            "xai_authorization_id": authorization_id,
        }
        first_status, _location, first_body = self._request("POST", f"/requirements/{identity}/analyze", body=self._form(form))
        second_status, _location, second_body = self._request("POST", f"/requirements/{identity}/analyze", body=self._form(form))

        self.assertEqual(first_status, 200)
        self.assertEqual(second_status, 200)
        self.assertIn(b"Queued xAI requirements extraction", first_body)
        self.assertIn(b"active xAI requirements extraction already exists", second_body)
        self._wait_for(lambda: app.provider_execution_store.list_jobs()[0].status == "completed")
        self.assertEqual(len(app.provider_execution_store.list_jobs()), 1)
        self.assertEqual(calls, [app.provider_execution_store.list_jobs()[0].request_id])

        status, _location, body = self._request("GET", f"/requirements/{identity}")
        new_authorization_id = _hidden_value(body, "xai_authorization_id")
        self.assertNotEqual(new_authorization_id, authorization_id)
        reanalysis_form = {**form, "xai_authorization_id": new_authorization_id}
        status, _location, body = self._request("POST", f"/requirements/{identity}/analyze", body=self._form(reanalysis_form))
        self.assertEqual(status, 200)
        self._wait_for(lambda: len(app.provider_execution_store.list_jobs()) == 2 and app.provider_execution_store.list_jobs()[0].status == "completed")
        self.assertEqual(len(app.provider_execution_store.list_jobs()), 2)

    def test_dashboard_counts_approved_requirements_independent_of_active_workflow_status(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/dashboard-metrics")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        description = app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        self._request("POST", f"/requirements/{identity}/analyze", body=self._form({"csrf_token": app.csrf_token}))
        analysis = app.requirement_store.latest_for_job(identity)
        approved = app.requirement_store.approve(analysis.id, current_description_version=description.version)  # type: ignore[union-attr]
        self.assertEqual(approved.approval_status, "approved")
        app.provider_execution_store.enqueue(
            request_id="ui11-queued-xai",
            operation_type=OPERATION_TYPE,
            provider_id=XAI_PROVIDER_ID,
            model_id="grok-4.7",
            dependencies={
                "job_identity": identity,
                "description_version_id": description.version.id,
                "description_content_sha256": description.version.content_sha256,
            },
            model_config={"model": "grok-4.7"},
        )

        status, _location, body = self._request("GET", "/")

        self.assertEqual(status, 200)
        self.assertIn(b"Requirements approved</span><strong>1</strong>", body)
        self.assertIn(b"Analyzing", body)

    def test_jobs_workspace_filters_searches_and_paginates(self) -> None:
        jobs = [
            _job("Acme", "Platform Engineer", "https://jobs.example/apply/filter-1"),
            _job("Beta", "Data Engineer", "https://jobs.example/apply/filter-2"),
            _job("Gamma", "Frontend Engineer", "https://jobs.example/apply/filter-3"),
        ]
        merge_and_save_daily_jobs(jobs, output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        self._serve(app)

        status, _location, body = self._request("GET", "/?q=Platform")
        self.assertEqual(status, 200)
        self.assertIn(b"Platform Engineer", body)
        self.assertNotIn(b"Data Engineer", body)

        status, _location, body = self._request("GET", "/?page_size=1&page=2")
        self.assertEqual(status, 200)
        self.assertIn(b"Page 2 of 3", body)
        self.assertIn(b"Showing 2-2 of 3", body)

    def test_job_overview_page_shows_tabs_and_application_placeholder(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/detail")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity

        status, _location, body = self._request("GET", f"/job/{identity}")
        self.assertEqual(status, 200)
        self.assertIn(b"Overview", body)
        self.assertIn(b"Description", body)
        self.assertIn(b"Requirements", body)
        self.assertIn(b"Workflow Overview", body)
        self.assertIn(b"Recommended next action", body)
        self.assertIn(b"Future milestone", body)

    def test_requirements_page_uses_technical_details_and_safe_refresh_script(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/details")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        app = ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh)
        description = app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        app.provider_execution_store.enqueue(
            request_id="ui11-active-refresh",
            operation_type=OPERATION_TYPE,
            provider_id=XAI_PROVIDER_ID,
            model_id="grok-4.7",
            dependencies={
                "job_identity": identity,
                "description_version_id": description.version.id,
                "description_content_sha256": description.version.content_sha256,
            },
            model_config={"model": "grok-4.7"},
        )

        status, _location, body = self._request("GET", f"/requirements/{identity}")

        self.assertEqual(status, 200)
        self.assertIn(b"<summary>Technical Details</summary>", body)
        self.assertIn(b"Automatic refresh paused because this page has unsaved input.", body)
        self.assertNotIn(b"http-equiv=\"refresh\"", body)

    def test_candidate_match_action_generates_report_and_marks_outdated_after_profile_change(self) -> None:
        job = _job("Acme", "Platform Engineer", "https://jobs.example/apply/4?req=r3")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        profile_path = self.output_dir / "profile.sqlite3"
        profile = ProfileStore(profile_path)
        profile.initialize()
        profile.add_experience(_experience("C# application development", ("C#",)))
        app = ResultsApp(output_dir=self.output_dir, profile_database_path=profile_path, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        self._request("POST", f"/requirements/{identity}/analyze", body=self._form({"csrf_token": app.csrf_token}))
        analysis = app.requirement_store.latest_for_job(identity)
        current = app.description_store.get(identity).current_version  # type: ignore[union-attr]
        approved = app.requirement_store.approve(analysis.id, current_description_version=current)  # type: ignore[union-attr]
        self.assertEqual(approved.approval_status, "approved")

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Requirements Approved", body)

        status, _location, body = self._request(
            "POST",
            f"/match/{identity}/analyze",
            body=self._form({"csrf_token": app.csrf_token}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved candidate match report version 1.", body)
        self.assertIn(b"Confirmed Match", body)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Match Review", body)

        profile.add_experience(_experience("SQL Server", ("SQL Server",)))
        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Match Review", body)

    def test_resume_action_generates_edits_and_approves_mock_resume(self) -> None:
        job = _job("Acme", "Resume Engineer", "https://jobs.example/apply/5?req=r4")
        merge_and_save_daily_jobs([job], output_dir=self.output_dir, generated_on=date(2026, 12, 11))
        profile_path = self.output_dir / "profile-r4.sqlite3"
        profile = ProfileStore(profile_path)
        profile.initialize()
        profile.add_experience(_experience("C# application development", ("C#",)))
        app = ResultsApp(output_dir=self.output_dir, profile_database_path=profile_path, refresh_action=self._unused_refresh)
        app.description_store.save_manual_description(job=job, description_text="Required: C#.")
        self._serve(app)
        identity = identity_for_application_url(job.applicationUrl).identity
        self._request("POST", f"/requirements/{identity}/analyze", body=self._form({"csrf_token": app.csrf_token}))
        analysis = app.requirement_store.latest_for_job(identity)
        current = app.description_store.get(identity).current_version  # type: ignore[union-attr]
        approved = app.requirement_store.approve(analysis.id, current_description_version=current)  # type: ignore[union-attr]
        self._request("POST", f"/match/{identity}/analyze", body=self._form({"csrf_token": app.csrf_token}))

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Match Review", body)

        status, _location, body = self._request(
            "POST",
            f"/resume/{identity}/generate",
            body=self._form({"csrf_token": app.csrf_token}),
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Saved mock resume version 1.", body)
        self.assertIn(b"Integrity validation", body)
        self.assertIn(b"Mock-generated resumes", body)
        self.assertIn(b"resume-preview", body)
        self.assertIn(b"<summary>Advanced Editor</summary>", body)
        self.assertNotIn(b"<pre>", body)
        self.assertNotIn(b"**Matched", body)

        version = app.resume_store.latest_for_job(identity)
        self.assertIsNotNone(version)
        status, _location, body = self._request(
            "POST",
            f"/resume/{identity}/approve",
            body=self._form({"csrf_token": app.csrf_token, "resume_version_id": str(version.id)}),  # type: ignore[union-attr]
        )
        self.assertEqual(status, 200)
        self.assertIn(b"Approved resume version 1.", body)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Resume Ready", body)

    def _serve(self, app: ResultsApp) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.handler_class())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _request(self, method: str, path: str, *, body: bytes | None = None) -> tuple[int, str | None, bytes]:
        assert self.server is not None
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            headers = {"Content-Type": "application/x-www-form-urlencoded"} if body is not None else {}
            connection.request(method, path, body=body if body is not None else (b"" if method == "POST" else None), headers=headers)
            response = connection.getresponse()
            return response.status, response.getheader("Location"), response.read()
        finally:
            connection.close()

    def _form(self, values: dict[str, str]) -> bytes:
        return urlencode(values).encode("utf-8")

    def _wait_until_idle(self, app: ResultsApp) -> None:
        for _ in range(200):
            if not app.status().running:
                return
            threading.Event().wait(0.01)
        self.fail("refresh did not finish")

    def _wait_for(self, predicate) -> None:
        for _ in range(500):
            if predicate():
                return
            threading.Event().wait(0.01)
        self.fail("condition did not become true")

    def _unused_refresh(self, **_kwargs):
        raise AssertionError("refresh should not run")


class PostingBoardTests(unittest.TestCase):
    def test_known_boards_come_from_the_application_link(self) -> None:
        cases = (
            ("https://job-boards.greenhouse.io/acme/jobs/1", "Greenhouse"),
            ("https://jobs.ashbyhq.com/acme/1", "Ashby"),
            ("https://jobs.lever.co/acme/1", "Lever"),
            ("https://nvidia.wd5.myworkdayjobs.com/en-US/job/1", "Workday"),
            ("https://www.dice.com/job-detail/1", "Dice"),
            ("https://www.linkedin.com/jobs/view/1", "LinkedIn"),
            ("https://builtin.com/job/example/1", "Built In"),
            ("https://www.ziprecruiter.com/jobs/software-engineer-1", "ZipRecruiter"),
            ("https://www.monster.com/job-openings/software-engineer-1", "Monster"),
        )
        for url, expected in cases:
            with self.subTest(url=url):
                self.assertEqual(posting_board_name(_job("Acme", "Software Engineer", url)), expected)

    def test_redirect_uses_the_career_site_inside_the_link(self) -> None:
        url = (
            "https://ad.doubleclick.net/ddm/clk/1;2;f"
            "?https://www.capitalonecareers.com/job/1"
        )
        self.assertEqual(posting_board_name(_job("Capital One", "Software Engineer", url)), "capitalonecareers.com")

    def test_page_shows_the_posting_board_instead_of_the_scanned_board(self) -> None:
        job = _job("Acme", "Software Engineer", "https://job-boards.greenhouse.io/acme/jobs/1")
        page = render_results_page(
            SavedBoardResults(Path("jobs.json"), "2026-12-11", (job,)),
            RefreshStatus(False, "Showing saved results.", (), None, (), (), (), None),
        )
        self.assertIn(">Greenhouse<", page)
        self.assertNotIn(">Built In<", page)


class SalaryAndLocationTests(unittest.TestCase):
    def test_salary_displays_as_us_dollars(self) -> None:
        self.assertEqual(format_usd_salary("USD 286200 - 359300 YEAR"), "$286,200 -\n$359,300 / annual")
        self.assertEqual(format_usd_salary("USD 210000 - 210000 YEAR"), "$210,000 / annual")
        self.assertEqual(format_usd_salary("USD 100 - 200 HOUR"), "$100 -\n$200 / hour")
        self.assertEqual(format_usd_salary("$60/hr - $100/hr"), "$60 -\n$100 / hour")
        self.assertEqual(format_usd_salary("$120k - $150k"), "$120,000 -\n$150,000")
        self.assertEqual(format_usd_salary(None), "")
        self.assertEqual(format_usd_salary("EUR 100000 YEAR"), "EUR 100000 YEAR")

    def test_location_keeps_the_first_place(self) -> None:
        self.assertEqual(short_location("McLean, Virginia, USA"), "McLean, VA")
        self.assertEqual(short_location("Orlando, FL, US"), "Orlando, FL")
        self.assertEqual(short_location("USA"), "USA")
        self.assertEqual(short_location("Remote"), "Remote")
        self.assertEqual(
            short_location("Texas, USA; Allen, Texas, USA; Illinois, USA"),
            "TX +2",
        )

    def test_page_omits_classification_and_shows_dollars(self) -> None:
        job = _job("Acme", "Software Engineer", "https://example.com/jobs/1")
        job = DailyJobRecord(
            companyName=job.companyName,
            jobTitle=job.jobTitle,
            jobUrl=job.jobUrl,
            applicationUrl=job.applicationUrl,
            source=job.source,
            location="San Francisco, California, USA",
            salary="USD 169000 - 240000 YEAR",
            workMode="remote",
            classification="INCLUDE",
            rank=8,
        )
        page = render_results_page(
            SavedBoardResults(Path("jobs.json"), "2026-12-11", (job,)),
            RefreshStatus(False, "Showing saved results.", (), None, (), (), (), None),
        )
        self.assertNotIn(">Classification<", page)
        self.assertNotIn(">Rank<", page)
        self.assertIn("$169,000 &ndash; $240,000 / annual", page)
        self.assertIn("jobs-table", page)
        self.assertIn("min-width: 960px", page)
        self.assertIn(">San Francisco, CA<", page)
        self.assertIn('title="San Francisco, California, USA"', page)
        self.assertIn("Workflow", page)


class PostedDateOrderTests(unittest.TestCase):
    def test_newest_origin_posted_date_comes_first(self) -> None:
        older = _job("Old Co", "Older Role")
        newer = _job("New Co", "Newer Role", "https://example.com/jobs/2")
        missing = _job("Missing Co", "Undated Role", "https://example.com/jobs/3")
        ordered = sort_jobs_by_posted_date(
            (
                older.__class__(**{**older.__dict__, "datePosted": "2026-08-12"}),
                newer.__class__(**{**newer.__dict__, "datePosted": "2026-08-19T14:30:53.000Z"}),
                missing.__class__(**{**missing.__dict__, "datePosted": None}),
            )
        )
        self.assertEqual([job.companyName for job in ordered], ["New Co", "Old Co", "Missing Co"])

    def test_page_shows_the_posted_date_in_that_order(self) -> None:
        first = DailyJobRecord(
            companyName="New Co",
            jobTitle="Newer Role",
            jobUrl="https://example.com/jobs/2",
            applicationUrl="https://example.com/jobs/2",
            source="Dice",
            datePosted="2026-08-19T14:30:53.000Z",
        )
        second = DailyJobRecord(
            companyName="Old Co",
            jobTitle="Older Role",
            jobUrl="https://example.com/jobs/1",
            applicationUrl="https://example.com/jobs/1",
            source="Dice",
            datePosted="2026-08-12",
        )
        page = render_results_page(
            SavedBoardResults(Path("jobs.sqlite3"), "2026-12-11", sort_jobs_by_posted_date((second, first))),
            RefreshStatus(False, "Showing saved results.", (), None, (), (), (), None),
        )
        self.assertLess(page.index("Newer Role"), page.index("Older Role"))
        self.assertIn(">8-19-2026<", page)
        self.assertIn(">8-12-2026<", page)
        self.assertIn(">Posted<", page)
        self.assertEqual(format_posted_date("2026-01-05"), "1-05-2026")
        self.assertEqual(format_posted_date("2026-10-05"), "10-05-2026")


class StatusJsonTests(unittest.TestCase):
    def test_status_reports_the_latest_progress_message(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        release = threading.Event()

        def refresh_action(**kwargs):
            kwargs["progress"]("Scanning Dice, page 2.")
            self.assertTrue(release.wait(5))
            return DailyDiscoveryResult(jobs=[], output_path=Path("jobs.json"))

        app = ResultsApp(output_dir=Path(temporary.name), refresh_action=refresh_action)
        self.assertTrue(app.start_refresh())
        for _ in range(50):
            if "Scanning Dice" in app.status().message:
                break
            threading.Event().wait(0.01)
        payload = json.loads(app.status_json())
        self.assertTrue(payload["running"])
        self.assertEqual(payload["message"], "Scanning Dice, page 2.")
        release.set()
        for _ in range(50):
            if not app.status().running:
                break
            threading.Event().wait(0.01)
        self.assertFalse(app.status().running)
