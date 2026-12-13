from __future__ import annotations

import unittest
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from jobfinder.board_job_store import BoardJobStore
from jobfinder.candidate_matching import (
    CandidateMatchReportStore,
    MATCH_CONFIG_VERSION,
    CandidateMatchError,
    candidate_evidence_snapshot,
    evaluate_requirement,
    generate_match_report,
    normalize_technology,
)
from jobfinder.daily_jobs import DailyJobRecord
from jobfinder.job_descriptions import JobDescriptionStore, identity_for_application_url
from jobfinder.job_requirements import (
    DeterministicMockRequirementsProvider,
    RequirementAnalysisStore,
    build_extraction_request,
)
from jobfinder.profile.models import EvidenceSource, ExperienceCategory, ExperienceRecord, ExperienceScope, TechnologyLink, VerificationStatus
from jobfinder.profile.store import ProfileStore


def _job() -> DailyJobRecord:
    return DailyJobRecord(
        companyName="Acme",
        jobTitle="Platform Engineer",
        jobUrl="https://jobs.example/posting",
        applicationUrl="https://jobs.example/apply?req=r3",
        source="Synthetic Board",
    )


def _experience(
    description: str,
    *,
    status: str = VerificationStatus.CANDIDATE_CONFIRMED.value,
    scope: str = ExperienceScope.CAREER_WIDE.value,
    category: str = ExperienceCategory.SKILL.value,
    technologies: tuple[str, ...] = (),
    date_start: str | None = None,
    date_end: str | None = None,
) -> ExperienceRecord:
    identifier = str(uuid.uuid4())
    return ExperienceRecord(
        id=identifier,
        scope=scope,
        category=category,
        description=description,
        employment_id=None,
        verification_status=status,
        evidence_source=EvidenceSource.CANDIDATE_CONFIRMATION.value
        if status == VerificationStatus.CANDIDATE_CONFIRMED.value
        else EvidenceSource.MASTER_RESUME.value,
        source_ref="synthetic",
        source_text=description,
        date_start=date_start,
        date_end=date_end,
        date_text=None,
        notes=None,
        protected=status == VerificationStatus.CANDIDATE_CONFIRMED.value,
        import_key=f"synthetic:{identifier}",
        technologies=tuple(TechnologyLink(name, None, description) for name in technologies),
    )


class CandidateMatchingTests(unittest.TestCase):
    def test_normalization_keeps_equivalence_conservative(self) -> None:
        self.assertEqual(normalize_technology("C Sharp"), "c#")
        self.assertEqual(normalize_technology("Microsoft SQL Server"), "sql server")
        self.assertNotEqual(normalize_technology("Java"), normalize_technology("JavaScript"))
        self.assertNotEqual(normalize_technology("React"), normalize_technology("React Native"))
        self.assertEqual(MATCH_CONFIG_VERSION, "r3.technology-normalization.v1")

    def test_confirmed_unapproved_rejected_and_unresolved_evidence_are_distinct(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProfileStore(Path(temporary) / "profile.sqlite3")
            store.initialize()
            store.add_experience(_experience("C# application development", technologies=("C#",)))
            store.add_experience(
                _experience(
                    "React application development",
                    status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
                    technologies=("React",),
                )
            )
            store.add_experience(
                _experience(
                    "AWS platform work",
                    status=VerificationStatus.REJECTED.value,
                    technologies=("AWS",),
                )
            )
            store.add_experience(
                _experience(
                    "GitHub Actions CI/CD",
                    scope=ExperienceScope.UNRESOLVED.value,
                    technologies=("GitHub Actions",),
                )
            )
            evidence = candidate_evidence_snapshot(store).records

            csharp = evaluate_requirement(_requirement("C Sharp", "programming_languages", "required"), evidence)
            self.assertEqual(csharp["match_status"], "confirmed_match")
            react = evaluate_requirement(_requirement("React", "frameworks_libraries", "required"), evidence)
            self.assertEqual(react["match_status"], "confirmation_needed")
            aws = evaluate_requirement(_requirement("AWS", "cloud_platforms", "required"), evidence)
            self.assertEqual(aws["match_status"], "confirmed_gap")
            actions = evaluate_requirement(_requirement("GitHub Actions", "infrastructure_devops", "required"), evidence)
            self.assertEqual(actions["match_status"], "confirmation_needed")

    def test_alternatives_and_compound_requirements(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProfileStore(Path(temporary) / "profile.sqlite3")
            store.initialize()
            store.add_experience(_experience("Angular development", technologies=("Angular",)))
            evidence = candidate_evidence_snapshot(store).records

            alternative = _requirement("React or Angular", "frameworks_libraries", "required")
            alternative["alternatives"] = [["React", "Angular"]]
            self.assertEqual(evaluate_requirement(alternative, evidence)["match_status"], "confirmed_match")

            compound = _requirement("C# and Angular", "frameworks_libraries", "required")
            self.assertEqual(evaluate_requirement(compound, evidence)["match_status"], "partial_match")

    def test_duration_evaluation_reports_insufficient_duration(self) -> None:
        with TemporaryDirectory() as temporary:
            store = ProfileStore(Path(temporary) / "profile.sqlite3")
            store.initialize()
            store.add_experience(
                _experience(
                    "C# development",
                    technologies=("C#",),
                    date_start="2020-01",
                    date_end="2021-12",
                )
            )
            evidence = candidate_evidence_snapshot(store).records
            requirement = _requirement("3 years of C# experience", "programming_languages", "required")
            requirement["minimum_years"] = 3
            self.assertEqual(evaluate_requirement(requirement, evidence)["match_status"], "partial_match")

    def test_report_persistence_history_duplicate_and_stale_detection(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            board_db = root / "job-board.sqlite3"
            profile_db = root / "profile.sqlite3"
            job = _job()
            BoardJobStore(board_db).merge([job], generated_on=date(2026, 12, 12))
            profile = ProfileStore(profile_db)
            profile.initialize()
            profile.add_experience(_experience("C# application development", technologies=("C#",)))

            description = JobDescriptionStore(board_db).save_manual_description(
                job=job,
                description_text="Required: C#.",
            ).version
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
            report = generate_match_report(
                job_identity=identity,
                description_version=description,
                requirements_analysis=approved,
                profile_store=profile,
            )
            match_store = CandidateMatchReportStore(board_db)
            saved = match_store.save_report(report)
            duplicate = match_store.save_report(report)
            self.assertTrue(saved.created_new_version)
            self.assertFalse(duplicate.created_new_version)
            fingerprint = candidate_evidence_snapshot(profile).fingerprint
            self.assertEqual(
                match_store.status_for_job(
                    identity,
                    current_description=description,
                    approved_analysis=approved,
                    evidence_fingerprint=fingerprint,
                ),
                "view",
            )
            profile.add_experience(_experience("SQL Server", technologies=("SQL Server",)))
            self.assertEqual(
                match_store.status_for_job(
                    identity,
                    current_description=description,
                    approved_analysis=approved,
                    evidence_fingerprint=candidate_evidence_snapshot(profile).fingerprint,
                ),
                "outdated",
            )
            self.assertEqual(len(match_store.list_for_job(identity)), 1)

    def test_unapproved_requirements_cannot_be_matched(self) -> None:
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            board_db = root / "job-board.sqlite3"
            profile = ProfileStore(root / "profile.sqlite3")
            profile.initialize()
            job = _job()
            description = JobDescriptionStore(board_db).save_manual_description(job=job, description_text="Required: C#.").version
            identity = identity_for_application_url(job.applicationUrl).identity
            request = build_extraction_request(
                job_identity=identity,
                description_version=description,
                job_title=job.jobTitle,
                company_name=job.companyName,
            )
            analysis = RequirementAnalysisStore(board_db).save_response(
                request=request,
                response=DeterministicMockRequirementsProvider().extract(request),
            ).analysis
            with self.assertRaises(CandidateMatchError):
                generate_match_report(
                    job_identity=identity,
                    description_version=description,
                    requirements_analysis=analysis,
                    profile_store=profile,
                )


def _requirement(name: str, category: str, priority: str) -> dict[str, object]:
    return {
        "id": f"req-{name}",
        "name": name,
        "original_wording": name,
        "normalized": name,
        "category": category,
        "priority": priority,
        "source_excerpt": name,
        "minimum_years": None,
        "constraints": [],
        "alternatives": [],
        "notes": "",
        "review_status": "reviewed",
    }


if __name__ == "__main__":
    unittest.main()
