from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from jobfinder.candidate_matching import MATCH_CONFIG_VERSION, MATCH_ENGINE_VERSION, MatchReport
from jobfinder.job_descriptions import DescriptionVersion, sha256_text
from jobfinder.job_requirements import RequirementAnalysis, canonical_json
from jobfinder.profile.models import ClaimDestination, EmploymentRecord, ExperienceRecord
from jobfinder.profile.store import ProfileStore

RESUME_SCHEMA_VERSION = "r4.resume.v1"
GENERATION_OPERATION = "resume.generate"
GENERATION_CONFIG_VERSION = "r4.mock-generation.v1"
INTEGRITY_VALIDATION_VERSION = "r4.integrity.v1"


class ResumeGenerationError(ValueError):
    """Raised when resume generation, validation, persistence, or approval fails."""


class MockResumeProviderFailure(RuntimeError):
    pass


class MockResumeProviderTimeout(TimeoutError):
    pass


@dataclass(frozen=True)
class ResumeGenerationRequest:
    request_id: str
    operation_type: str
    schema_version: str
    job_identity: str
    dependency_hashes: dict[str, object]
    payload: dict[str, object]
    generation_config: dict[str, object]
    timeout_seconds: float


@dataclass(frozen=True)
class ResumeGenerationResponse:
    request_id: str
    schema_version: str
    provider_id: str
    model_id: str | None
    resume: dict[str, object]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    duration_ms: int
    usage: dict[str, object]


@dataclass(frozen=True)
class IntegrityResult:
    errors: tuple[str, ...]
    warnings: tuple[str, ...]
    readiness_blockers: tuple[str, ...]
    info: tuple[str, ...]


@dataclass(frozen=True)
class ResumeVersion:
    id: int
    job_identity: str
    version: int
    parent_version_id: int | None
    description_version_id: int
    description_content_sha256: str
    requirements_analysis_id: int
    requirements_analysis_content_sha256: str
    match_report_id: int
    match_report_content_sha256: str
    evidence_fingerprint: str
    generation_schema_version: str
    generation_config_version: str
    integrity_validation_version: str
    provider_id: str
    model_id: str | None
    resume_json: dict[str, object]
    content_sha256: str
    validation: IntegrityResult
    generation_warnings: tuple[str, ...]
    created_at: str
    review_status: str
    approval_status: str
    approved_at: str | None
    approved_content_sha256: str | None
    application_readiness_status: str


@dataclass(frozen=True)
class SaveResumeResult:
    version: ResumeVersion
    created_new_version: bool


class DeterministicMockResumeProvider:
    provider_id = "deterministic_mock_resume"
    model_id = "fixture-r4-v1"

    def __init__(self, fixture: str = "valid") -> None:
        self.fixture = fixture

    def generate(self, request: ResumeGenerationRequest) -> ResumeGenerationResponse:
        validate_generation_request(request)
        started = time.monotonic()
        if self.fixture == "failure":
            raise MockResumeProviderFailure("Mock resume provider failure fixture requested.")
        if self.fixture == "timeout":
            raise MockResumeProviderTimeout("Mock resume provider timeout fixture requested.")
        resume = _mock_resume_from_payload(request.payload)
        if self.fixture == "unsupported_technology":
            resume["skills"] = [{"group": "Unsupported", "items": [{"name": "Rust", "evidence_ids": []}]}]
        elif self.fixture == "unsupported_metric":
            resume["summary"] = [{"text": "Improved performance by 500%.", "evidence_ids": []}]
        elif self.fixture == "invalid_evidence":
            resume["summary"] = [{"text": "Invalid evidence claim.", "evidence_ids": ["missing-evidence"]}]
        elif self.fixture == "employer_violation":
            employment = resume.get("employment", [])
            evidence = request.payload.get("eligible_evidence", [])
            if isinstance(employment, list) and len(employment) > 1 and isinstance(evidence, list) and evidence:
                employment[1]["bullets"] = [{"text": "Misattributed claim.", "evidence_ids": [evidence[0]["id"]]}]
        elif self.fixture == "altered_dates":
            employment = resume.get("employment", [])
            if isinstance(employment, list) and employment:
                employment[0]["start_date"] = "1900-01"
        elif self.fixture == "invalid_schema":
            resume.pop("candidate", None)
        duration_ms = int((time.monotonic() - started) * 1000)
        return ResumeGenerationResponse(
            request_id=request.request_id,
            schema_version=RESUME_SCHEMA_VERSION,
            provider_id=self.provider_id,
            model_id=self.model_id,
            resume=resume,
            warnings=("Deterministic mock resume; not production AI output.",),
            errors=(),
            duration_ms=duration_ms,
            usage={"input_units": len(canonical_json(request.payload)), "output_units": len(canonical_json(resume))},
        )


class ResumeVersionStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tailored_resume_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tailored_resume_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_identity TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    parent_version_id INTEGER,
                    description_version_id INTEGER NOT NULL,
                    description_content_sha256 TEXT NOT NULL,
                    requirements_analysis_id INTEGER NOT NULL,
                    requirements_analysis_content_sha256 TEXT NOT NULL,
                    match_report_id INTEGER NOT NULL,
                    match_report_content_sha256 TEXT NOT NULL,
                    evidence_fingerprint TEXT NOT NULL,
                    generation_schema_version TEXT NOT NULL,
                    generation_config_version TEXT NOT NULL,
                    integrity_validation_version TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT,
                    resume_json TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    validation_json TEXT NOT NULL,
                    generation_warnings_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    review_status TEXT NOT NULL,
                    approval_status TEXT NOT NULL,
                    approved_at TEXT,
                    approved_content_sha256 TEXT,
                    application_readiness_status TEXT NOT NULL,
                    UNIQUE(job_identity, content_sha256),
                    UNIQUE(job_identity, version)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO tailored_resume_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (RESUME_SCHEMA_VERSION,),
            )

    def save_generated(
        self,
        *,
        request: ResumeGenerationRequest,
        response: ResumeGenerationResponse,
        validation: IntegrityResult,
        parent_version_id: int | None = None,
    ) -> SaveResumeResult:
        validate_generation_response(response)
        return self._save(
            job_identity=request.job_identity,
            dependencies=request.dependency_hashes,
            parent_version_id=parent_version_id,
            provider_id=response.provider_id,
            model_id=response.model_id,
            resume=response.resume,
            validation=validation,
            warnings=response.warnings,
            review_status="ready_for_review" if not validation.errors else "validation_failed",
            approval_status="unapproved",
            approved_at=None,
            approved_content_sha256=None,
        )

    def save_human_edit(
        self,
        *,
        base: ResumeVersion,
        resume: dict[str, object],
        validation: IntegrityResult,
    ) -> SaveResumeResult:
        return self._save(
            job_identity=base.job_identity,
            dependencies=_dependencies_from_version(base),
            parent_version_id=base.id,
            provider_id="human_edit",
            model_id=None,
            resume=resume,
            validation=validation,
            warnings=base.generation_warnings,
            review_status="ready_for_review" if not validation.errors else "validation_failed",
            approval_status="unapproved",
            approved_at=None,
            approved_content_sha256=None,
        )

    def approve(self, version_id: int, *, current_dependencies: dict[str, object]) -> ResumeVersion:
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            version = self._get(connection, version_id)
            if version is None:
                raise ResumeGenerationError("Resume version was not found.")
            if _dependencies_from_version(version) != current_dependencies:
                raise ResumeGenerationError("Cannot approve an outdated resume version.")
            if version.validation.errors:
                raise ResumeGenerationError("Cannot approve a resume with blocking integrity errors.")
            timestamp = _timestamp()
            connection.execute(
                """
                UPDATE tailored_resume_versions
                SET review_status = 'approved',
                    approval_status = 'approved',
                    approved_at = ?,
                    approved_content_sha256 = ?
                WHERE id = ?
                """,
                (timestamp, version.content_sha256, version_id),
            )
            approved = self._get(connection, version_id)
            if approved is None:
                raise ResumeGenerationError("Approved resume could not be reloaded.")
            return approved

    def latest_for_job(self, job_identity: str) -> ResumeVersion | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id FROM tailored_resume_versions WHERE job_identity = ? ORDER BY version DESC, id DESC LIMIT 1",
                (job_identity,),
            ).fetchone()
            return None if row is None else self._get(connection, int(row["id"]))

    def list_for_job(self, job_identity: str) -> tuple[ResumeVersion, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id FROM tailored_resume_versions WHERE job_identity = ? ORDER BY version DESC, id DESC",
                (job_identity,),
            ).fetchall()
            return tuple(version for row in rows if (version := self._get(connection, int(row["id"]))) is not None)

    def status_for_job(self, job_identity: str, current_dependencies: dict[str, object] | None) -> str:
        if current_dependencies is None:
            return "unavailable"
        latest = self.latest_for_job(job_identity)
        if latest is None:
            return "generate"
        if _dependencies_from_version(latest) != current_dependencies:
            return "outdated"
        if latest.validation.errors:
            return "validation_failed"
        if latest.approval_status == "approved":
            return "approved"
        return "review"

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            if connection.in_transaction:
                connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _save(
        self,
        *,
        job_identity: str,
        dependencies: dict[str, object],
        parent_version_id: int | None,
        provider_id: str,
        model_id: str | None,
        resume: dict[str, object],
        validation: IntegrityResult,
        warnings: tuple[str, ...],
        review_status: str,
        approval_status: str,
        approved_at: str | None,
        approved_content_sha256: str | None,
    ) -> SaveResumeResult:
        self.initialize()
        content_hash = sha256_text(canonical_json({"resume": resume, "dependencies": dependencies}))
        readiness = "blocked" if validation.readiness_blockers else ("mock_only" if provider_id.startswith("deterministic_mock") else "ready")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            duplicate = self._get_by_hash(connection, job_identity, content_hash)
            if duplicate is not None:
                return SaveResumeResult(duplicate, False)
            version = self._next_version(connection, job_identity)
            cursor = connection.execute(
                """
                INSERT INTO tailored_resume_versions (
                    job_identity, version, parent_version_id,
                    description_version_id, description_content_sha256,
                    requirements_analysis_id, requirements_analysis_content_sha256,
                    match_report_id, match_report_content_sha256, evidence_fingerprint,
                    generation_schema_version, generation_config_version, integrity_validation_version,
                    provider_id, model_id, resume_json, content_sha256, validation_json,
                    generation_warnings_json, created_at, review_status, approval_status,
                    approved_at, approved_content_sha256, application_readiness_status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_identity,
                    version,
                    parent_version_id,
                    dependencies["description_version_id"],
                    dependencies["description_content_sha256"],
                    dependencies["requirements_analysis_id"],
                    dependencies["requirements_analysis_content_sha256"],
                    dependencies["match_report_id"],
                    dependencies["match_report_content_sha256"],
                    dependencies["evidence_fingerprint"],
                    RESUME_SCHEMA_VERSION,
                    GENERATION_CONFIG_VERSION,
                    INTEGRITY_VALIDATION_VERSION,
                    provider_id,
                    model_id,
                    canonical_json(resume),
                    content_hash,
                    _validation_json(validation),
                    canonical_json(warnings),
                    _timestamp(),
                    review_status,
                    approval_status,
                    approved_at,
                    approved_content_sha256,
                    readiness,
                ),
            )
            saved = self._get(connection, int(cursor.lastrowid))
            if saved is None:
                raise ResumeGenerationError("Saved resume could not be reloaded.")
            return SaveResumeResult(saved, True)

    def _get(self, connection: sqlite3.Connection, version_id: int) -> ResumeVersion | None:
        row = connection.execute("SELECT * FROM tailored_resume_versions WHERE id = ?", (version_id,)).fetchone()
        return None if row is None else _resume_version_from_row(row)

    def _get_by_hash(self, connection: sqlite3.Connection, job_identity: str, content_hash: str) -> ResumeVersion | None:
        row = connection.execute(
            "SELECT id FROM tailored_resume_versions WHERE job_identity = ? AND content_sha256 = ?",
            (job_identity, content_hash),
        ).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _next_version(self, connection: sqlite3.Connection, job_identity: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM tailored_resume_versions WHERE job_identity = ?",
            (job_identity,),
        ).fetchone()
        return int(row["next_version"])


def build_generation_payload(profile_store: ProfileStore, match_report: MatchReport) -> dict[str, object]:
    profile_store.initialize()
    identity = profile_store.get_identity()
    contacts = profile_store.list_contacts()
    links = profile_store.list_links()
    employment = tuple(profile_store.list_employment())
    evidence_ids = {
        str(item["id"])
        for evaluation in match_report.evaluations
        for item in evaluation.get("supporting_evidence", [])
        if isinstance(item, dict) and item.get("id")
    }
    evidence = []
    for record in profile_store.list_experience():
        if record.id not in evidence_ids:
            continue
        claims = record.claims()
        evidence.append(_evidence_payload(record, claims))
    return {
        "candidate": {
            "name": identity.person_name if identity else "",
            "headline": identity.headline if identity else "",
            "contacts": [
                {"kind": item.kind, "value": item.value, "id": item.id}
                for item in contacts
                if item.verification_status == "candidate_confirmed"
            ],
            "links": [
                {"label": item.label, "url": item.url, "id": item.id}
                for item in links
                if item.verification_status == "candidate_confirmed"
            ],
        },
        "employment_inventory": [_employment_payload(item) for item in employment],
        "eligible_evidence": evidence,
        "match_report": {
            "id": match_report.id,
            "coverage": match_report.coverage,
            "evaluations": match_report.evaluations,
            "confirmation_queue": match_report.confirmation_queue,
        },
        "policies": {
            "preserve_all_employers": True,
            "no_phone": True,
            "mock_output_not_application_ready": True,
        },
        "required_schema": RESUME_SCHEMA_VERSION,
    }


def build_generation_request(
    *,
    job_identity: str,
    description_version: DescriptionVersion,
    requirements_analysis: RequirementAnalysis,
    match_report: MatchReport,
    payload: dict[str, object],
    timeout_seconds: float = 10.0,
) -> ResumeGenerationRequest:
    if timeout_seconds <= 0:
        raise ResumeGenerationError("Generation timeout must be positive.")
    dependencies = {
        "description_version_id": description_version.id,
        "description_content_sha256": description_version.content_sha256,
        "requirements_analysis_id": requirements_analysis.id,
        "requirements_analysis_content_sha256": requirements_analysis.analysis_content_sha256,
        "match_report_id": match_report.id,
        "match_report_content_sha256": match_report.content_sha256,
        "evidence_fingerprint": match_report.evidence_fingerprint,
    }
    return ResumeGenerationRequest(
        request_id=str(uuid.uuid4()),
        operation_type=GENERATION_OPERATION,
        schema_version=RESUME_SCHEMA_VERSION,
        job_identity=job_identity,
        dependency_hashes=dependencies,
        payload=payload,
        generation_config={"version": GENERATION_CONFIG_VERSION, "provider": "deterministic_mock"},
        timeout_seconds=timeout_seconds,
    )


def validate_generation_request(request: ResumeGenerationRequest) -> None:
    if request.operation_type != GENERATION_OPERATION:
        raise ResumeGenerationError("Unsupported resume generation operation.")
    if request.schema_version != RESUME_SCHEMA_VERSION:
        raise ResumeGenerationError("Unsupported resume schema version.")
    if not request.job_identity or not request.payload:
        raise ResumeGenerationError("Generation request requires job identity and payload.")


def validate_generation_response(response: ResumeGenerationResponse) -> None:
    if response.schema_version != RESUME_SCHEMA_VERSION:
        raise ResumeGenerationError("Unsupported resume response schema version.")
    if not response.provider_id:
        raise ResumeGenerationError("Resume response requires a provider id.")


def validate_resume_integrity(resume: dict[str, object], payload: dict[str, object]) -> IntegrityResult:
    errors: list[str] = []
    warnings: list[str] = []
    blockers: list[str] = []
    info: list[str] = []
    candidate = resume.get("candidate")
    employment = resume.get("employment")
    if not isinstance(candidate, dict):
        errors.append("Resume must include candidate details.")
    if not isinstance(employment, list):
        errors.append("Resume must include employment history.")
        employment = []
    evidence = {str(item["id"]): item for item in payload.get("eligible_evidence", []) if isinstance(item, dict) and item.get("id")}
    employment_inventory = {str(item["id"]): item for item in payload.get("employment_inventory", []) if isinstance(item, dict)}
    _validate_contacts(candidate if isinstance(candidate, dict) else {}, payload, blockers, errors)
    _validate_employment_inventory(employment, employment_inventory, errors)
    _validate_claims(resume, evidence, errors, warnings)
    return IntegrityResult(tuple(errors), tuple(warnings), tuple(blockers), tuple(info))


def render_resume_markdown(resume: dict[str, object]) -> str:
    candidate = resume.get("candidate", {}) if isinstance(resume.get("candidate"), dict) else {}
    lines = [f"# {candidate.get('name', '')}", "", str(candidate.get("headline", "")), ""]
    summary = resume.get("summary", [])
    if isinstance(summary, list) and summary:
        lines.extend(["## Professional Summary", ""])
        for item in summary:
            if isinstance(item, dict):
                lines.append(f"- {item.get('text', '')}")
        lines.append("")
    skills = resume.get("skills", [])
    if isinstance(skills, list) and skills:
        lines.extend(["## Technical Skills", ""])
        for group in skills:
            if isinstance(group, dict):
                items = group.get("items", [])
                names = ", ".join(str(item.get("name", "")) for item in items if isinstance(item, dict))
                lines.append(f"- **{group.get('group', 'Skills')}**: {names}")
        lines.append("")
    employment = resume.get("employment", [])
    if isinstance(employment, list):
        lines.extend(["## Professional Experience", ""])
        for role in employment:
            if not isinstance(role, dict):
                continue
            lines.append(f"### {role.get('employer_name', '')}")
            lines.append(f"{role.get('job_title', '')} | {role.get('start_date') or ''} - {role.get('end_date') or 'Present'}")
            for bullet in role.get("bullets", []):
                if isinstance(bullet, dict):
                    lines.append(f"- {bullet.get('text', '')}")
            lines.append("")
    return "\n".join(lines).strip() + "\n"


def current_resume_dependencies(
    description_version: DescriptionVersion | None,
    requirements_analysis: RequirementAnalysis | None,
    match_report: MatchReport | None,
) -> dict[str, object] | None:
    if description_version is None or requirements_analysis is None or match_report is None:
        return None
    return {
        "description_version_id": description_version.id,
        "description_content_sha256": description_version.content_sha256,
        "requirements_analysis_id": requirements_analysis.id,
        "requirements_analysis_content_sha256": requirements_analysis.analysis_content_sha256,
        "match_report_id": match_report.id,
        "match_report_content_sha256": match_report.content_sha256,
        "evidence_fingerprint": match_report.evidence_fingerprint,
    }


def _mock_resume_from_payload(payload: dict[str, object]) -> dict[str, object]:
    candidate = payload.get("candidate", {}) if isinstance(payload.get("candidate"), dict) else {}
    evidence = payload.get("eligible_evidence", []) if isinstance(payload.get("eligible_evidence"), list) else []
    employment_inventory = payload.get("employment_inventory", []) if isinstance(payload.get("employment_inventory"), list) else []
    summary_claims = [
        {"text": str(item.get("description", "")), "evidence_ids": [item["id"]]}
        for item in evidence[:2]
        if isinstance(item, dict) and item.get("id")
    ]
    skills = [
        {"name": tech, "evidence_ids": [item["id"]]}
        for item in evidence
        if isinstance(item, dict)
        for tech in item.get("technologies", [])
    ]
    employment = []
    for role in employment_inventory:
        if not isinstance(role, dict):
            continue
        role_evidence = [
            item
            for item in evidence
            if isinstance(item, dict) and item.get("employment_id") == role.get("id") and item.get("eligible_employer")
        ]
        employment.append(
            {
                "employment_id": role.get("id"),
                "employer_name": role.get("employer_name"),
                "job_title": role.get("job_title"),
                "start_date": role.get("start_date"),
                "end_date": role.get("end_date"),
                "bullets": [
                    {"text": str(item.get("description", "")), "evidence_ids": [item["id"]]} for item in role_evidence[:3]
                ],
            }
        )
    return {
        "candidate": {
            "name": candidate.get("name", ""),
            "headline": candidate.get("headline", ""),
            "contacts": candidate.get("contacts", []),
            "links": candidate.get("links", []),
        },
        "summary": summary_claims,
        "skills": [{"group": "Matched Skills", "items": skills}],
        "employment": employment,
        "education": [],
        "certifications": [],
        "warnings": ["Mock resume output is not application-ready."],
        "unresolved": payload.get("match_report", {}).get("confirmation_queue", []) if isinstance(payload.get("match_report"), dict) else [],
    }


def _evidence_payload(record: ExperienceRecord, claims: dict[str, bool]) -> dict[str, object]:
    return {
        "id": record.id,
        "description": record.description,
        "employment_id": record.employment_id,
        "scope": record.scope,
        "category": record.category,
        "technologies": [technology.name for technology in record.technologies],
        "eligible_profile": claims[ClaimDestination.PROFESSIONAL_PROFILE.value],
        "eligible_technical": claims[ClaimDestination.TECHNICAL_EXPERTISE.value],
        "eligible_employer": claims[ClaimDestination.EMPLOYER_SPECIFIC.value],
    }


def _employment_payload(record: EmploymentRecord) -> dict[str, object]:
    return {
        "id": record.id,
        "employer_name": record.employer_name,
        "job_title": record.job_title,
        "start_date": record.start_date,
        "end_date": record.end_date,
        "date_text": record.date_text,
    }


def _validate_contacts(candidate: dict[str, object], payload: dict[str, object], blockers: list[str], errors: list[str]) -> None:
    contacts = candidate.get("contacts", [])
    links = candidate.get("links", [])
    if any(isinstance(item, dict) and item.get("kind") == "phone" for item in contacts if isinstance(contacts, list)):
        errors.append("Telephone numbers are not allowed by the current contact policy.")
    if not any(isinstance(item, dict) and item.get("kind") == "email" for item in contacts if isinstance(contacts, list)):
        blockers.append("Confirmed primary email is missing.")
    if not any(isinstance(item, dict) and str(item.get("label", "")).lower() == "linkedin" for item in links if isinstance(links, list)):
        blockers.append("Confirmed LinkedIn profile is missing.")
    if payload.get("policies", {}).get("mock_output_not_application_ready"):
        blockers.append("Mock-generated resumes are not eligible for actual application submission.")


def _validate_employment_inventory(employment: list[object], inventory: dict[str, dict[str, object]], errors: list[str]) -> None:
    seen = set()
    for role in employment:
        if not isinstance(role, dict):
            errors.append("Employment entries must be objects.")
            continue
        employment_id = str(role.get("employment_id", ""))
        seen.add(employment_id)
        source = inventory.get(employment_id)
        if source is None:
            errors.append(f"Unknown employment record: {employment_id}.")
            continue
        for field in ("employer_name", "job_title", "start_date", "end_date"):
            if role.get(field) != source.get(field):
                errors.append(f"Employment {field} changed for {source.get('employer_name')}.")
    missing = set(inventory) - seen
    for employment_id in sorted(missing):
        errors.append(f"Employment record missing from resume: {inventory[employment_id].get('employer_name')}.")


def _validate_claims(resume: dict[str, object], evidence: dict[str, dict[str, object]], errors: list[str], warnings: list[str]) -> None:
    for section, claim in _iter_claims(resume):
        ids = claim.get("evidence_ids")
        if not isinstance(ids, list) or not ids:
            errors.append(f"Claim in {section} lacks evidence references: {claim.get('text') or claim.get('name')}.")
            continue
        for evidence_id in ids:
            item = evidence.get(str(evidence_id))
            if item is None:
                errors.append(f"Unknown evidence id: {evidence_id}.")
                continue
            if section == "employment" and claim.get("employment_id") != item.get("employment_id"):
                errors.append("Employer-specific claim uses evidence from a different or unresolved employer.")
            if _has_unsupported_number(str(claim.get("text", "")), str(item.get("description", ""))):
                errors.append("Numeric claim is not supported by referenced evidence.")
    if not evidence:
        warnings.append("No eligible evidence was included in the generation payload.")


def _iter_claims(resume: dict[str, object]) -> Iterator[tuple[str, dict[str, object]]]:
    for item in resume.get("summary", []) if isinstance(resume.get("summary"), list) else []:
        if isinstance(item, dict):
            yield "summary", item
    for group in resume.get("skills", []) if isinstance(resume.get("skills"), list) else []:
        if isinstance(group, dict):
            for item in group.get("items", []):
                if isinstance(item, dict):
                    yield "skills", item
    for role in resume.get("employment", []) if isinstance(resume.get("employment"), list) else []:
        if isinstance(role, dict):
            for bullet in role.get("bullets", []):
                if isinstance(bullet, dict):
                    enriched = dict(bullet)
                    enriched["employment_id"] = role.get("employment_id")
                    yield "employment", enriched


def _has_unsupported_number(claim: str, evidence: str) -> bool:
    return bool(set(re.findall(r"\d+", claim)) - set(re.findall(r"\d+", evidence)))


def _dependencies_from_version(version: ResumeVersion) -> dict[str, object]:
    return {
        "description_version_id": version.description_version_id,
        "description_content_sha256": version.description_content_sha256,
        "requirements_analysis_id": version.requirements_analysis_id,
        "requirements_analysis_content_sha256": version.requirements_analysis_content_sha256,
        "match_report_id": version.match_report_id,
        "match_report_content_sha256": version.match_report_content_sha256,
        "evidence_fingerprint": version.evidence_fingerprint,
    }


def _resume_version_from_row(row: sqlite3.Row) -> ResumeVersion:
    validation = json.loads(row["validation_json"])
    return ResumeVersion(
        id=int(row["id"]),
        job_identity=row["job_identity"],
        version=int(row["version"]),
        parent_version_id=row["parent_version_id"],
        description_version_id=int(row["description_version_id"]),
        description_content_sha256=row["description_content_sha256"],
        requirements_analysis_id=int(row["requirements_analysis_id"]),
        requirements_analysis_content_sha256=row["requirements_analysis_content_sha256"],
        match_report_id=int(row["match_report_id"]),
        match_report_content_sha256=row["match_report_content_sha256"],
        evidence_fingerprint=row["evidence_fingerprint"],
        generation_schema_version=row["generation_schema_version"],
        generation_config_version=row["generation_config_version"],
        integrity_validation_version=row["integrity_validation_version"],
        provider_id=row["provider_id"],
        model_id=row["model_id"],
        resume_json=json.loads(row["resume_json"]),
        content_sha256=row["content_sha256"],
        validation=IntegrityResult(
            errors=tuple(validation["errors"]),
            warnings=tuple(validation["warnings"]),
            readiness_blockers=tuple(validation["readiness_blockers"]),
            info=tuple(validation["info"]),
        ),
        generation_warnings=tuple(json.loads(row["generation_warnings_json"])),
        created_at=row["created_at"],
        review_status=row["review_status"],
        approval_status=row["approval_status"],
        approved_at=row["approved_at"],
        approved_content_sha256=row["approved_content_sha256"],
        application_readiness_status=row["application_readiness_status"],
    )


def _validation_json(validation: IntegrityResult) -> str:
    return canonical_json(
        {
            "errors": validation.errors,
            "warnings": validation.warnings,
            "readiness_blockers": validation.readiness_blockers,
            "info": validation.info,
        }
    )


def _timestamp(value: datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
