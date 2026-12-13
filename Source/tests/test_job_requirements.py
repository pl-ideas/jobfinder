from __future__ import annotations

import sqlite3
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.board_job_store import BoardJobStore
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_descriptions import JobDescriptionStore, identity_for_application_url
from jobfinder.job_requirements import (
    EXTRACTION_SCHEMA_VERSION,
    OPERATION_TYPE,
    DeterministicMockRequirementsProvider,
    MockProviderFailure,
    MockProviderTimeout,
    RequirementAnalysisStore,
    RequirementError,
    build_extraction_request,
    requirement_from_form,
    validate_extraction_response,
)


def _job() -> DailyJobRecord:
    return DailyJobRecord(
        companyName="Acme",
        jobTitle="Platform Engineer",
        jobUrl="https://jobs.example/posting",
        applicationUrl="https://jobs.example/apply?req=r2",
        source="Synthetic Board",
        location="Remote",
    )


def _description() -> str:
    return "\n".join(
        [
            "Required: 5 years of software development experience.",
            "Preferred: React or Angular.",
            "Required: 3 years of C# experience.",
            "Responsibilities: Build APIs and mentor developers.",
            "Remote in the United States only.",
        ]
    )


class RequirementContractTests(unittest.TestCase):
    def _saved_description(self, temporary: str):
        path = Path(temporary) / "job-board.sqlite3"
        BoardJobStore(path).merge([_job()], generated_on=datetime(2026, 12, 12, tzinfo=timezone.utc).date())
        result = JobDescriptionStore(path).save_manual_description(job=_job(), description_text=_description())
        identity = identity_for_application_url(_job().applicationUrl).identity
        return path, identity, result.version

    def test_provider_request_and_response_validation(self) -> None:
        with TemporaryDirectory() as temporary:
            _path, identity, version = self._saved_description(temporary)
            request = build_extraction_request(
                job_identity=identity,
                description_version=version,
                job_title="Platform Engineer",
                company_name="Acme",
                timeout_seconds=5,
                request_id="r2-test",
            )
            self.assertEqual(request.operation_type, OPERATION_TYPE)
            self.assertEqual(request.schema_version, EXTRACTION_SCHEMA_VERSION)

            response = DeterministicMockRequirementsProvider().extract(request)
            validate_extraction_response(response, version.description_text)
            self.assertEqual(response.request_id, "r2-test")
            self.assertEqual(response.provider_id, "deterministic_mock_requirements")

    def test_mock_provider_preserves_priority_alternatives_experience_and_constraints(self) -> None:
        with TemporaryDirectory() as temporary:
            _path, identity, version = self._saved_description(temporary)
            request = build_extraction_request(
                job_identity=identity,
                description_version=version,
                job_title="Platform Engineer",
                company_name="Acme",
            )
            response = DeterministicMockRequirementsProvider().extract(request)
            priorities = {requirement["name"]: requirement["priority"] for requirement in response.requirements}
            self.assertIn("5 years of software development experience.", priorities)
            self.assertIn("React or Angular.", priorities)
            self.assertIn("Build APIs and mentor developers.", priorities)
            self.assertEqual(priorities["React or Angular."], "preferred")
            react = next(requirement for requirement in response.requirements if requirement["name"] == "React or Angular.")
            self.assertEqual(react["alternatives"], [["React", "Angular"]])
            csharp = next(requirement for requirement in response.requirements if "C#" in requirement["name"])
            self.assertEqual(csharp["minimum_years"], 3)
            remote = next(requirement for requirement in response.requirements if "Remote" in requirement["name"])
            self.assertEqual(remote["category"], "employment_constraints")

    def test_provider_failure_timeout_invalid_schema_and_unsupported_evidence(self) -> None:
        provider = DeterministicMockRequirementsProvider()
        with TemporaryDirectory() as temporary:
            path, identity, version = self._saved_description(temporary)
            for marker, exception_type in (
                ("MOCK_PROVIDER_FAILURE", MockProviderFailure),
                ("MOCK_TIMEOUT", MockProviderTimeout),
            ):
                failed_version = JobDescriptionStore(path).save_manual_description(job=_job(), description_text=marker).version
                request = build_extraction_request(
                    job_identity=identity,
                    description_version=failed_version,
                    job_title="Platform Engineer",
                    company_name="Acme",
                )
                with self.subTest(marker=marker):
                    with self.assertRaises(exception_type):
                        provider.extract(request)

            invalid_version = JobDescriptionStore(path).save_manual_description(job=_job(), description_text="MOCK_INVALID_SCHEMA").version
            invalid_request = build_extraction_request(
                job_identity=identity,
                description_version=invalid_version,
                job_title="Platform Engineer",
                company_name="Acme",
            )
            with self.assertRaises(RequirementError):
                validate_extraction_response(provider.extract(invalid_request), invalid_version.description_text)

            unsupported_version = JobDescriptionStore(path).save_manual_description(job=_job(), description_text="MOCK_UNSUPPORTED_EVIDENCE").version
            unsupported_request = build_extraction_request(
                job_identity=identity,
                description_version=unsupported_version,
                job_title="Platform Engineer",
                company_name="Acme",
            )
            with self.assertRaises(RequirementError):
                validate_extraction_response(provider.extract(unsupported_request), unsupported_version.description_text)


class RequirementPersistenceTests(unittest.TestCase):
    def _store_with_analysis(self, temporary: str):
        path = Path(temporary) / "job-board.sqlite3"
        BoardJobStore(path).merge([_job()], generated_on=datetime(2026, 12, 12, tzinfo=timezone.utc).date())
        description_store = JobDescriptionStore(path)
        description = description_store.save_manual_description(job=_job(), description_text=_description()).version
        identity = identity_for_application_url(_job().applicationUrl).identity
        request = build_extraction_request(
            job_identity=identity,
            description_version=description,
            job_title="Platform Engineer",
            company_name="Acme",
        )
        response = DeterministicMockRequirementsProvider().extract(request)
        store = RequirementAnalysisStore(path)
        saved = store.save_response(request=request, response=response).analysis
        return path, identity, description, saved, store

    def test_initializes_schema_and_persists_analysis_version(self) -> None:
        with TemporaryDirectory() as temporary:
            path, identity, description, analysis, store = self._store_with_analysis(temporary)
            self.assertEqual(analysis.version, 1)
            self.assertEqual(analysis.description_version_id, description.id)
            self.assertEqual(store.status_for_job(identity, description), "review")
            with closing(sqlite3.connect(path)) as connection:
                tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertIn("job_requirement_analyses", tables)

    def test_duplicate_analysis_save_does_not_create_new_version(self) -> None:
        with TemporaryDirectory() as temporary:
            _path, identity, description, analysis, store = self._store_with_analysis(temporary)
            request = build_extraction_request(
                job_identity=identity,
                description_version=description,
                job_title="Platform Engineer",
                company_name="Acme",
            )
            response = DeterministicMockRequirementsProvider().extract(request)
            duplicate = store.save_response(request=request, response=response)
            self.assertFalse(duplicate.created_new_version)
            self.assertEqual(duplicate.analysis.id, analysis.id)
            self.assertEqual(len(store.list_for_job(identity)), 1)

    def test_human_revision_invalidates_approval_and_approval_is_exact_version(self) -> None:
        with TemporaryDirectory() as temporary:
            _path, identity, description, analysis, store = self._store_with_analysis(temporary)
            approved = store.approve(analysis.id, current_description_version=description)
            self.assertEqual(approved.approval_status, "approved")

            revised_requirement = dict(approved.requirements[0])
            revised_requirement["normalized"] = "software development experience"
            revised = store.save_human_revision(
                base=approved,
                description_text=description.description_text,
                requirements=(revised_requirement,) + approved.requirements[1:],
            ).analysis
            self.assertEqual(revised.version, 2)
            self.assertEqual(revised.approval_status, "unapproved")
            self.assertEqual(store.status_for_job(identity, description), "review")

    def test_outdated_detection_after_description_edit(self) -> None:
        with TemporaryDirectory() as temporary:
            path, identity, old_description, analysis, store = self._store_with_analysis(temporary)
            store.approve(analysis.id, current_description_version=old_description)
            new_description = JobDescriptionStore(path).save_manual_description(
                job=_job(),
                description_text=_description() + "\nRequired: SQL.",
            ).version
            self.assertEqual(store.status_for_job(identity, new_description), "outdated")
            with self.assertRaises(RequirementError):
                store.approve(analysis.id, current_description_version=new_description)

    def test_source_evidence_validation_and_transaction_rollback(self) -> None:
        with TemporaryDirectory() as temporary:
            _path, _identity, description, analysis, store = self._store_with_analysis(temporary)
            bad = dict(analysis.requirements[0])
            bad["source_excerpt"] = "missing source"
            with self.assertRaises(RequirementError):
                store.save_human_revision(base=analysis, description_text=description.description_text, requirements=(bad,))
            self.assertEqual(len(store.list_for_job(analysis.job_identity)), 1)

    def test_requirement_from_form_supports_manual_addition(self) -> None:
        requirement = requirement_from_form(
            requirement_id="",
            name="Security clearance",
            original_wording="Security clearance required.",
            normalized="security clearance",
            category="security",
            priority="required",
            source_excerpt="Security clearance required.",
            minimum_years="",
            constraints="US only",
            notes="candidate review needed",
            alternatives="",
        )
        self.assertTrue(str(requirement["id"]).startswith("req-"))
        self.assertEqual(requirement["constraints"], ["US only"])


if __name__ == "__main__":
    unittest.main()
