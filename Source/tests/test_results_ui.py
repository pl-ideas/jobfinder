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
from jobfinder.board_job_store import BoardJobStore
from jobfinder.results_ui import (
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
        self.assertTrue(results.path.name == "job-board.sqlite3")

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
        self.assertIn("$169,000 -<br>$240,000 / annual", page)
        self.assertIn("width: 16rem", page)
        self.assertIn("width: 11rem", page)
        self.assertIn(">San Francisco, CA<", page)
        self.assertIn('title="San Francisco, California, USA"', page)
        self.assertIn("th.salary", page)
        self.assertIn("th.location", page)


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
