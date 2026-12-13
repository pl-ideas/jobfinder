from __future__ import annotations

import unittest
import uuid
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.board_job_store import BoardJobStore
from jobfinder.candidate_matching import CandidateMatchReportStore, generate_match_report
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_descriptions import JobDescriptionStore, identity_for_application_url
from jobfinder.job_requirements import DeterministicMockRequirementsProvider, RequirementAnalysisStore, build_extraction_request
from jobfinder.profile.models import EvidenceSource, ExperienceCategory, ExperienceRecord, ExperienceScope, TechnologyLink, VerificationStatus
from jobfinder.profile.store import ProfileStore
from jobfinder.resume_versions import (
    DeterministicMockResumeProvider,
    ResumeGenerationError,
    ResumeVersionStore,
    build_generation_payload,
    build_generation_request,
    current_resume_dependencies,
    render_resume_markdown,
    validate_resume_integrity,
)


def _job() -> DailyJobRecord:
    return DailyJobRecord(
        companyName="Acme",
        jobTitle="Resume Engineer",
        jobUrl="https://jobs.example/posting",
        applicationUrl="https://jobs.example/apply?req=r4",
        source="Synthetic Board",
    )


def _experience(description: str, technologies: tuple[str, ...] = ("C#",)) -> ExperienceRecord:
    identifier = str(uuid.uuid4())
    return ExperienceRecord(
        id=identifier,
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


class ResumeVersionTests(unittest.TestCase):
    def _chain(self, temporary: str):
        root = Path(temporary)
        board_db = root / "job-board.sqlite3"
        profile_db = root / "profile.sqlite3"
        job = _job()
        BoardJobStore(board_db).merge([job], generated_on=date(2026, 12, 12))
        profile = ProfileStore(profile_db)
        profile.initialize()
        profile.add_experience(_experience("C# application development", ("C#",)))
        description = JobDescriptionStore(board_db).save_manual_description(job=job, description_text="Required: C#.").version
        identity = identity_for_application_url(job.applicationUrl).identity
        request = build_extraction_request(
            job_identity=identity,
            description_version=description,
            job_title=job.jobTitle,
            company_name=job.companyName,
        )
        requirements_store = RequirementAnalysisStore(board_db)
        analysis = requirements_store.save_response(
            request=request,
            response=DeterministicMockRequirementsProvider().extract(request),
        ).analysis
        approved = requirements_store.approve(analysis.id, current_description_version=description)
        report = CandidateMatchReportStore(board_db).save_report(
            generate_match_report(
                job_identity=identity,
                description_version=description,
                requirements_analysis=approved,
                profile_store=profile,
            )
        ).report
        payload = build_generation_payload(profile, report)
        generation_request = build_generation_request(
            job_identity=identity,
            description_version=description,
            requirements_analysis=approved,
            match_report=report,
            payload=payload,
        )
        return board_db, profile, identity, description, approved, report, payload, generation_request

    def test_mock_generation_schema_rendering_and_integrity(self) -> None:
        with TemporaryDirectory() as temporary:
            _board_db, _profile, _identity, _description, _analysis, _report, payload, request = self._chain(temporary)
            response = DeterministicMockResumeProvider().generate(request)
            validation = validate_resume_integrity(response.resume, payload)
            self.assertEqual(validation.errors, ())
            self.assertIn("Mock-generated resumes", " ".join(validation.readiness_blockers))
            markdown = render_resume_markdown(response.resume)
            self.assertIn("#", markdown)
            self.assertIn("Technical Skills", markdown)

    def test_integrity_rejects_invalid_claims_and_employment_changes(self) -> None:
        with TemporaryDirectory() as temporary:
            _board_db, _profile, _identity, _description, _analysis, _report, payload, request = self._chain(temporary)
            for fixture in ("unsupported_technology", "unsupported_metric", "invalid_evidence", "invalid_schema"):
                with self.subTest(fixture=fixture):
                    response = DeterministicMockResumeProvider(fixture).generate(request)
                    validation = validate_resume_integrity(response.resume, payload)
                    self.assertTrue(validation.errors)

    def test_resume_persistence_versioning_edit_approval_and_stale_status(self) -> None:
        with TemporaryDirectory() as temporary:
            board_db, _profile, identity, description, analysis, report, payload, request = self._chain(temporary)
            response = DeterministicMockResumeProvider().generate(request)
            validation = validate_resume_integrity(response.resume, payload)
            store = ResumeVersionStore(board_db)
            saved = store.save_generated(request=request, response=response, validation=validation)
            duplicate = store.save_generated(request=request, response=response, validation=validation)
            self.assertTrue(saved.created_new_version)
            self.assertFalse(duplicate.created_new_version)
            dependencies = current_resume_dependencies(description, analysis, report)
            approved = store.approve(saved.version.id, current_dependencies=dependencies)
            self.assertEqual(approved.approval_status, "approved")

            edited = dict(approved.resume_json)
            edited["summary"] = list(edited["summary"])
            edited["summary"][0] = dict(edited["summary"][0])
            edited["summary"][0]["text"] = "C# application development for tailored resume"
            edit_result = store.save_human_edit(
                base=approved,
                resume=edited,
                validation=validate_resume_integrity(edited, payload),
            )
            self.assertEqual(edit_result.version.version, 2)
            self.assertEqual(edit_result.version.approval_status, "unapproved")
            self.assertEqual(store.status_for_job(identity, dependencies), "review")
            stale_dependencies = dict(dependencies)
            stale_dependencies["match_report_id"] = 999
            self.assertEqual(store.status_for_job(identity, stale_dependencies), "outdated")

    def test_approval_rejects_blocking_errors(self) -> None:
        with TemporaryDirectory() as temporary:
            board_db, _profile, _identity, description, analysis, report, payload, request = self._chain(temporary)
            response = DeterministicMockResumeProvider("invalid_evidence").generate(request)
            validation = validate_resume_integrity(response.resume, payload)
            store = ResumeVersionStore(board_db)
            saved = store.save_generated(request=request, response=response, validation=validation)
            with self.assertRaises(ResumeGenerationError):
                store.approve(saved.version.id, current_dependencies=current_resume_dependencies(description, analysis, report))


if __name__ == "__main__":
    unittest.main()
