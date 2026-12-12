from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

from jobfinder.cli import main
from jobfinder.profile.dates import parse_date_line, ranges_overlap
from jobfinder.profile.importer import parse_master_resume
from jobfinder.profile.models import ClaimDestination, ExperienceScope, VerificationStatus, claim_eligibility
from jobfinder.profile.schema import SCHEMA_V1, SCHEMA_VERSION
from jobfinder.profile.store import ProfileError, ProfileStore, master_resume_path
from jobfinder.profile.supplements import (
    AI_AGENTS_DESCRIPTION,
    GITHUB_ACTIONS_DESCRIPTION,
    MCP_DESCRIPTION,
    TOOL_CALLING_DESCRIPTION,
    apply_candidate_supplements,
)
from jobfinder.profile.technologies import find_technologies
from jobfinder.profile.validate import error_findings, validate_profile
from jobfinder.profile.importer import import_master_resume


SYNTHETIC_RESUME = """# JANE EXAMPLE

Example Engineer — Systems

# Executive Summary

Builds systems.

# Core Competencies

## Languages

* Python
* Frontend Architecture

# Hobbies

Unparsed hobby text.

# Professional Experience

## ALPHA CO

Engineer  
Jan 2020 – Mar 2021

* Built Python services.
* Extra note that is not a bullet

## BETA CO

Engineer  
Feb 2021 – Present

* Migrated AngularJS applications to Angular 7.

## GAMMA CO

Jan 2020 – Feb 2020

* Missing a title above the dates.
"""


class DateAndTechnologyTests(unittest.TestCase):
    def test_month_precision_and_open_end(self) -> None:
        parsed = parse_date_line("Sept 2015 – June 2016")
        self.assertEqual((parsed.start_date, parsed.end_date), ("2015-09", "2016-06"))
        open_ended = parse_date_line("Feb 2021 – Present")
        self.assertTrue(open_ended.open_ended)
        self.assertIsNone(open_ended.end_date)

    def test_overlap_is_detected_and_reversed_range_is_separate(self) -> None:
        self.assertTrue(ranges_overlap("2021-02", "2021-03", "2020-01", "2021-02"))
        self.assertFalse(ranges_overlap("2021-04", "2021-05", "2020-01", "2021-02"))

    def test_angularjs_does_not_match_as_angular_and_git_does_not_match_github(self) -> None:
        self.assertEqual([item.name for item in find_technologies("AngularJS")], ["AngularJS"])
        both = [item.name for item in find_technologies("migrating AngularJS applications to Angular")]
        self.assertEqual(both, ["AngularJS", "Angular"])
        self.assertEqual([item.name for item in find_technologies("GitHub Actions")], ["GitHub Actions"])
        self.assertIn("Git", [item.name for item in find_technologies("day-to-day Git workflows")])


class ProfileStoreTests(unittest.TestCase):
    def test_initialize_is_repeatable_and_rejects_newer_schema(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            store.initialize()
            store.initialize()
            self.assertEqual(store.schema_version(), SCHEMA_VERSION)
            import sqlite3

            connection = sqlite3.connect(store.database_path)
            connection.execute("INSERT INTO schema_migrations (version, applied_at, description) VALUES (99, 'now', 'future')")
            connection.commit()
            connection.close()
            with self.assertRaises(ProfileError):
                store.initialize()

    def test_invalid_experience_status_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            parsed = parse_master_resume(SYNTHETIC_RESUME, "fixture.md")
            store.replace_import(
                source_path="fixture.md",
                source_sha256="abc",
                identity=parsed.identity,
                employment=parsed.employment,
                experience=[],
                warnings=parsed.warnings,
            )
            record = parsed.experience[0]
            broken = type(record)(**{**record.__dict__, "verification_status": "verified"})
            with self.assertRaises(ProfileError):
                store.add_experience(broken)


class ImportTests(unittest.TestCase):
    def test_synthetic_import_is_repeatable_and_keeps_unparsed_sections(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            parsed = parse_master_resume(SYNTHETIC_RESUME, "fixture.md")
            self.assertTrue(any(warning.code == "unparsed_section" for warning in parsed.warnings))
            self.assertTrue(any(warning.code == "missing_title" for warning in parsed.warnings))
            self.assertEqual(len(parsed.employment), 2)
            first = store.replace_import(
                source_path="fixture.md",
                source_sha256="abc",
                identity=parsed.identity,
                employment=parsed.employment,
                experience=parsed.experience,
                warnings=parsed.warnings,
            )
            second = store.replace_import(
                source_path="fixture.md",
                source_sha256="abc",
                identity=parsed.identity,
                employment=parsed.employment,
                experience=parsed.experience,
                warnings=parsed.warnings,
            )
            self.assertEqual(first["created"]["employment"], 2)
            self.assertEqual(second["created"]["employment"], 0)
            self.assertEqual(len(store.list_employment()), 2)
            self.assertEqual(len(store.list_experience()), len(parsed.experience))
            errors = error_findings(validate_profile(store))
            self.assertEqual(errors, [])
            self.assertTrue(any(item.code == "overlapping_employment" for item in validate_profile(store)))

    def test_confirmation_is_not_overwritten_by_a_second_import(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            parsed = parse_master_resume(SYNTHETIC_RESUME, "fixture.md")
            store.replace_import(
                source_path="fixture.md",
                source_sha256="abc",
                identity=parsed.identity,
                employment=parsed.employment,
                experience=parsed.experience,
                warnings=[],
            )
            bullet = next(record for record in store.list_experience() if record.description == "Built Python services.")
            confirmed = store.confirm_experience(bullet.id)
            self.assertEqual(confirmed.evidence_source, "master_resume")
            self.assertEqual(confirmed.verification_status, VerificationStatus.CANDIDATE_CONFIRMED.value)
            self.assertTrue(confirmed.employer_claim_allowed)
            store.replace_import(
                source_path="fixture.md",
                source_sha256="abc",
                identity=parsed.identity,
                employment=parsed.employment,
                experience=parsed.experience,
                warnings=[],
            )
            again = store.get_experience(bullet.id)
            self.assertIsNotNone(again)
            assert again is not None
            self.assertEqual(again.verification_status, VerificationStatus.CANDIDATE_CONFIRMED.value)
            self.assertEqual(again.description, "Built Python services.")

    def test_career_wide_skills_are_not_employer_claims_and_associate_refuses_them(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            import_resume(store, SYNTHETIC_RESUME)
            skills = store.list_skills()
            self.assertTrue(any(skill.description == "Python" for skill in skills))
            self.assertTrue(all(not skill.employer_claim_allowed for skill in skills))
            python_skill = next(skill for skill in skills if skill.description == "Python")
            employment = store.list_employment()[0]
            with self.assertRaises(ProfileError):
                store.associate_experience(python_skill.id, employment.id)
            alpha = next(record for record in store.list_employment() if record.employer_name == "ALPHA CO")
            technologies = [
                technology.name
                for record in store.list_experience()
                if record.employment_id == alpha.id
                for technology in record.technologies
            ]
            self.assertIn("Python", technologies)
            self.assertNotIn("Frontend Architecture", technologies)

    def test_supplements_follow_explicit_confirmation_rules(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            import_resume(store, SYNTHETIC_RESUME)
            first = apply_candidate_supplements(store)
            second = apply_candidate_supplements(store)
            self.assertGreater(first["created"], 0)
            self.assertEqual(second["created"], 0)
            experience = store.list_experience()
            self.assertFalse(any(record.scope == ExperienceScope.INDEPENDENT.value for record in experience))
            git_rows = [record for record in experience if record.import_key.startswith("supplement:git:")]
            self.assertEqual(len(git_rows), 2)
            self.assertTrue(all(record.employer_claim_allowed for record in git_rows))
            self.assertTrue(all("GitHub as its repository hosting provider" in record.description for record in git_rows))
            actions = next(record for record in experience if record.import_key == "supplement:github-actions")
            self.assertEqual(actions.scope, ExperienceScope.UNRESOLVED.value)
            self.assertEqual(actions.evidence_source, "candidate_confirmation")
            self.assertFalse(actions.employer_claim_allowed)
            self.assertFalse(actions.claims()["independent_project"])
            self.assertTrue(actions.claims()["professional_profile"])
            self.assertTrue(actions.claims()["technical_expertise"])
            self.assertIsNone(actions.employment_id)
            mcp = next(record for record in experience if record.import_key == "supplement:mcp")
            self.assertIn("does not state that the candidate designed", mcp.description)
            self.assertNotIn("GitHub", [technology.name for record in experience for technology in record.technologies if technology.name == "GitHub"])
            rejected = store.reject_experience(git_rows[0].id)
            apply_candidate_supplements(store)
            self.assertEqual(store.get_experience(rejected.id).verification_status, VerificationStatus.REJECTED.value)
            associated = store.associate_experience(actions.id, store.list_employment()[0].id)
            self.assertEqual(associated.scope, ExperienceScope.EMPLOYMENT.value)
            self.assertTrue(associated.employer_claim_allowed)


class MasterResumeTests(unittest.TestCase):
    def test_real_master_resume_import_preserves_facts_and_file_bytes(self) -> None:
        resume_path = master_resume_path()
        before = resume_path.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            import_master_resume(store, resume_path)
            after_import = resume_path.read_bytes()
            apply_candidate_supplements(store)
            after_supplements = resume_path.read_bytes()
            validate_profile(store)
            store.apply_approval(
                approval_scope="import",
                authorization="I approve the imported master resume records for this source hash",
            )
        self.assertEqual(before, after_import)
        self.assertEqual(before, after_supplements)
        self.assertEqual(before, resume_path.read_bytes())

    def test_real_master_resume_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            import_master_resume(store, master_resume_path())
            identity = store.get_identity()
            self.assertIsNotNone(identity)
            assert identity is not None
            self.assertEqual(identity.person_name, "PHILLIP LUNDQUIST")
            self.assertEqual(identity.verification_status, VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value)
            employment = {record.employer_name: record for record in store.list_employment()}
            self.assertEqual(
                set(employment),
                {
                    "ASEA",
                    "COLLETTE TRAVEL",
                    "DUKE ENERGY",
                    "WESTERN & SOUTHERN FINANCIAL GROUP",
                    "WAYPATH CONSULTING",
                    "EPISERVER",
                    "PHARMATECHLABS",
                    "IDENTIFIX",
                    "PROPAY",
                    "HAWAIIAN AIRLINES",
                },
            )
            self.assertEqual(employment["ASEA"].job_title, "Senior Software Engineer")
            self.assertEqual((employment["ASEA"].start_date, employment["ASEA"].end_date), ("2025-12", "2026-06"))
            self.assertEqual(employment["IDENTIFIX"].start_date, "2015-09")
            self.assertEqual(employment["HAWAIIAN AIRLINES"].end_date, "2014-02")
            asea_tech = _tech_names(store, employment["ASEA"].id)
            self.assertIn("Next.js", asea_tech)
            self.assertNotIn("PingOne", asea_tech)
            self.assertIn("PingOne", _tech_names(store, employment["WESTERN & SOUTHERN FINANCIAL GROUP"].id))
            duke_tech = _tech_names(store, employment["DUKE ENERGY"].id)
            self.assertIn("AngularJS", duke_tech)
            self.assertIn("Angular", duke_tech)
            self.assertEqual(error_findings(validate_profile(store)), [])
            self.assertTrue(any(item.code == "overlapping_employment" for item in validate_profile(store)))
            self.assertTrue(all(not any(record.claims().values()) for record in store.list_experience()))
            self.assertGreaterEqual(len(store.list_skills()), 20)


class ProfileCliTests(unittest.TestCase):
    def test_cli_init_import_and_refuses_master_resume_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "profile.sqlite3"
            resume = Path(directory) / "resume.md"
            resume.write_text(SYNTHETIC_RESUME, encoding="utf-8")
            before = master_resume_path().read_bytes()
            main(["profile", "init", "--db", str(database)])
            main(["profile", "import-resume", "--db", str(database), "--resume", str(resume)])
            self.assertEqual(resume.read_text(encoding="utf-8"), SYNTHETIC_RESUME)
            with self.assertRaises(SystemExit):
                main(["profile", "export", "--db", str(database), "--output", str(master_resume_path())])
            self.assertEqual(master_resume_path().read_bytes(), before)
            main(["profile", "approve-import", "--db", str(database), "--preview"])
            store = ProfileStore(database)
            self.assertTrue(
                all(
                    record.verification_status == VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value
                    for record in store.list_experience()
                    if record.evidence_source == "master_resume"
                )
            )
            with self.assertRaises(SystemExit):
                main(["profile", "approve-import", "--db", str(database)])
            self.assertEqual(master_resume_path().read_bytes(), before)


class ClaimEligibilityTests(unittest.TestCase):
    def test_context_specific_destinations(self) -> None:
        career_wide = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="career_wide",
            description="Python",
        )
        self.assertTrue(career_wide[ClaimDestination.PROFESSIONAL_PROFILE.value])
        self.assertTrue(career_wide[ClaimDestination.TECHNICAL_EXPERTISE.value])
        self.assertFalse(career_wide[ClaimDestination.EMPLOYER_SPECIFIC.value])
        self.assertFalse(career_wide[ClaimDestination.INDEPENDENT_PROJECT.value])

        unresolved = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="unresolved",
            description=GITHUB_ACTIONS_DESCRIPTION,
        )
        self.assertTrue(unresolved[ClaimDestination.PROFESSIONAL_PROFILE.value])
        self.assertTrue(unresolved[ClaimDestination.TECHNICAL_EXPERTISE.value])
        self.assertFalse(unresolved[ClaimDestination.EMPLOYER_SPECIFIC.value])
        self.assertFalse(unresolved[ClaimDestination.INDEPENDENT_PROJECT.value])

        implied_employer = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="unresolved",
            description="Led the migration at this employer.",
        )
        self.assertFalse(any(implied_employer.values()))

        implied_independent = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="unresolved",
            description="Built an independent project.",
        )
        self.assertFalse(any(implied_independent.values()))

        employment = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="employment",
            description="Built Python services.",
        )
        self.assertTrue(employment[ClaimDestination.EMPLOYER_SPECIFIC.value])
        self.assertFalse(employment[ClaimDestination.INDEPENDENT_PROJECT.value])

        independent = claim_eligibility(
            verification_status="candidate_confirmed",
            scope="independent",
            description="Built an independent project.",
        )
        self.assertTrue(independent[ClaimDestination.TECHNICAL_EXPERTISE.value])
        self.assertTrue(independent[ClaimDestination.INDEPENDENT_PROJECT.value])
        self.assertFalse(independent[ClaimDestination.EMPLOYER_SPECIFIC.value])

        for status in ("supported_by_master_resume", "pending_verification", "rejected"):
            blocked = claim_eligibility(verification_status=status, scope="career_wide", description="Python")
            self.assertFalse(any(blocked.values()))


class BulkApprovalTests(unittest.TestCase):
    def test_preview_approval_rejection_and_changed_source(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            store = ProfileStore(root / "profile.sqlite3")
            first = root / "resume-a.md"
            second = root / "resume-b.md"
            first.write_text(SYNTHETIC_RESUME, encoding="utf-8")
            second.write_text(
                SYNTHETIC_RESUME.replace(
                    "Built Python services.",
                    "Built Python services and added a queue.",
                ).replace(
                    "Migrated AngularJS applications to Angular 7.",
                    "Migrated AngularJS applications to Angular 7 and documented the cutover.",
                ),
                encoding="utf-8",
            )
            before = master_resume_path().read_bytes()
            import_master_resume(store, first)
            digest_a = store.latest_import()[1]
            preview = store.preview_approval(approval_scope="import", source_sha256=digest_a)
            self.assertGreater(len(preview.items), 0)
            self.assertTrue(all(item.evidence_source == "master_resume" for item in preview.items))
            self.assertTrue(
                all(
                    record.verification_status == VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value
                    for record in store.list_experience()
                )
            )
            with self.assertRaises(ProfileError):
                store.apply_approval(approval_scope="import", authorization="  ", source_sha256=digest_a)
            alpha = next(record for record in store.list_employment() if record.employer_name == "ALPHA CO")
            beta = next(record for record in store.list_employment() if record.employer_name == "BETA CO")
            rejected_bullet = next(
                record
                for record in store.list_experience()
                if record.employment_id == alpha.id and record.description == "Built Python services."
            )
            rejected = store.reject_experience(rejected_bullet.id)
            self.assertEqual(rejected.evidence_source, "master_resume")
            self.assertEqual(rejected.source_ref, rejected_bullet.source_ref)
            self.assertIsNotNone(rejected.verified_at)
            self.assertEqual(rejected.approval_scope, "individual")
            employer_preview = store.preview_approval(
                approval_scope="employer",
                source_sha256=digest_a,
                employment_id=beta.id,
            )
            self.assertTrue(all(item.record_id != rejected.id for item in employer_preview.items))
            self.assertTrue(all(item.kind != "identity" or False for item in employer_preview.items))
            self.assertNotIn(alpha.id, [item.record_id for item in employer_preview.items])
            approved = store.apply_approval(
                approval_scope="employer",
                authorization="I approve the imported records for this employer and source hash",
                source_sha256=digest_a,
                employment_id=beta.id,
            )
            self.assertEqual(approved.preview.source_sha256, digest_a)
            self.assertTrue(approved.approved_at)
            beta_bullet = store.get_experience(
                next(item.record_id for item in approved.preview.items if item.kind == "experience")
            )
            assert beta_bullet is not None
            self.assertEqual(beta_bullet.verification_status, VerificationStatus.CANDIDATE_CONFIRMED.value)
            self.assertEqual(beta_bullet.evidence_source, "master_resume")
            self.assertEqual(beta_bullet.approval_scope, "employer")
            self.assertEqual(beta_bullet.approved_source_sha256, digest_a)
            self.assertEqual(beta_bullet.verified_at, approved.approved_at)
            self.assertEqual(store.get_experience(rejected.id).verification_status, VerificationStatus.REJECTED.value)
            self.assertEqual(
                store.get_experience(rejected.id).verified_at,
                rejected.verified_at,
            )
            skill = next(record for record in store.list_skills() if record.description == "Python")
            self.assertEqual(skill.verification_status, VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value)
            import_master_resume(store, second)
            digest_b = store.latest_import()[1]
            self.assertNotEqual(digest_a, digest_b)
            changed = next(record for record in store.list_experience() if "added a queue" in record.description)
            self.assertEqual(changed.verification_status, VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value)
            self.assertEqual(changed.source_sha256, digest_b)
            stale = store.apply_approval(
                approval_scope="import",
                authorization="I approve the imported master resume records for this source hash",
                source_sha256=digest_a,
            )
            self.assertNotIn(changed.id, [item.record_id for item in stale.preview.items])
            self.assertEqual(
                store.get_experience(changed.id).verification_status,
                VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
            )
            self.assertTrue(any(warning.code == "protected_source_changed" for warning in store.latest_warnings()))
            self.assertEqual(master_resume_path().read_bytes(), before)

    def test_schema_v1_migrates_without_confirming_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "profile.sqlite3"
            connection = __import__("sqlite3").connect(database)
            connection.executescript(SCHEMA_V1)
            connection.execute(
                "INSERT INTO schema_migrations (version, applied_at, description) VALUES (1, 'then', 'v1')"
            )
            connection.commit()
            connection.close()
            store = ProfileStore(database)
            store.initialize()
            self.assertEqual(store.schema_version(), 2)
            import_resume(store, SYNTHETIC_RESUME)
            self.assertTrue(
                all(
                    record.verification_status == VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value
                    for record in store.list_experience()
                )
            )

    def test_unresolved_supplements_are_profile_and_expertise_claims_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProfileStore(Path(directory) / "profile.sqlite3")
            import_resume(store, SYNTHETIC_RESUME)
            apply_candidate_supplements(store)
            expected = {
                "supplement:github-actions": GITHUB_ACTIONS_DESCRIPTION,
                "supplement:mcp": MCP_DESCRIPTION,
                "supplement:ai-agents": AI_AGENTS_DESCRIPTION,
                "supplement:tool-calling": TOOL_CALLING_DESCRIPTION,
            }
            for import_key, description in expected.items():
                record = next(item for item in store.list_experience() if item.import_key == import_key)
                self.assertEqual(record.description, description)
                self.assertEqual(record.verification_status, VerificationStatus.CANDIDATE_CONFIRMED.value)
                self.assertEqual(record.scope, ExperienceScope.UNRESOLVED.value)
                self.assertIsNone(record.employment_id)
                self.assertTrue(record.claims()["professional_profile"])
                self.assertTrue(record.claims()["technical_expertise"])
                self.assertFalse(record.claims()["employer_specific"])
                self.assertFalse(record.claims()["independent_project"])
            mcp = next(item for item in store.list_experience() if item.import_key == "supplement:mcp")
            names = {technology.name for technology in mcp.technologies}
            self.assertEqual(names, {"MCP", "Claude", "Cursor Desktop", "Visual Studio Code"})
            self.assertIn("does not state that the candidate designed", mcp.description)
            self.assertNotIn("ASEA", mcp.description)

    def test_resume_inventory_lists_only_document_resumes(self) -> None:
        from jobfinder.profile.resume_inventory import inventory_resumes

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            documentation = root / "Documentation"
            documentation.mkdir()
            (documentation / "current-resume.md").write_text(SYNTHETIC_RESUME, encoding="utf-8")
            (documentation / "resume-notes.md").write_text("Additional resume notes.", encoding="utf-8")
            application_dir = root / "Jobs Applied" / "software-engineer"
            application_dir.mkdir(parents=True)
            (application_dir / "resume.md").write_text("Generated application resume.", encoding="utf-8")
            (application_dir / "resume-review.md").write_text("Generated application review.", encoding="utf-8")

            paths = [item.path for item in inventory_resumes(root)]

        self.assertEqual(paths, ["Documentation/current-resume.md", "Documentation/resume-notes.md"])
        self.assertNotIn("Jobs Applied/software-engineer/resume.md", paths)
        self.assertNotIn("Jobs Applied/software-engineer/resume-review.md", paths)


def import_resume(store: ProfileStore, text: str) -> None:
    parsed = parse_master_resume(text, "fixture.md")
    store.replace_import(
        source_path="fixture.md",
        source_sha256="abc",
        identity=parsed.identity,
        employment=parsed.employment,
        experience=parsed.experience,
        warnings=parsed.warnings,
    )


def _tech_names(store: ProfileStore, employment_id: str) -> set[str]:
    return {
        technology.name
        for record in store.list_experience()
        if record.employment_id == employment_id
        for technology in record.technologies
    }


if __name__ == "__main__":
    unittest.main()
