from __future__ import annotations

import sqlite3
import time
import unittest
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.ai.provider_execution import BackgroundProviderExecutor, ProviderExecutionStore


class ProviderExecutionStoreTests(unittest.TestCase):
    def test_enqueue_prevents_active_duplicates_and_persists_metadata(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            first = store.enqueue(
                request_id="request-1",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"description_version_id": 1},
                model_config={"model_id": "grok-4.7"},
            )
            duplicate = store.enqueue(
                request_id="request-2",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"description_version_id": 1},
                model_config={"model_id": "grok-4.7"},
            )

            self.assertTrue(first.created_new_job)
            self.assertFalse(duplicate.created_new_job)
            self.assertEqual(first.job.id, duplicate.job.id)
            self.assertEqual(first.job.status, "queued")

    def test_authorization_is_single_use_and_repeated_posts_return_same_job(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            dependencies = {"job_identity": "job-1", "description_version_id": 1, "description_content_sha256": "abc"}
            model_config = {"model_id": "grok-4.7"}
            authorization_id = store.issue_authorization(
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                job_identity="job-1",
                description_version_id=1,
                description_content_sha256="abc",
                dependencies=dependencies,
                model_config=model_config,
            )

            first = store.enqueue(
                request_id="request-1",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies=dependencies,
                model_config=model_config,
                authorization_id=authorization_id,
            )
            duplicate = store.enqueue(
                request_id="request-2",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies=dependencies,
                model_config=model_config,
                authorization_id=authorization_id,
            )

            self.assertTrue(first.created_new_job)
            self.assertFalse(duplicate.created_new_job)
            self.assertEqual(first.job.id, duplicate.job.id)
            self.assertEqual(len(store.list_jobs()), 1)

    def test_terminal_history_allows_equivalent_reanalysis_with_new_authorization(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            dependencies = {"job_identity": "job-1", "description_version_id": 1, "description_content_sha256": "abc"}
            model_config = {"model_id": "grok-4.7"}

            for request_id in ("request-1", "request-2"):
                authorization_id = store.issue_authorization(
                    operation_type="job_requirements.extract",
                    provider_id="xai_direct_responses",
                    model_id="grok-4.7",
                    job_identity="job-1",
                    description_version_id=1,
                    description_content_sha256="abc",
                    dependencies=dependencies,
                    model_config=model_config,
                )
                job = store.enqueue(
                    request_id=request_id,
                    operation_type="job_requirements.extract",
                    provider_id="xai_direct_responses",
                    model_id="grok-4.7",
                    dependencies=dependencies,
                    model_config=model_config,
                    authorization_id=authorization_id,
                ).job
                store.start_next()
                store.complete(job.id, result_kind="requirements_analysis", result_id=job.id)

            jobs = store.list_jobs()
            self.assertEqual([job.status for job in jobs], ["completed", "completed"])

    def test_concurrent_submissions_with_same_authorization_create_one_job(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            dependencies = {"job_identity": "job-1", "description_version_id": 1, "description_content_sha256": "abc"}
            model_config = {"model_id": "grok-4.7"}
            authorization_id = store.issue_authorization(
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                job_identity="job-1",
                description_version_id=1,
                description_content_sha256="abc",
                dependencies=dependencies,
                model_config=model_config,
            )
            results = []

            def enqueue(index: int) -> None:
                results.append(
                    store.enqueue(
                        request_id=f"request-{index}",
                        operation_type="job_requirements.extract",
                        provider_id="xai_direct_responses",
                        model_id="grok-4.7",
                        dependencies=dependencies,
                        model_config=model_config,
                        authorization_id=authorization_id,
                    )
                )

            threads = [threading.Thread(target=enqueue, args=(index,)) for index in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

            self.assertEqual(len(results), 4)
            self.assertEqual(len({result.job.id for result in results}), 1)
            self.assertEqual(sum(1 for result in results if result.created_new_job), 1)

    def test_migrates_old_status_unique_schema_without_losing_rows(self) -> None:
        with TemporaryDirectory() as temporary:
            path = Path(temporary) / "job-board.sqlite3"
            connection = sqlite3.connect(path)
            try:
                connection.execute(
                    """
                    CREATE TABLE provider_request_jobs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        request_id TEXT NOT NULL UNIQUE,
                        operation_type TEXT NOT NULL,
                        provider_id TEXT NOT NULL,
                        model_id TEXT,
                        idempotency_key TEXT NOT NULL,
                        dependencies_json TEXT NOT NULL,
                        model_config_json TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        started_at TEXT,
                        completed_at TEXT,
                        error_classification TEXT,
                        error_message TEXT,
                        usage_json TEXT NOT NULL,
                        estimated_cost_json TEXT NOT NULL,
                        result_kind TEXT,
                        result_id INTEGER,
                        UNIQUE(operation_type, provider_id, idempotency_key, status)
                    )
                    """
                )
                connection.execute(
                    """
                    INSERT INTO provider_request_jobs (
                        request_id, operation_type, provider_id, model_id, idempotency_key,
                        dependencies_json, model_config_json, status, created_at, usage_json, estimated_cost_json
                    )
                    VALUES
                    ('request-1', 'job_requirements.extract', 'xai_direct_responses', 'grok-4.7', 'same', '{}', '{}', 'completed', '2026-01-01T00:00:00+00:00', '{}', '{}'),
                    ('request-2', 'job_requirements.extract', 'xai_direct_responses', 'grok-4.7', 'same', '{}', '{}', 'running', '2026-01-01T00:01:00+00:00', '{}', '{}')
                    """
                )
                connection.commit()
            finally:
                connection.close()

            store = ProviderExecutionStore(path)
            store.initialize()
            running = store.latest_for_request("request-2")
            completed = store.latest_for_request("request-1")
            self.assertEqual(completed.status, "completed")
            self.assertEqual(running.status, "running")
            finished = store.complete(running.id, result_kind="requirements_analysis", result_id=2)
            self.assertEqual(finished.status, "completed")

    def test_one_active_operation_and_completion_accounting(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            first = store.enqueue(
                request_id="request-1",
                operation_type="resume.generate",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"resume": 1},
                model_config={"model_id": "grok-4.7"},
            ).job
            store.enqueue(
                request_id="request-2",
                operation_type="resume.generate",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"resume": 2},
                model_config={"model_id": "grok-4.7"},
            )

            running = store.start_next()
            blocked = store.start_next()
            completed = store.complete(
                running.id,
                usage={"input_tokens": 10},
                estimated_cost={"estimated_usd": 0.01},
                result_kind="resume_version",
                result_id=42,
            )
            second = store.start_next()

            self.assertEqual(running.id, first.id)
            self.assertIsNone(blocked)
            self.assertEqual(completed.status, "completed")
            self.assertEqual(completed.result_id, 42)
            self.assertEqual(completed.usage_json["input_tokens"], 10)
            self.assertEqual(second.request_id, "request-2")

    def test_restart_recovery_marks_running_jobs_interrupted(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            job = store.enqueue(
                request_id="request-1",
                operation_type="resume.generate",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"resume": 1},
                model_config={"model_id": "grok-4.7"},
            ).job
            self.assertEqual(store.start_next().id, job.id)

            changed = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3").mark_interrupted_running()
            reloaded = store.latest_for_request("request-1")

            self.assertEqual(changed, 1)
            self.assertEqual(reloaded.status, "interrupted")
            self.assertEqual(reloaded.error_classification, "interrupted")

    def test_background_executor_records_success_and_failure_without_blocking(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProviderExecutionStore(Path(temporary) / "job-board.sqlite3")
            store.enqueue(
                request_id="request-1",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"description": 1},
                model_config={"model_id": "grok-4.7"},
            )

            executor = BackgroundProviderExecutor(store, lambda _job: ({"input_tokens": 1}, {"estimated_usd": 0.0}, "requirements_analysis", 7))
            self.assertTrue(executor.start_once())
            self._wait_for(lambda: store.latest_for_request("request-1").status == "completed")
            completed = store.latest_for_request("request-1")
            self.assertEqual(completed.result_kind, "requirements_analysis")

            store.enqueue(
                request_id="request-2",
                operation_type="job_requirements.extract",
                provider_id="xai_direct_responses",
                model_id="grok-4.7",
                dependencies={"description": 2},
                model_config={"model_id": "grok-4.7"},
            )

            def fail(_job):
                raise RuntimeError("synthetic failure with secret-like details")

            failing = BackgroundProviderExecutor(store, fail)
            self.assertTrue(failing.start_once())
            self._wait_for(lambda: store.latest_for_request("request-2").status == "failed")
            failed = store.latest_for_request("request-2")
            self.assertEqual(failed.error_classification, "application_validation_failure")
            self.assertIn("synthetic failure", failed.error_message)

    def _wait_for(self, predicate) -> None:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail("Timed out waiting for background provider job.")


if __name__ == "__main__":
    unittest.main()
