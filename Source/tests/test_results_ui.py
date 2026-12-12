from __future__ import annotations

import http.client
import json
import threading
import unittest
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import merge_and_save_daily_jobs
from jobfinder.discovery import DailyDiscoveryResult
from jobfinder.job_board_site_lists import JobBoardSite
from jobfinder.results_ui import ResultsApp, load_saved_board_results, refresh_saved_board_jobs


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


class RefreshFunctionTests(unittest.TestCase):
    @patch("jobfinder.results_ui.move_site_to_auth_required")
    @patch("jobfinder.results_ui.run_daily_discovery")
    @patch("jobfinder.results_ui.load_no_auth_sites")
    def test_refresh_uses_the_no_auth_board_scan(self, load_sites, run_discovery, move_site) -> None:
        load_sites.return_value = [JobBoardSite(name="Built In"), JobBoardSite(name="Dice")]
        run_discovery.return_value = DailyDiscoveryResult(
            jobs=[_job("Acme", "Software Engineer")],
            output_path=Path("jobs.json"),
            scanned_sites=["Built In"],
            authentication_required_sites=["Dice"],
        )
        messages: list[str] = []

        result = refresh_saved_board_jobs(output_dir=Path("database"), progress=messages.append)

        self.assertEqual(result.scanned_sites, ["Built In"])
        run_discovery.assert_called_once_with(
            output_dir=Path("database"),
            limit_per_query=100,
            search_page_count=5,
            source_names=["Built In", "Dice"],
            stop_on_authentication_required=True,
            progress=messages.append,
        )
        move_site.assert_called_once_with("Dice")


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
        self.assertIn(b"Refresh", body)
        self.assertIn(b"2026-12-11", body)
        self.assertNotIn(b"<script>", body)
        self.assertIn(b"&lt;script&gt;", body)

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

        status, location, _body = self._request("POST", "/refresh")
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

        first_status, _location, _body = self._request("POST", "/refresh")
        self.assertEqual(first_status, 303)
        self.assertTrue(started.wait(5))
        second_status, _location, _body = self._request("POST", "/refresh")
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
        self._request("POST", "/refresh")
        self._wait_until_idle(app)

        status, _location, body = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Refresh failed: board unavailable", body)
        self.assertIn(b"<button type=\"submit\">Refresh</button>", body)

    def test_unknown_path_is_not_found(self) -> None:
        self._serve(ResultsApp(output_dir=self.output_dir, refresh_action=self._unused_refresh))
        status, _location, body = self._request("GET", "/missing")
        self.assertEqual(status, 404)
        self.assertIn(b"Not found", body)

    def test_missing_database_renders_an_empty_list(self) -> None:
        results = load_saved_board_results(self.output_dir)
        self.assertEqual(results.jobs, ())
        self.assertIsNone(results.error)
        self.assertTrue(str(results.path).endswith("01-job-board-results\\jobs.json") or str(results.path).endswith("01-job-board-results/jobs.json"))

    def _serve(self, app: ResultsApp) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), app.handler_class())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _request(self, method: str, path: str) -> tuple[int, str | None, bytes]:
        assert self.server is not None
        port = self.server.server_address[1]
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request(method, path, body=b"" if method == "POST" else None)
            response = connection.getresponse()
            return response.status, response.getheader("Location"), response.read()
        finally:
            connection.close()

    def _wait_until_idle(self, app: ResultsApp) -> None:
        for _ in range(200):
            if not app.status().running:
                return
            threading.Event().wait(0.01)
        self.fail("refresh did not finish")

    def _unused_refresh(self, **_kwargs):
        raise AssertionError("refresh should not run")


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
