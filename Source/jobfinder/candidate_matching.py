from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from jobfinder.job_descriptions import DescriptionVersion, sha256_text
from jobfinder.job_requirements import RequirementAnalysis, canonical_json
from jobfinder.profile.models import (
    ClaimDestination,
    ExperienceRecord,
    ExperienceScope,
    VerificationStatus,
)
from jobfinder.profile.store import ProfileStore

MATCH_ENGINE_VERSION = "r3.matching.v1"
MATCH_CONFIG_VERSION = "r3.technology-normalization.v1"
MATCH_STATUSES = {
    "confirmed_match",
    "partial_match",
    "confirmation_needed",
    "no_supporting_evidence",
    "confirmed_gap",
    "unclear_insufficient_information",
    "not_applicable",
}
_TECH_ALIASES = {
    "c#": {"c#", "c sharp"},
    ".net": {".net", "dotnet", "modern .net"},
    "javascript": {"javascript", "js"},
    "typescript": {"typescript", "ts"},
    "sql server": {"sql server", "microsoft sql server", "mssql"},
    "react": {"react"},
    "react native": {"react native"},
    "angular": {"angular"},
    "angularjs": {"angularjs"},
    "aws": {"aws", "amazon web services"},
    "azure": {"azure", "microsoft azure"},
    "docker": {"docker"},
    "kubernetes": {"kubernetes", "k8s"},
    "python": {"python"},
    "sql": {"sql"},
}


class CandidateMatchError(ValueError):
    """Raised when a match report cannot be generated, persisted, or approved as current."""


@dataclass(frozen=True)
class CandidateEvidenceSnapshot:
    fingerprint: str
    records: tuple[dict[str, object], ...]


@dataclass(frozen=True)
class MatchReport:
    id: int
    job_identity: str
    description_version_id: int
    description_content_sha256: str
    requirements_analysis_id: int
    requirements_analysis_content_sha256: str
    evidence_fingerprint: str
    engine_version: str
    config_version: str
    version: int
    evaluations: tuple[dict[str, object], ...]
    coverage: dict[str, object]
    confirmation_queue: tuple[dict[str, object], ...]
    employment_constraints: tuple[dict[str, object], ...]
    content_sha256: str
    created_at: str


@dataclass(frozen=True)
class SaveMatchReportResult:
    report: MatchReport
    created_new_version: bool


class CandidateMatchReportStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS candidate_match_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS candidate_match_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_identity TEXT NOT NULL,
                    description_version_id INTEGER NOT NULL,
                    description_content_sha256 TEXT NOT NULL,
                    requirements_analysis_id INTEGER NOT NULL,
                    requirements_analysis_content_sha256 TEXT NOT NULL,
                    evidence_fingerprint TEXT NOT NULL,
                    engine_version TEXT NOT NULL,
                    config_version TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    evaluations_json TEXT NOT NULL,
                    coverage_json TEXT NOT NULL,
                    confirmation_queue_json TEXT NOT NULL,
                    employment_constraints_json TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(job_identity, content_sha256),
                    UNIQUE(job_identity, version)
                )
                """
            )
            connection.execute(
                """
                INSERT INTO candidate_match_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (MATCH_ENGINE_VERSION,),
            )

    def save_report(self, report: MatchReport) -> SaveMatchReportResult:
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            duplicate = self._get_by_hash(connection, report.job_identity, report.content_sha256)
            if duplicate is not None:
                return SaveMatchReportResult(duplicate, False)
            version = self._next_version(connection, report.job_identity)
            cursor = connection.execute(
                """
                INSERT INTO candidate_match_reports (
                    job_identity, description_version_id, description_content_sha256,
                    requirements_analysis_id, requirements_analysis_content_sha256,
                    evidence_fingerprint, engine_version, config_version, version,
                    evaluations_json, coverage_json, confirmation_queue_json,
                    employment_constraints_json, content_sha256, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.job_identity,
                    report.description_version_id,
                    report.description_content_sha256,
                    report.requirements_analysis_id,
                    report.requirements_analysis_content_sha256,
                    report.evidence_fingerprint,
                    report.engine_version,
                    report.config_version,
                    version,
                    canonical_json(report.evaluations),
                    canonical_json(report.coverage),
                    canonical_json(report.confirmation_queue),
                    canonical_json(report.employment_constraints),
                    report.content_sha256,
                    _timestamp(),
                ),
            )
            saved = self._get(connection, int(cursor.lastrowid))
            if saved is None:
                raise CandidateMatchError("Saved match report could not be reloaded.")
            return SaveMatchReportResult(saved, True)

    def latest_for_job(self, job_identity: str) -> MatchReport | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id
                FROM candidate_match_reports
                WHERE job_identity = ?
                ORDER BY version DESC, id DESC
                LIMIT 1
                """,
                (job_identity,),
            ).fetchone()
            return None if row is None else self._get(connection, int(row["id"]))

    def list_for_job(self, job_identity: str) -> tuple[MatchReport, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id
                FROM candidate_match_reports
                WHERE job_identity = ?
                ORDER BY version DESC, id DESC
                """,
                (job_identity,),
            ).fetchall()
            return tuple(report for row in rows if (report := self._get(connection, int(row["id"]))) is not None)

    def status_for_job(
        self,
        job_identity: str,
        *,
        current_description: DescriptionVersion | None,
        approved_analysis: RequirementAnalysis | None,
        evidence_fingerprint: str | None,
    ) -> str:
        if current_description is None or approved_analysis is None:
            return "unavailable"
        latest = self.latest_for_job(job_identity)
        if latest is None:
            return "analyze"
        if (
            latest.description_version_id != current_description.id
            or latest.requirements_analysis_id != approved_analysis.id
            or latest.requirements_analysis_content_sha256 != approved_analysis.analysis_content_sha256
            or latest.evidence_fingerprint != evidence_fingerprint
            or latest.engine_version != MATCH_ENGINE_VERSION
            or latest.config_version != MATCH_CONFIG_VERSION
        ):
            return "outdated"
        return "view"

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

    def _get(self, connection: sqlite3.Connection, report_id: int) -> MatchReport | None:
        row = connection.execute("SELECT * FROM candidate_match_reports WHERE id = ?", (report_id,)).fetchone()
        return None if row is None else _report_from_row(row)

    def _get_by_hash(self, connection: sqlite3.Connection, job_identity: str, content_hash: str) -> MatchReport | None:
        row = connection.execute(
            "SELECT id FROM candidate_match_reports WHERE job_identity = ? AND content_sha256 = ?",
            (job_identity, content_hash),
        ).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _next_version(self, connection: sqlite3.Connection, job_identity: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM candidate_match_reports WHERE job_identity = ?",
            (job_identity,),
        ).fetchone()
        return int(row["next_version"])


def generate_match_report(
    *,
    job_identity: str,
    description_version: DescriptionVersion,
    requirements_analysis: RequirementAnalysis,
    profile_store: ProfileStore,
) -> MatchReport:
    if requirements_analysis.approval_status != "approved":
        raise CandidateMatchError("Candidate matching requires an approved requirements analysis.")
    if requirements_analysis.description_version_id != description_version.id:
        raise CandidateMatchError("Approved requirements are outdated for the current description.")
    snapshot = candidate_evidence_snapshot(profile_store)
    evaluations = tuple(
        evaluate_requirement(requirement, snapshot.records)
        for requirement in requirements_analysis.requirements
    )
    confirmations = deduplicate_confirmation_queue(evaluation for evaluation in evaluations)
    constraints = tuple(evaluation for evaluation in evaluations if evaluation["requirement_category"] == "employment_constraints")
    coverage = coverage_summary(evaluations)
    content = {
        "job_identity": job_identity,
        "description_version_id": description_version.id,
        "requirements_analysis_id": requirements_analysis.id,
        "requirements_hash": requirements_analysis.analysis_content_sha256,
        "evidence_fingerprint": snapshot.fingerprint,
        "engine_version": MATCH_ENGINE_VERSION,
        "config_version": MATCH_CONFIG_VERSION,
        "evaluations": evaluations,
        "coverage": coverage,
        "confirmation_queue": confirmations,
        "employment_constraints": constraints,
    }
    return MatchReport(
        id=0,
        job_identity=job_identity,
        description_version_id=description_version.id,
        description_content_sha256=description_version.content_sha256,
        requirements_analysis_id=requirements_analysis.id,
        requirements_analysis_content_sha256=requirements_analysis.analysis_content_sha256,
        evidence_fingerprint=snapshot.fingerprint,
        engine_version=MATCH_ENGINE_VERSION,
        config_version=MATCH_CONFIG_VERSION,
        version=0,
        evaluations=evaluations,
        coverage=coverage,
        confirmation_queue=confirmations,
        employment_constraints=constraints,
        content_sha256=sha256_text(canonical_json(content)),
        created_at=_timestamp(),
    )


def candidate_evidence_snapshot(profile_store: ProfileStore) -> CandidateEvidenceSnapshot:
    profile_store.initialize()
    employment = {record.id: record for record in profile_store.list_employment()}
    records = []
    for record in profile_store.list_experience():
        employer = employment.get(record.employment_id or "")
        eligibility = record.claims()
        records.append(
            {
                "id": record.id,
                "description": record.description,
                "scope": record.scope,
                "category": record.category,
                "verification_status": record.verification_status,
                "evidence_source": record.evidence_source,
                "source_ref": record.source_ref,
                "employment_id": record.employment_id,
                "employer_name": employer.employer_name if employer else None,
                "employment_start": employer.start_date if employer else record.date_start,
                "employment_end": employer.end_date if employer else record.date_end,
                "date_start": record.date_start,
                "date_end": record.date_end,
                "technologies": tuple(sorted(technology.name for technology in record.technologies)),
                "eligible_profile": eligibility[ClaimDestination.PROFESSIONAL_PROFILE.value],
                "eligible_technical": eligibility[ClaimDestination.TECHNICAL_EXPERTISE.value],
                "eligible_employer": eligibility[ClaimDestination.EMPLOYER_SPECIFIC.value],
            }
        )
    fingerprint = sha256_text(canonical_json({"engine": MATCH_ENGINE_VERSION, "config": MATCH_CONFIG_VERSION, "records": records}))
    return CandidateEvidenceSnapshot(fingerprint, tuple(records))


def evaluate_requirement(requirement: dict[str, object], evidence_records: tuple[dict[str, object], ...]) -> dict[str, object]:
    category = _text(requirement, "category")
    priority = _text(requirement, "priority")
    requirement_id = _text(requirement, "id")
    name = _text(requirement, "name")
    if priority in {"informational", "responsibility"} and category == "employment_constraints":
        status, supporting, potential = evaluate_constraint(requirement, evidence_records)
    elif category == "employment_constraints":
        status, supporting, potential = evaluate_constraint(requirement, evidence_records)
    else:
        status, supporting, potential = evaluate_capability(requirement, evidence_records)
    missing = _missing_information(requirement, status, potential)
    return {
        "requirement_id": requirement_id,
        "requirement_name": name,
        "requirement_category": category,
        "requirement_priority": priority,
        "match_status": status,
        "supporting_evidence": supporting,
        "potential_evidence": potential,
        "evidence_eligibility": _eligibility_summary(supporting, potential),
        "match_explanation": _explanation(requirement, status, supporting, potential),
        "missing_or_unresolved_information": missing,
        "suggested_confirmation": _confirmation_question(requirement, status, potential, missing),
    }


def evaluate_capability(
    requirement: dict[str, object],
    evidence_records: tuple[dict[str, object], ...],
) -> tuple[str, list[dict[str, object]], list[dict[str, object]]]:
    alternatives = requirement.get("alternatives")
    groups = alternatives if isinstance(alternatives, list) and alternatives else []
    components = _requirement_components(requirement)
    if groups:
        component_sets = [[str(item) for item in group] for group in groups if isinstance(group, list)]
        terms = [item for group in component_sets for item in group]
        confirmed, potential, rejected = _matching_evidence(terms, evidence_records)
        if confirmed:
            return "confirmed_match", confirmed, potential
        if potential:
            return "confirmation_needed", confirmed, potential
        if rejected:
            return "confirmed_gap", [], []
        return "no_supporting_evidence", [], []
    confirmed_all: list[dict[str, object]] = []
    potential_all: list[dict[str, object]] = []
    missing = 0
    rejected_any = False
    for component in components:
        confirmed, potential, rejected = _matching_evidence([component], evidence_records)
        if confirmed:
            confirmed_all.extend(confirmed)
        elif potential:
            potential_all.extend(potential)
        elif rejected:
            rejected_any = True
            missing += 1
        else:
            missing += 1
    years = requirement.get("minimum_years")
    if years is not None and confirmed_all:
        duration_ok = _duration_supports(confirmed_all, float(years))
        if not duration_ok:
            return "partial_match", _dedupe_evidence(confirmed_all), _dedupe_evidence(potential_all)
    if missing == 0 and confirmed_all and not potential_all:
        return "confirmed_match", _dedupe_evidence(confirmed_all), []
    if confirmed_all:
        return "partial_match", _dedupe_evidence(confirmed_all), _dedupe_evidence(potential_all)
    if potential_all:
        return "confirmation_needed", [], _dedupe_evidence(potential_all)
    if rejected_any:
        return "confirmed_gap", [], []
    return "no_supporting_evidence", [], []


def evaluate_constraint(
    requirement: dict[str, object],
    evidence_records: tuple[dict[str, object], ...],
) -> tuple[str, list[dict[str, object]], list[dict[str, object]]]:
    terms = _requirement_components(requirement)
    confirmed, potential, _rejected = _matching_evidence(terms, evidence_records)
    if confirmed:
        return "confirmed_match", confirmed, potential
    if potential:
        return "confirmation_needed", [], potential
    return "unclear_insufficient_information", [], []


def coverage_summary(evaluations: tuple[dict[str, object], ...]) -> dict[str, object]:
    buckets = {
        "required": _summary_bucket(evaluations, {"required"}),
        "preferred": _summary_bucket(evaluations, {"preferred"}),
        "responsibilities": _summary_bucket(evaluations, {"responsibility"}),
        "employment_constraints": _summary_bucket(
            tuple(item for item in evaluations if item["requirement_category"] == "employment_constraints"),
            {"required", "preferred", "responsibility", "informational", "unclear"},
        ),
    }
    return {
        **buckets,
        "notes": "Percentages use evaluated requirements in each bucket as the denominator. They are not ATS scores or hiring probabilities.",
    }


def deduplicate_confirmation_queue(evaluations: Iterator[dict[str, object]] | tuple[dict[str, object], ...]) -> tuple[dict[str, object], ...]:
    seen: set[str] = set()
    items: list[dict[str, object]] = []
    for evaluation in evaluations:
        question = evaluation.get("suggested_confirmation")
        if not isinstance(question, dict) or not question:
            continue
        key = canonical_json(question)
        if key not in seen:
            seen.add(key)
            items.append(question)
    return tuple(items)


def normalize_technology(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9+#.]+", " ", value.casefold()).strip()
    for canonical, aliases in _TECH_ALIASES.items():
        if cleaned in aliases:
            return canonical
    return cleaned


def _matching_evidence(
    terms: list[str],
    evidence_records: tuple[dict[str, object], ...],
) -> tuple[list[dict[str, object]], list[dict[str, object]], list[dict[str, object]]]:
    normalized_terms = {normalize_technology(term) for term in terms if term.strip()}
    confirmed: list[dict[str, object]] = []
    potential: list[dict[str, object]] = []
    rejected: list[dict[str, object]] = []
    for record in evidence_records:
        if not _record_matches_terms(record, normalized_terms):
            continue
        status = str(record["verification_status"])
        evidence = _evidence_ref(record)
        if status == VerificationStatus.REJECTED.value:
            rejected.append(evidence)
        elif status == VerificationStatus.CANDIDATE_CONFIRMED.value and record.get("eligible_technical") and record.get("scope") != ExperienceScope.UNRESOLVED.value:
            confirmed.append(evidence)
        else:
            potential.append(evidence)
    return _dedupe_evidence(confirmed), _dedupe_evidence(potential), _dedupe_evidence(rejected)


def _record_matches_terms(record: dict[str, object], normalized_terms: set[str]) -> bool:
    text_terms = _tokens(str(record.get("description", "")))
    tech_terms = {normalize_technology(str(item)) for item in record.get("technologies", ())}
    combined = text_terms | tech_terms
    return any(term in combined for term in normalized_terms)


def _tokens(value: str) -> set[str]:
    tokens = {normalize_technology(value)}
    words = re.findall(r"[A-Za-z0-9+#.]+", value)
    tokens.update(normalize_technology(word) for word in words)
    for size in (2, 3):
        for index in range(max(0, len(words) - size + 1)):
            tokens.add(normalize_technology(" ".join(words[index : index + size])))
    return tokens


def _requirement_components(requirement: dict[str, object]) -> list[str]:
    text = " ".join(str(requirement.get(key, "")) for key in ("name", "normalized", "original_wording") if requirement.get(key))
    known_terms = _known_terms_in_text(text)
    if known_terms:
        if " and " in text.casefold():
            return known_terms
        return known_terms[:1]
    primary = _text(requirement, "name") or _text(requirement, "normalized") or _text(requirement, "original_wording")
    if " and " in primary.casefold():
        return [part.strip(" .") for part in re.split(r"\band\b", primary, flags=re.IGNORECASE) if part.strip(" .")]
    return [primary.strip(" .")] if primary.strip(" .") else []


def _known_terms_in_text(text: str) -> list[str]:
    text_tokens = _tokens(text)
    matches: list[tuple[int, str]] = []
    for canonical, aliases in _TECH_ALIASES.items():
        for alias in aliases:
            if normalize_technology(alias) in text_tokens:
                matches.append((text.casefold().find(alias.casefold()), canonical))
                break
    return [canonical for _index, canonical in sorted(matches)]


def _duration_supports(evidence: list[dict[str, object]], required_years: float) -> bool:
    total_months = 0
    ranges: set[tuple[str, str]] = set()
    for item in evidence:
        start = item.get("date_start")
        end = item.get("date_end")
        if isinstance(start, str) and isinstance(end, str):
            ranges.add((start, end))
    for start, end in ranges:
        total_months += max(0, _month_index(end) - _month_index(start) + 1)
    return total_months >= required_years * 12


def _month_index(value: str) -> int:
    year, month = value.split("-")[:2]
    return int(year) * 12 + int(month)


def _summary_bucket(evaluations: tuple[dict[str, object], ...], priorities: set[str]) -> dict[str, object]:
    selected = [item for item in evaluations if item["requirement_priority"] in priorities]
    counts = {status: 0 for status in sorted(MATCH_STATUSES)}
    for item in selected:
        counts[str(item["match_status"])] += 1
    total = len(selected)
    confirmed = counts["confirmed_match"]
    return {
        "total": total,
        "confirmed_matches": confirmed,
        "partial_matches": counts["partial_match"],
        "confirmation_needed": counts["confirmation_needed"],
        "no_supporting_evidence": counts["no_supporting_evidence"],
        "confirmed_gaps": counts["confirmed_gap"],
        "unclear": counts["unclear_insufficient_information"],
        "not_applicable": counts["not_applicable"],
        "confirmed_percent": 0 if total == 0 else round((confirmed / total) * 100, 1),
    }


def _evidence_ref(record: dict[str, object]) -> dict[str, object]:
    return {
        "id": record["id"],
        "description": record["description"],
        "verification_status": record["verification_status"],
        "scope": record["scope"],
        "category": record["category"],
        "employer_name": record["employer_name"],
        "source_ref": record["source_ref"],
        "date_start": record["date_start"] or record["employment_start"],
        "date_end": record["date_end"] or record["employment_end"],
    }


def _dedupe_evidence(items: list[dict[str, object]]) -> list[dict[str, object]]:
    seen: set[str] = set()
    result = []
    for item in items:
        key = str(item["id"])
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _eligibility_summary(supporting: list[dict[str, object]], potential: list[dict[str, object]]) -> str:
    if supporting:
        return "candidate_confirmed_eligible"
    if potential:
        statuses = sorted({str(item["verification_status"]) for item in potential})
        return "confirmation_needed:" + ",".join(statuses)
    return "none"


def _missing_information(requirement: dict[str, object], status: str, potential: list[dict[str, object]]) -> str:
    if status == "confirmation_needed":
        return "Candidate confirmation is needed before this can count as eligible evidence."
    if status == "partial_match":
        return "Some required components or duration evidence remain insufficient."
    if status == "no_supporting_evidence":
        return "No supporting candidate evidence was found in eligible profile records."
    if status == "unclear_insufficient_information":
        return "Candidate information for this constraint is unknown or insufficient."
    if potential:
        return "Potential evidence exists but is not eligible as confirmed support."
    return ""


def _confirmation_question(
    requirement: dict[str, object],
    status: str,
    potential: list[dict[str, object]],
    missing: str,
) -> dict[str, object] | None:
    if status not in {"confirmation_needed", "partial_match", "unclear_insufficient_information"}:
        return None
    return {
        "requirement_id": _text(requirement, "id"),
        "requirement_name": _text(requirement, "name"),
        "current_status": status,
        "existing_evidence": potential,
        "information_needed": missing or "Please confirm whether this requirement is supported by candidate evidence.",
        "why_it_matters": "Unconfirmed evidence cannot count as confirmed match coverage.",
    }


def _explanation(
    requirement: dict[str, object],
    status: str,
    supporting: list[dict[str, object]],
    potential: list[dict[str, object]],
) -> str:
    if status == "confirmed_match":
        return f"Confirmed eligible evidence supports {len(supporting)} matching record(s)."
    if status == "partial_match":
        return "Some components are supported, but other components or duration evidence remain unresolved."
    if status == "confirmation_needed":
        return f"Potential evidence exists in {len(potential)} unapproved or unresolved record(s), but it cannot count as confirmed."
    if status == "confirmed_gap":
        return "Only rejected or explicit negative evidence matched this requirement."
    if status == "unclear_insufficient_information":
        return "The profile does not contain enough confirmed information to evaluate this constraint."
    if status == "not_applicable":
        return "This requirement was marked not applicable."
    return "No supporting candidate evidence was found."


def _report_from_row(row: sqlite3.Row) -> MatchReport:
    return MatchReport(
        id=int(row["id"]),
        job_identity=row["job_identity"],
        description_version_id=int(row["description_version_id"]),
        description_content_sha256=row["description_content_sha256"],
        requirements_analysis_id=int(row["requirements_analysis_id"]),
        requirements_analysis_content_sha256=row["requirements_analysis_content_sha256"],
        evidence_fingerprint=row["evidence_fingerprint"],
        engine_version=row["engine_version"],
        config_version=row["config_version"],
        version=int(row["version"]),
        evaluations=tuple(json.loads(row["evaluations_json"])),
        coverage=json.loads(row["coverage_json"]),
        confirmation_queue=tuple(json.loads(row["confirmation_queue_json"])),
        employment_constraints=tuple(json.loads(row["employment_constraints_json"])),
        content_sha256=row["content_sha256"],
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
