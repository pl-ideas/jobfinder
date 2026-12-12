from __future__ import annotations

from dataclasses import dataclass

from jobfinder.profile.dates import range_is_reversed, ranges_overlap
from jobfinder.profile.models import (
    CATEGORY_VALUES,
    EVIDENCE_VALUES,
    SCOPE_VALUES,
    VERIFICATION_VALUES,
    ExperienceScope,
    VerificationStatus,
)
from jobfinder.profile.store import ProfileStore


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    message: str


def technology_release_date_findings(store: ProfileStore) -> list[Finding]:
    """Future integration point for historical technology availability.

    Milestone 1 does not compare technology names with public release dates.
    A later milestone can append findings from this function without changing import.
    """

    del store
    return []


def validate_profile(store: ProfileStore) -> list[Finding]:
    findings: list[Finding] = []
    employment = store.list_employment()
    experience = store.list_experience()
    skills = {
        record.description.casefold()
        for record in experience
        if record.scope == ExperienceScope.CAREER_WIDE.value
    }

    seen_employment: dict[str, str] = {}
    for record in employment:
        if not record.employer_name.strip():
            findings.append(Finding("error", "missing_employer", f"{record.id} is missing an employer name."))
        if not record.job_title.strip():
            findings.append(Finding("error", "missing_title", f"{record.id} is missing a job title."))
        if record.verification_status not in VERIFICATION_VALUES:
            findings.append(Finding("error", "invalid_verification", f"{record.id} has an invalid verification status."))
        if record.evidence_source not in EVIDENCE_VALUES or not record.source_ref:
            findings.append(Finding("error", "missing_evidence", f"{record.id} is missing evidence source or source reference."))
        if range_is_reversed(record.start_date, record.end_date):
            findings.append(
                Finding(
                    "error",
                    "invalid_date_range",
                    f"{record.employer_name} ends {record.end_date} before it starts {record.start_date}.",
                )
            )
        if record.start_date is None and record.date_text:
            findings.append(
                Finding(
                    "warning",
                    "unparsed_dates",
                    f"{record.employer_name} kept unparsed date text: {record.date_text}",
                )
            )
        previous = seen_employment.get(record.import_key)
        if previous:
            findings.append(Finding("error", "duplicate_employment", f"Duplicate employment import key {record.import_key}."))
        seen_employment[record.import_key] = record.id

    seen_experience: dict[str, str] = {}
    employment_ids = {record.id for record in employment}
    for record in experience:
        if record.verification_status not in VERIFICATION_VALUES:
            findings.append(Finding("error", "invalid_verification", f"{record.id} has an invalid verification status."))
        if record.scope not in SCOPE_VALUES:
            findings.append(Finding("error", "invalid_scope", f"{record.id} has an invalid scope."))
        if record.category not in CATEGORY_VALUES:
            findings.append(Finding("error", "invalid_category", f"{record.id} has an invalid category."))
        if record.evidence_source not in EVIDENCE_VALUES or not record.source_ref:
            findings.append(Finding("error", "missing_evidence", f"{record.id} is missing evidence source or source reference."))
        if record.scope == ExperienceScope.EMPLOYMENT.value and record.employment_id not in employment_ids:
            findings.append(Finding("error", "invalid_employment_association", f"{record.id} points at a missing employer."))
        if record.scope != ExperienceScope.EMPLOYMENT.value and record.employment_id:
            findings.append(Finding("error", "invalid_employment_association", f"{record.id} has an employer while its scope is {record.scope}."))
        if record.import_key in seen_experience:
            findings.append(Finding("error", "duplicate_experience", f"Duplicate experience import key {record.import_key}."))
        seen_experience[record.import_key] = record.id
        if (
            record.scope == ExperienceScope.EMPLOYMENT.value
            and record.evidence_source == "master_resume"
            and record.description.casefold() in skills
            and record.category == "skill"
        ):
            findings.append(
                Finding(
                    "error",
                    "automatic_employer_association",
                    f"{record.id} copies a career-wide skill onto an employer without an explicit association command.",
                )
            )
        for technology in record.technologies:
            haystack = f"{record.description}\n{record.source_text}".casefold()
            if technology.name.casefold() not in haystack:
                findings.append(
                    Finding(
                        "error",
                        "unsupported_technology",
                        f"{technology.name} is linked to experience {record.id} but is not in the source text.",
                    )
                )
            if technology.version_text and technology.version_text.casefold() not in haystack:
                findings.append(
                    Finding(
                        "error",
                        "unsupported_technology_version",
                        f"{technology.name} version '{technology.version_text}' is not present in the source text.",
                    )
                )

    for left_index, left in enumerate(employment):
        for right in employment[left_index + 1 :]:
            if left.verification_status == VerificationStatus.REJECTED.value or right.verification_status == VerificationStatus.REJECTED.value:
                continue
            if ranges_overlap(left.start_date, left.end_date, right.start_date, right.end_date):
                findings.append(
                    Finding(
                        "info",
                        "overlapping_employment",
                        f"{left.employer_name} ({left.date_text}) overlaps {right.employer_name} ({right.date_text}). "
                        "Overlap is retained for confirmation and is not treated as an error.",
                    )
                )
    findings.extend(technology_release_date_findings(store))
    return findings


def error_findings(findings: list[Finding]) -> list[Finding]:
    return [finding for finding in findings if finding.severity == "error"]
