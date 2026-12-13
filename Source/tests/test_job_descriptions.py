from __future__ import annotations

import sqlite3
import threading
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.board_job_store import BoardJobStore
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_descriptions import (
    JobDescriptionError,
    JobDescriptionStore,
    identity_for_application_url,
    normalize_application_url,
    sha256_text,
)


def _job(url: str = "https://jobs.example/apply?req=abc") -> DailyJobRecord:
    return DailyJobRecord(
        companyName="Acme",
        jobTitle="Software Engineer",
        jobUrl="https://jobs.example/posting",
        applicationUrl=url,
        source="Synthetic Board",
        location="Remote",
    )


class JobDescriptionStoreTests(unittest.TestCase):
    def test_initializes_schema_without_damaging_board_jobs(self) -> None:
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "job-board.sqlite3"
            board = BoardJobStore(path)
            board.merge([_job()], generated_on=datetime(2026, 12, 11, tzinfo=timezone.utc).date())

            store = JobDescriptionStore(path)
            store.initialize()

            self.assertEqual(len(board.list_jobs()), 1)
            with closing(sqlite3.connect(path)) as connection:
                tables = {
                    row[0]
                    for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
                }
            self.assertIn("job_description_jobs", tables)
            self.assertIn("job_description_versions", tables)

    def test_normalizes_application_url_without_removing_requisition_parameters(self) -> None:
        self.assertEqual(
            normalize_application_url("HTTPS://Jobs.Example:443/path?req=ABC&source=dice#section"),
            "https://jobs.example/path?req=ABC&source=dice",
        )
        first = identity_for_application_url("https://jobs.example/path?req=1")
        second = identity_for_application_url("https://jobs.example/path?req=2")
        self.assertNotEqual(first.identity, second.identity)
        self.assertNotEqual(first.normalized_application_url, second.normalized_application_url)

    def test_invalid_application_urls_are_rejected(self) -> None:
        for url in ("", "not-a-url", "ftp://jobs.example/1", "https://user:secret@jobs.example/1"):
            with self.subTest(url=url):
                with self.assertRaises(JobDescriptionError):
                    identity_for_application_url(url)

    def test_create_retrieve_edit_and_deduplicate_versions(self) -> None:
        with TemporaryDirectory() as temporary:
            store = JobDescriptionStore(Path(temporary) / "jobs.sqlite3")
            job = _job()
            identity = identity_for_application_url(job.applicationUrl).identity

            first = store.save_manual_description(
                job=job,
                description_text="First description\nLine two",
                acquired_at=datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc),
            )
            self.assertTrue(first.created_new_version)
            self.assertEqual(first.version.version, 1)
            self.assertEqual(first.version.acquisition_method, "manual_paste")
            self.assertEqual(first.version.content_sha256, sha256_text("First description\nLine two"))
            self.assertEqual(first.record.normalized_application_url, "https://jobs.example/apply?req=abc")

            duplicate = store.save_manual_description(job=job, description_text="First description\nLine two")
            self.assertFalse(duplicate.created_new_version)
            self.assertEqual(duplicate.version.version, 1)
            self.assertEqual(len(store.list_versions(identity)), 1)

            second = store.save_manual_description(job=job, description_text="Second description")
            self.assertTrue(second.created_new_version)
            self.assertEqual(second.version.version, 2)
            self.assertEqual(store.get(identity).current_version.description_text, "Second description")  # type: ignore[union-attr]
            self.assertEqual([version.version for version in store.list_versions(identity)], [2, 1])

    def test_refresh_preserves_description_by_application_identity(self) -> None:
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "job-board.sqlite3"
            board = BoardJobStore(path)
            original = _job("https://jobs.example/apply?req=abc")
            board.merge([original], generated_on=datetime(2026, 12, 11, tzinfo=timezone.utc).date())
            store = JobDescriptionStore(path)
            saved = store.save_manual_description(job=original, description_text="Saved description")

            refreshed = DailyJobRecord(
                companyName="Acme Inc.",
                jobTitle="Software Engineer",
                jobUrl="https://jobs.example/posting-updated",
                applicationUrl="https://jobs.example/apply?req=abc",
                source="Dice",
            )
            board.merge([refreshed], generated_on=datetime(2026, 12, 12, tzinfo=timezone.utc).date())

            reloaded = store.get(saved.record.job_identity)
            self.assertIsNotNone(reloaded)
            self.assertEqual(reloaded.current_version.description_text, "Saved description")  # type: ignore[union-attr]

    def test_failed_write_rolls_back_without_partial_version(self) -> None:
        with TemporaryDirectory() as temporary:
            store = JobDescriptionStore(Path(temporary) / "jobs.sqlite3")
            job = _job()
            with self.assertRaises(JobDescriptionError):
                store.save_manual_description(job=job, description_text="")
            identity = identity_for_application_url(job.applicationUrl).identity
            self.assertIsNone(store.get(identity))
            self.assertEqual(store.list_versions(identity), ())

    def test_concurrent_saves_create_sequential_versions(self) -> None:
        with TemporaryDirectory() as temporary:
            store = JobDescriptionStore(Path(temporary) / "jobs.sqlite3")
            job = _job()
            errors: list[BaseException] = []

            def save(text: str) -> None:
                try:
                    store.save_manual_description(job=job, description_text=text)
                except BaseException as error:  # pragma: no cover - reported after threads join
                    errors.append(error)

            threads = [threading.Thread(target=save, args=(f"description {index}",)) for index in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

            self.assertEqual(errors, [])
            identity = identity_for_application_url(job.applicationUrl).identity
            versions = store.list_versions(identity)
            self.assertEqual(len(versions), 4)
            self.assertEqual(sorted(version.version for version in versions), [1, 2, 3, 4])

    def test_records_acquisition_attempts_without_saving_review_draft(self) -> None:
        with TemporaryDirectory() as temporary:
            store = JobDescriptionStore(Path(temporary) / "jobs.sqlite3")
            job = _job()
            identity = identity_for_application_url(job.applicationUrl).identity

            result = store.save_acquisition_attempt(
                job=job,
                status="partial",
                method="html_text",
                original_url=job.jobUrl,
                final_url=job.jobUrl,
                completeness="partial",
                source_label="jobs.example",
                description_text="Responsibilities include Python. Requirements include tests.",
                warnings=("Review generic HTML extraction before saving.",),
                diagnostics={"status_code": 200},
            )

            self.assertIsNone(result.version)
            self.assertFalse(store.has_current_description(identity))
            attempts = store.list_acquisition_attempts(identity)
            self.assertEqual(len(attempts), 1)
            self.assertEqual(attempts[0].method, "html_text")
            self.assertEqual(attempts[0].description_text, "Responsibilities include Python. Requirements include tests.")
            self.assertEqual(attempts[0].warnings, ("Review generic HTML extraction before saving.",))

    def test_saves_reviewed_acquired_description_with_provenance(self) -> None:
        with TemporaryDirectory() as temporary:
            store = JobDescriptionStore(Path(temporary) / "jobs.sqlite3")
            job = _job()

            saved = store.save_description(
                job=job,
                description_text="Responsibilities include backend systems. Requirements include Python.",
                acquisition_method="schema_org_jobposting",
                source_url=job.jobUrl,
                source_label="jobs.example",
            )

            self.assertTrue(saved.created_new_version)
            self.assertEqual(saved.version.acquisition_method, "schema_org_jobposting")
            self.assertEqual(saved.version.source_url, job.jobUrl)


if __name__ == "__main__":
    unittest.main()
