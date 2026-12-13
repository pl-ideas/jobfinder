from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from jobfinder.job_descriptions import DescriptionVersion, sha256_text

EXTRACTION_SCHEMA_VERSION = "r2.requirements.v1"
OPERATION_TYPE = "job_requirements.extract"
REQUIREMENT_CATEGORIES = {
    "programming_languages",
    "frameworks_libraries",
    "databases_data",
    "cloud_platforms",
    "infrastructure_devops",
    "architecture_design",
    "testing_quality",
    "security",
    "ai_ml",
    "development_tools",
    "professional_experience",
    "leadership_mentoring",
    "education",
    "certifications",
    "domain_knowledge",
    "responsibilities",
    "employment_constraints",
    "other",
}
PRIORITIES = {"required", "preferred", "responsibility", "informational", "unclear"}
REVIEW_STATUSES = {"pending", "reviewed", "removed"}
ANALYSIS_REVIEW_STATUSES = {"needs_review", "approved", "failed"}
APPROVAL_STATUSES = {"unapproved", "approved"}


class RequirementError(ValueError):
    """Raised when requirements extraction, validation, or persistence fails."""


class MockProviderFailure(RuntimeError):
    """Raised by the deterministic mock provider when a failure fixture is requested."""


class MockProviderTimeout(TimeoutError):
    """Raised by the deterministic mock provider when a timeout fixture is requested."""


@dataclass(frozen=True)
class ExtractionUsage:
    input_units: int = 0
    output_units: int = 0


@dataclass(frozen=True)
class RequirementExtractionRequest:
    request_id: str
    operation_type: str
    schema_version: str
    job_identity: str
    description_version_id: int
    description_content_sha256: str
    job_title: str
    company_name: str
    description_text: str
    timeout_seconds: float


@dataclass(frozen=True)
class RequirementExtractionResponse:
    request_id: str
    schema_version: str
    provider_id: str
    model_id: str | None
    requirements: tuple[dict[str, object], ...]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    duration_ms: int
    usage: ExtractionUsage
    diagnostics: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class RequirementAnalysis:
    id: int
    job_identity: str
    description_version_id: int
    description_content_sha256: str
    extraction_schema_version: str
    provider_id: str
    model_id: str | None
    version: int
    requirements: tuple[dict[str, object], ...]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]
    review_status: str
    approval_status: str
    approved_at: str | None
    analysis_content_sha256: str
    created_at: str


@dataclass(frozen=True)
class SaveAnalysisResult:
    analysis: RequirementAnalysis
    created_new_version: bool


def build_extraction_request(
    *,
    job_identity: str,
    description_version: DescriptionVersion,
    job_title: str,
    company_name: str,
    timeout_seconds: float = 10.0,
    request_id: str | None = None,
) -> RequirementExtractionRequest:
    if timeout_seconds <= 0:
        raise RequirementError("Extraction timeout must be positive.")
    return RequirementExtractionRequest(
        request_id=request_id or str(uuid.uuid4()),
        operation_type=OPERATION_TYPE,
        schema_version=EXTRACTION_SCHEMA_VERSION,
        job_identity=job_identity,
        description_version_id=description_version.id,
        description_content_sha256=description_version.content_sha256,
        job_title=job_title,
        company_name=company_name,
        description_text=description_version.description_text,
        timeout_seconds=timeout_seconds,
    )


class DeterministicMockRequirementsProvider:
    """Offline fixture provider for R2 development; not equivalent to production AI extraction."""

    provider_id = "deterministic_mock_requirements"
    model_id = "fixture-r2-v1"

    def extract(self, request: RequirementExtractionRequest) -> RequirementExtractionResponse:
        validate_extraction_request(request)
        started = time.monotonic()
        text = request.description_text
        if "MOCK_PROVIDER_FAILURE" in text:
            raise MockProviderFailure("Mock provider failure fixture requested.")
        if "MOCK_TIMEOUT" in text:
            raise MockProviderTimeout("Mock provider timeout fixture requested.")
        if "MOCK_INVALID_SCHEMA" in text:
            requirements: tuple[dict[str, object], ...] = ({"id": "bad", "category": "not-a-category"},)
        elif "MOCK_UNSUPPORTED_EVIDENCE" in text:
            requirements = (
                _requirement(
                    "unsupported",
                    "Unsupported evidence",
                    "Unsupported evidence",
                    "other",
                    "required",
                    "this excerpt is not in the source",
                ),
            )
        else:
            requirements = tuple(_mock_requirements_from_text(text))
        if "MOCK_AMBIGUOUS" in text:
            requirements = requirements + (
                _requirement(
                    "ambiguous",
                    "Ambiguous requirement",
                    "MOCK_AMBIGUOUS",
                    "other",
                    "unclear",
                    "MOCK_AMBIGUOUS",
                    notes="Mock ambiguity fixture for human review.",
                ),
            )
        duration_ms = int((time.monotonic() - started) * 1000)
        return RequirementExtractionResponse(
            request_id=request.request_id,
            schema_version=EXTRACTION_SCHEMA_VERSION,
            provider_id=self.provider_id,
            model_id=self.model_id,
            requirements=requirements,
            warnings=("Deterministic mock output; not production AI analysis.",),
            errors=(),
            duration_ms=duration_ms,
            usage=ExtractionUsage(input_units=len(text), output_units=len(canonical_json(requirements))),
        )


class RequirementAnalysisStore:
    """SQLite persistence for R2 requirement analyses tied to job description versions."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_requirement_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_requirement_analyses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_identity TEXT NOT NULL,
                    description_version_id INTEGER NOT NULL,
                    description_content_sha256 TEXT NOT NULL,
                    extraction_schema_version TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT,
                    version INTEGER NOT NULL,
                    requirements_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    errors_json TEXT NOT NULL,
                    review_status TEXT NOT NULL,
                    approval_status TEXT NOT NULL,
                    approved_at TEXT,
                    analysis_content_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(job_identity, description_version_id, version),
                    UNIQUE(job_identity, description_version_id, analysis_content_sha256)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO job_requirement_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (EXTRACTION_SCHEMA_VERSION,),
            )

    def save_response(
        self,
        *,
        request: RequirementExtractionRequest,
        response: RequirementExtractionResponse,
    ) -> SaveAnalysisResult:
        validate_extraction_request(request)
        validate_extraction_response(response, request.description_text)
        return self._save(
            job_identity=request.job_identity,
            description_version_id=request.description_version_id,
            description_content_sha256=request.description_content_sha256,
            provider_id=response.provider_id,
            model_id=response.model_id,
            requirements=response.requirements,
            warnings=response.warnings,
            errors=response.errors,
            review_status="needs_review",
            approval_status="unapproved",
            approved_at=None,
        )

    def save_failed_extraction(
        self,
        *,
        request: RequirementExtractionRequest,
        provider_id: str,
        error: str,
    ) -> SaveAnalysisResult:
        return self._save(
            job_identity=request.job_identity,
            description_version_id=request.description_version_id,
            description_content_sha256=request.description_content_sha256,
            provider_id=provider_id,
            model_id=None,
            requirements=(),
            warnings=(),
            errors=(error,),
            review_status="failed",
            approval_status="unapproved",
            approved_at=None,
        )

    def save_human_revision(
        self,
        *,
        base: RequirementAnalysis,
        description_text: str,
        requirements: tuple[dict[str, object], ...],
    ) -> SaveAnalysisResult:
        validate_requirements(requirements, description_text)
        return self._save(
            job_identity=base.job_identity,
            description_version_id=base.description_version_id,
            description_content_sha256=base.description_content_sha256,
            provider_id="human_review",
            model_id=None,
            requirements=requirements,
            warnings=base.warnings,
            errors=(),
            review_status="needs_review",
            approval_status="unapproved",
            approved_at=None,
        )

    def approve(self, analysis_id: int, *, current_description_version: DescriptionVersion) -> RequirementAnalysis:
        self.initialize()
        timestamp = _timestamp()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            analysis = self._get(connection, analysis_id)
            if analysis is None:
                raise RequirementError("Analysis was not found.")
            if analysis.description_version_id != current_description_version.id:
                raise RequirementError("Cannot approve an outdated analysis.")
            if analysis.description_content_sha256 != current_description_version.content_sha256:
                raise RequirementError("Cannot approve an analysis for different description content.")
            if analysis.review_status == "failed" or analysis.errors:
                raise RequirementError("Cannot approve an analysis with validation errors.")
            validate_requirements(analysis.requirements, current_description_version.description_text)
            connection.execute(
                """
                UPDATE job_requirement_analyses
                SET review_status = 'approved',
                    approval_status = 'approved',
                    approved_at = ?
                WHERE id = ?
                """,
                (timestamp, analysis_id),
            )
            approved = self._get(connection, analysis_id)
            if approved is None:
                raise RequirementError("Approved analysis could not be reloaded.")
            return approved

    def get(self, analysis_id: int) -> RequirementAnalysis | None:
        self.initialize()
        with self._connect() as connection:
            return self._get(connection, analysis_id)

    def latest_for_job(self, job_identity: str) -> RequirementAnalysis | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id
                FROM job_requirement_analyses
                WHERE job_identity = ?
                ORDER BY version DESC, id DESC
                LIMIT 1
                """,
                (job_identity,),
            ).fetchone()
            return None if row is None else self._get(connection, int(row["id"]))

    def list_for_job(self, job_identity: str) -> tuple[RequirementAnalysis, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id
                FROM job_requirement_analyses
                WHERE job_identity = ?
                ORDER BY version DESC, id DESC
                """,
                (job_identity,),
            ).fetchall()
            return tuple(analysis for row in rows if (analysis := self._get(connection, int(row["id"]))) is not None)

    def status_for_job(self, job_identity: str, current_description_version: DescriptionVersion | None) -> str:
        latest = self.latest_for_job(job_identity)
        if current_description_version is None:
            return "unavailable"
        if latest is None:
            return "analyze"
        if latest.description_version_id != current_description_version.id:
            return "outdated"
        if latest.review_status == "failed" or latest.errors:
            return "failed"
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
        description_version_id: int,
        description_content_sha256: str,
        provider_id: str,
        model_id: str | None,
        requirements: tuple[dict[str, object], ...],
        warnings: tuple[str, ...],
        errors: tuple[str, ...],
        review_status: str,
        approval_status: str,
        approved_at: str | None,
    ) -> SaveAnalysisResult:
        self.initialize()
        if review_status not in ANALYSIS_REVIEW_STATUSES:
            raise RequirementError("Invalid analysis review status.")
        if approval_status not in APPROVAL_STATUSES:
            raise RequirementError("Invalid approval status.")
        content_hash = analysis_hash(requirements, warnings, errors, review_status, approval_status)
        timestamp = _timestamp()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            duplicate = self._get_by_hash(connection, job_identity, description_version_id, content_hash)
            if duplicate is not None:
                return SaveAnalysisResult(duplicate, False)
            version = self._next_version(connection, job_identity)
            cursor = connection.execute(
                """
                INSERT INTO job_requirement_analyses (
                    job_identity, description_version_id, description_content_sha256,
                    extraction_schema_version, provider_id, model_id, version,
                    requirements_json, warnings_json, errors_json,
                    review_status, approval_status, approved_at,
                    analysis_content_sha256, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_identity,
                    description_version_id,
                    description_content_sha256,
                    EXTRACTION_SCHEMA_VERSION,
                    provider_id,
                    model_id,
                    version,
                    canonical_json(requirements),
                    canonical_json(warnings),
                    canonical_json(errors),
                    review_status,
                    approval_status,
                    approved_at,
                    content_hash,
                    timestamp,
                ),
            )
            saved = self._get(connection, int(cursor.lastrowid))
            if saved is None:
                raise RequirementError("Saved analysis could not be reloaded.")
            return SaveAnalysisResult(saved, True)

    def _get(self, connection: sqlite3.Connection, analysis_id: int) -> RequirementAnalysis | None:
        row = connection.execute(
            """
            SELECT id, job_identity, description_version_id, description_content_sha256,
                   extraction_schema_version, provider_id, model_id, version,
                   requirements_json, warnings_json, errors_json,
                   review_status, approval_status, approved_at,
                   analysis_content_sha256, created_at
            FROM job_requirement_analyses
            WHERE id = ?
            """,
            (analysis_id,),
        ).fetchone()
        return None if row is None else _analysis_from_row(row)

    def _get_by_hash(
        self,
        connection: sqlite3.Connection,
        job_identity: str,
        description_version_id: int,
        content_hash: str,
    ) -> RequirementAnalysis | None:
        row = connection.execute(
            """
            SELECT id
            FROM job_requirement_analyses
            WHERE job_identity = ?
              AND description_version_id = ?
              AND analysis_content_sha256 = ?
            """,
            (job_identity, description_version_id, content_hash),
        ).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _next_version(self, connection: sqlite3.Connection, job_identity: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM job_requirement_analyses WHERE job_identity = ?",
            (job_identity,),
        ).fetchone()
        return int(row["next_version"])


def validate_extraction_request(request: RequirementExtractionRequest) -> None:
    if request.operation_type != OPERATION_TYPE:
        raise RequirementError("Unsupported extraction operation type.")
    if request.schema_version != EXTRACTION_SCHEMA_VERSION:
        raise RequirementError("Unsupported extraction schema version.")
    if request.description_content_sha256 != sha256_text(request.description_text):
        raise RequirementError("Description content hash does not match the request text.")
    if not request.job_identity or request.description_version_id <= 0:
        raise RequirementError("Extraction request must identify a saved job description version.")


def validate_extraction_response(response: RequirementExtractionResponse, description_text: str) -> None:
    if response.schema_version != EXTRACTION_SCHEMA_VERSION:
        raise RequirementError("Unsupported extraction response schema version.")
    if not response.provider_id:
        raise RequirementError("Extraction response must include a provider identifier.")
    validate_requirements(response.requirements, description_text)


def validate_requirements(requirements: tuple[dict[str, object], ...], description_text: str) -> None:
    seen: set[str] = set()
    for index, requirement in enumerate(requirements):
        path = f"requirements[{index}]"
        if not isinstance(requirement, dict):
            _raise_requirement_validation(path, "invalid_requirement_type", "object", requirement)
        requirement_id = _text(requirement, "id")
        if not requirement_id or requirement_id in seen:
            _raise_requirement_validation(f"{path}.id", "invalid_requirement_id", "unique non-empty string", requirement.get("id"))
        seen.add(requirement_id)
        if not _text(requirement, "name"):
            _raise_requirement_validation(f"{path}.name", "missing_requirement_name", "non-empty string", requirement.get("name"))
        if _text(requirement, "category") not in REQUIREMENT_CATEGORIES:
            _raise_requirement_validation(f"{path}.category", "invalid_requirement_category", sorted(REQUIREMENT_CATEGORIES), requirement.get("category"))
        if _text(requirement, "priority") not in PRIORITIES:
            _raise_requirement_validation(f"{path}.priority", "invalid_requirement_priority", sorted(PRIORITIES), requirement.get("priority"))
        if _text(requirement, "review_status") not in REVIEW_STATUSES:
            _raise_requirement_validation(f"{path}.review_status", "invalid_requirement_review_status", sorted(REVIEW_STATUSES), requirement.get("review_status"))
        excerpt = _text(requirement, "source_excerpt")
        if not excerpt or excerpt not in description_text:
            _raise_requirement_validation(f"{path}.source_excerpt", "invalid_requirement_source_excerpt", "non-empty excerpt present in saved description", requirement.get("source_excerpt"))
        years = requirement.get("minimum_years")
        if years is not None:
            if not isinstance(years, int | float) or years < 0:
                _raise_requirement_validation(f"{path}.minimum_years", "invalid_requirement_minimum_years", "non-negative number or null", years)
            if not re.search(r"\b\d+(?:\.\d+)?\+?\s+years?\b", excerpt, flags=re.IGNORECASE):
                _raise_requirement_validation(f"{path}.minimum_years", "unsupported_requirement_minimum_years", "explicit years in source excerpt", years)
        constraints = requirement.get("constraints", [])
        if not isinstance(constraints, list) or any(not isinstance(item, str) for item in constraints):
            _raise_requirement_validation(f"{path}.constraints", "invalid_requirement_constraints", "list of strings", constraints)
        notes = requirement.get("notes", "")
        if not isinstance(notes, str):
            _raise_requirement_validation(f"{path}.notes", "invalid_requirement_notes", "string", notes)
        alternatives = requirement.get("alternatives", [])
        if not isinstance(alternatives, list) or any(
            not isinstance(group, list) or any(not isinstance(item, str) for item in group) for group in alternatives
        ):
            _raise_requirement_validation(f"{path}.alternatives", "invalid_requirement_alternatives", "list of string lists", alternatives)


def requirement_response_schema() -> dict[str, object]:
    """Provider-facing schema derived from the same constants as application validation."""

    requirement = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "name": {"type": "string", "minLength": 1},
            "original_wording": {"type": "string"},
            "normalized": {"type": "string"},
            "category": {"type": "string", "enum": sorted(REQUIREMENT_CATEGORIES)},
            "priority": {"type": "string", "enum": sorted(PRIORITIES)},
            "source_excerpt": {"type": "string", "minLength": 1},
            "minimum_years": {"type": ["number", "null"], "minimum": 0},
            "constraints": {"type": "array", "items": {"type": "string"}},
            "review_status": {"type": "string", "enum": sorted(REVIEW_STATUSES)},
            "notes": {"type": "string"},
            "alternatives": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
        },
        "required": [
            "id",
            "name",
            "original_wording",
            "normalized",
            "category",
            "priority",
            "source_excerpt",
            "minimum_years",
            "constraints",
            "review_status",
            "notes",
            "alternatives",
        ],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "requirements": {"type": "array", "items": requirement},
            "warnings": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["requirements", "warnings"],
        "additionalProperties": False,
    }


def _raise_requirement_validation(path: str, rule: str, expected: object, actual: object) -> None:
    raise RequirementError(
        f"{rule} at {path}: expected {expected}; got {actual!r}."
    )


def analysis_hash(
    requirements: tuple[dict[str, object], ...],
    warnings: tuple[str, ...],
    errors: tuple[str, ...],
    review_status: str,
    approval_status: str,
) -> str:
    return sha256_text(
        canonical_json(
            {
                "requirements": requirements,
                "warnings": warnings,
                "errors": errors,
                "review_status": review_status,
                "approval_status": approval_status,
            }
        )
    )


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def requirement_from_form(
    *,
    requirement_id: str,
    name: str,
    original_wording: str,
    normalized: str,
    category: str,
    priority: str,
    source_excerpt: str,
    minimum_years: str,
    constraints: str,
    notes: str,
    alternatives: str = "",
    review_status: str = "reviewed",
) -> dict[str, object]:
    years: int | float | None = None
    if minimum_years.strip():
        years_value = float(minimum_years.strip())
        years = int(years_value) if years_value.is_integer() else years_value
    alt_groups = [[item.strip() for item in alternatives.split("|") if item.strip()]] if alternatives.strip() else []
    return {
        "id": requirement_id.strip() or _stable_requirement_id(name, source_excerpt, category, priority),
        "name": name.strip(),
        "original_wording": original_wording.strip() or name.strip(),
        "normalized": normalized.strip() or name.strip().casefold(),
        "category": category.strip(),
        "priority": priority.strip(),
        "source_excerpt": source_excerpt.strip(),
        "minimum_years": years,
        "constraints": [line.strip() for line in constraints.splitlines() if line.strip()],
        "alternatives": alt_groups,
        "notes": notes.strip(),
        "review_status": review_status,
    }


def _mock_requirements_from_text(description_text: str) -> list[dict[str, object]]:
    requirements: list[dict[str, object]] = []
    lines = [line.strip(" -\t") for line in description_text.splitlines() if line.strip(" -\t")]
    for line in lines:
        lowered = line.casefold()
        priority = _priority_for_line(lowered)
        category = _category_for_line(lowered, priority)
        if priority == "informational" and category == "other":
            continue
        years = _years_from_line(line)
        alternatives = _alternatives_from_line(line)
        requirements.append(
            _requirement(
                _stable_requirement_id(line, line, category, priority),
                _requirement_name(line),
                line,
                category,
                priority,
                line,
                minimum_years=years,
                alternatives=alternatives,
            )
        )
    if not requirements:
        requirements.append(
            _requirement(
                "mock-review-needed",
                "Manual requirements review needed",
                "No fixture requirements were recognized.",
                "other",
                "unclear",
                description_text[: min(len(description_text), 120)],
                notes="The deterministic mock provider only recognizes simple synthetic fixture lines.",
            )
        )
    return requirements


def _priority_for_line(lowered: str) -> str:
    if any(marker in lowered for marker in ("responsibilities:", "responsibility:", "you will ", "build ", "maintain ")):
        return "responsibility"
    if any(marker in lowered for marker in ("preferred:", "nice to have", "bonus", "preferred qualification")):
        return "preferred"
    if any(marker in lowered for marker in ("required:", "must have", "requirement:", "minimum qualification")):
        return "required"
    if any(marker in lowered for marker in ("remote", "hybrid", "onsite", "on-site", "sponsorship", "travel", "clearance", "salary", "compensation")):
        return "informational"
    if "year" in lowered and "experience" in lowered:
        return "required"
    return "informational"


def _category_for_line(lowered: str, priority: str) -> str:
    if any(term in lowered for term in ("python", "c#", "typescript", "javascript", "java ", ".net")):
        return "programming_languages"
    if any(term in lowered for term in ("react", "angular", "django", "flask", "spring")):
        return "frameworks_libraries"
    if any(term in lowered for term in ("sql", "postgres", "database", "redis", "snowflake")):
        return "databases_data"
    if any(term in lowered for term in ("aws", "azure", "gcp", "cloud")):
        return "cloud_platforms"
    if any(term in lowered for term in ("docker", "kubernetes", "terraform", "ci/cd", "devops")):
        return "infrastructure_devops"
    if any(term in lowered for term in ("architecture", "design", "distributed")):
        return "architecture_design"
    if any(term in lowered for term in ("test", "testing", "qa", "quality")):
        return "testing_quality"
    if "security" in lowered or "clearance" in lowered:
        return "security"
    if any(term in lowered for term in ("ai", "machine learning", "ml", "llm")):
        return "ai_ml"
    if any(term in lowered for term in ("git", "jira", "tool")):
        return "development_tools"
    if "mentor" in lowered or "lead" in lowered:
        return "leadership_mentoring"
    if "degree" in lowered or "bachelor" in lowered:
        return "education"
    if "certification" in lowered:
        return "certifications"
    if any(term in lowered for term in ("remote", "hybrid", "onsite", "on-site", "sponsorship", "travel", "salary", "compensation")):
        return "employment_constraints"
    if priority == "responsibility":
        return "responsibilities"
    if "experience" in lowered:
        return "professional_experience"
    return "other"


def _years_from_line(line: str) -> int | float | None:
    match = re.search(r"\b(\d+(?:\.\d+)?)\+?\s+years?\b", line, flags=re.IGNORECASE)
    if match is None:
        return None
    value = float(match.group(1))
    return int(value) if value.is_integer() else value


def _alternatives_from_line(line: str) -> list[list[str]]:
    if " or " not in line.casefold():
        return []
    cleaned = re.sub(r"^(required|preferred|responsibilities?|requirement):\s*", "", line, flags=re.IGNORECASE)
    parts = [part.strip(" .") for part in re.split(r"\bor\b", cleaned, flags=re.IGNORECASE) if part.strip(" .")]
    if len(parts) < 2:
        return []
    return [parts]


def _requirement_name(line: str) -> str:
    cleaned = re.sub(r"^(required|preferred|responsibilities?|requirement):\s*", "", line, flags=re.IGNORECASE).strip()
    return cleaned[:80] or "Requirement"


def _requirement(
    requirement_id: str,
    name: str,
    original_wording: str,
    category: str,
    priority: str,
    source_excerpt: str,
    *,
    minimum_years: int | float | None = None,
    alternatives: list[list[str]] | None = None,
    notes: str = "",
) -> dict[str, object]:
    return {
        "id": requirement_id,
        "name": name,
        "original_wording": original_wording,
        "normalized": name.casefold(),
        "category": category,
        "priority": priority,
        "source_excerpt": source_excerpt,
        "minimum_years": minimum_years,
        "constraints": [],
        "alternatives": alternatives or [],
        "notes": notes,
        "review_status": "pending",
    }


def _stable_requirement_id(name: str, source_excerpt: str, category: str, priority: str) -> str:
    return "req-" + sha256_text("|".join([name, source_excerpt, category, priority]))[:16]


def _analysis_from_row(row: sqlite3.Row) -> RequirementAnalysis:
    return RequirementAnalysis(
        id=int(row["id"]),
        job_identity=row["job_identity"],
        description_version_id=int(row["description_version_id"]),
        description_content_sha256=row["description_content_sha256"],
        extraction_schema_version=row["extraction_schema_version"],
        provider_id=row["provider_id"],
        model_id=row["model_id"],
        version=int(row["version"]),
        requirements=tuple(json.loads(row["requirements_json"])),
        warnings=tuple(json.loads(row["warnings_json"])),
        errors=tuple(json.loads(row["errors_json"])),
        review_status=row["review_status"],
        approval_status=row["approval_status"],
        approved_at=row["approved_at"],
        analysis_content_sha256=row["analysis_content_sha256"],
        created_at=row["created_at"],
    )


def _text(requirement: dict[str, object], key: str) -> str:
    value = requirement.get(key)
    return value if isinstance(value, str) else ""


def _timestamp(value: datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
