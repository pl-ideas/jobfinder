from __future__ import annotations

import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.board_job_store import BoardJobStore
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.daily_storage import merge_and_save_daily_jobs


def _job(company: str, title: str, rank: int = 5) -> DailyJobRecord:
    return DailyJobRecord(
        companyName=company,
        jobTitle=title,
        jobUrl=f"https://example.com/{company}",
        applicationUrl=f"https://example.com/{company}/apply",
        source="Built In",
        location="Remote",
        salary="USD 100000 - 120000 YEAR",
        rank=rank,
    )


class BoardJobStoreTests(unittest.TestCase):
    def test_merge_keeps_saved_jobs_and_adds_new_ones(self) -> None:
        with TemporaryDirectory() as temporary:
            store = BoardJobStore(Path(temporary) / "job-board.sqlite3")
            store.merge([_job("Saved Co", "Saved Role")], generated_on=date(2026, 12, 11))
            store.merge([_job("New Co", "New Role", rank=9)], generated_on=date(2026, 12, 12))

            self.assertEqual(store.generated_date(), "2026-12-12")
            self.assertEqual(
                [(job.companyName, job.jobTitle) for job in store.list_jobs()],
                [("New Co", "New Role"), ("Saved Co", "Saved Role")],
            )

    def test_import_json_runs_once_when_the_database_is_empty(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            merge_and_save_daily_jobs(
                [_job("Acme", "Software Engineer", rank=8)],
                output_dir=root,
                generated_on=date(2026, 12, 11),
            )
            store = BoardJobStore(root / "job-board.sqlite3")
            json_path = root / "01-job-board-results" / "jobs.json"

            self.assertTrue(store.import_json_if_empty(json_path))
            self.assertFalse(store.import_json_if_empty(json_path))
            self.assertEqual(store.generated_date(), "2026-12-11")
            self.assertEqual(store.list_jobs()[0].jobTitle, "Software Engineer")
            self.assertEqual(store.list_jobs()[0].salary, "USD 100000 - 120000 YEAR")
