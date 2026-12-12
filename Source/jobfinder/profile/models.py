from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class VerificationStatus(StrEnum):
    """How far a profile fact has been accepted for later resume generation.

    ``supported_by_master_resume`` means the text appears in the master resume.
    That is not an external verification and it is not a candidate confirmation.
    """

    SUPPORTED_BY_MASTER_RESUME = "supported_by_master_resume"
    CANDIDATE_CONFIRMED = "candidate_confirmed"
    PENDING_VERIFICATION = "pending_verification"
    REJECTED = "rejected"


class EvidenceSource(StrEnum):
    """Where the fact came from. Independent of verification status."""

    MASTER_RESUME = "master_resume"
    CANDIDATE_CONFIRMATION = "candidate_confirmation"


class ExperienceScope(StrEnum):
    EMPLOYMENT = "employment"
    CAREER_WIDE = "career_wide"
    INDEPENDENT = "independent"
    UNRESOLVED = "unresolved"


class ExperienceCategory(StrEnum):
    RESPONSIBILITY = "responsibility"
    TECHNOLOGY = "technology"
    ARCHITECTURE = "architecture"
    BUSINESS_DOMAIN = "business_domain"
    LEADERSHIP = "leadership"
    MENTORSHIP = "mentorship"
    COLLABORATION = "collaboration"
    PRODUCTION_OPERATIONS = "production_operations"
    ACHIEVEMENT = "achievement"
    METRIC = "metric"
    SKILL = "skill"


VERIFICATION_VALUES = {status.value for status in VerificationStatus}
EVIDENCE_VALUES = {source.value for source in EvidenceSource}
SCOPE_VALUES = {scope.value for scope in ExperienceScope}
CATEGORY_VALUES = {category.value for category in ExperienceCategory}


class ClaimDestination(StrEnum):
    PROFESSIONAL_PROFILE = "professional_profile"
    TECHNICAL_EXPERTISE = "technical_expertise"
    EMPLOYER_SPECIFIC = "employer_specific"
    INDEPENDENT_PROJECT = "independent_project"


CLAIM_DESTINATIONS = tuple(destination.value for destination in ClaimDestination)

_EMPLOYMENT_DENIALS = (
    "employer association",
    "employer associations",
    "does not establish that the employer",
)
_EMPLOYMENT_IMPLICATIONS = (
    "at this employer",
    "while employed",
    "in this role",
    "for this employer",
)
_INDEPENDENT_DENIALS = (
    "not classified as personal",
    "not a personal project",
    "not an independent project",
)
_INDEPENDENT_IMPLICATIONS = (
    "personal project",
    "independent project",
    "independent research",
    "side project",
)


def wording_implies_employment(text: str) -> bool:
    """True when unresolved wording asserts a specific employment claim."""

    lowered = text.lower()
    if any(phrase in lowered for phrase in _EMPLOYMENT_DENIALS):
        return False
    return any(phrase in lowered for phrase in _EMPLOYMENT_IMPLICATIONS)


def wording_implies_independent(text: str) -> bool:
    """True when unresolved wording asserts an independent or personal project."""

    lowered = text.lower()
    if any(phrase in lowered for phrase in _INDEPENDENT_DENIALS):
        return False
    return any(phrase in lowered for phrase in _INDEPENDENT_IMPLICATIONS)


def claim_eligibility(
    *,
    verification_status: str,
    scope: str,
    description: str,
    notes: str | None = None,
) -> dict[str, bool]:
    """Context-specific claim destinations. Master-resume support alone allows none."""

    result = {destination: False for destination in CLAIM_DESTINATIONS}
    if verification_status != VerificationStatus.CANDIDATE_CONFIRMED.value:
        return result
    wording = f"{description}\n{notes or ''}"
    implies_employment = wording_implies_employment(wording)
    implies_independent = wording_implies_independent(wording)
    if scope == ExperienceScope.CAREER_WIDE.value:
        result[ClaimDestination.PROFESSIONAL_PROFILE.value] = True
        result[ClaimDestination.TECHNICAL_EXPERTISE.value] = True
        return result
    if scope == ExperienceScope.UNRESOLVED.value:
        neutral = not implies_employment and not implies_independent
        result[ClaimDestination.PROFESSIONAL_PROFILE.value] = neutral
        result[ClaimDestination.TECHNICAL_EXPERTISE.value] = neutral
        return result
    if scope == ExperienceScope.EMPLOYMENT.value:
        result[ClaimDestination.PROFESSIONAL_PROFILE.value] = True
        result[ClaimDestination.TECHNICAL_EXPERTISE.value] = True
        result[ClaimDestination.EMPLOYER_SPECIFIC.value] = True
        return result
    if scope == ExperienceScope.INDEPENDENT.value:
        result[ClaimDestination.PROFESSIONAL_PROFILE.value] = not implies_employment
        result[ClaimDestination.TECHNICAL_EXPERTISE.value] = True
        result[ClaimDestination.INDEPENDENT_PROJECT.value] = True
        return result
    return result


def allows_employer_claim(verification_status: str, scope: str, description: str = "", notes: str | None = None) -> bool:
    """True only for a confirmed fact tied to one employment record."""

    return claim_eligibility(
        verification_status=verification_status,
        scope=scope,
        description=description,
        notes=notes,
    )[ClaimDestination.EMPLOYER_SPECIFIC.value]


@dataclass(frozen=True)
class IdentityRecord:
    id: str
    person_name: str
    headline: str
    summary: str
    verification_status: str
    evidence_source: str
    source_ref: str
    source_text: str
    protected: bool
    import_key: str
    source_sha256: str | None = None
    verified_at: str | None = None
    approval_scope: str | None = None
    approved_source_sha256: str | None = None


@dataclass(frozen=True)
class LinkRecord:
    id: str
    label: str
    url: str
    verification_status: str
    evidence_source: str
    source_ref: str
    protected: bool
    import_key: str


@dataclass(frozen=True)
class ContactRecord:
    id: str
    kind: str
    value: str
    verification_status: str
    evidence_source: str
    source_ref: str
    protected: bool
    import_key: str


@dataclass(frozen=True)
class EmploymentRecord:
    id: str
    employer_name: str
    job_title: str
    start_date: str | None
    end_date: str | None
    date_precision: str
    date_text: str
    verification_status: str
    evidence_source: str
    source_ref: str
    source_text: str
    protected: bool
    import_key: str
    source_sha256: str | None = None
    verified_at: str | None = None
    approval_scope: str | None = None
    approved_source_sha256: str | None = None


@dataclass(frozen=True)
class TechnologyLink:
    name: str
    version_text: str | None
    source_text: str


@dataclass(frozen=True)
class ExperienceRecord:
    id: str
    scope: str
    category: str
    description: str
    employment_id: str | None
    verification_status: str
    evidence_source: str
    source_ref: str
    source_text: str
    date_start: str | None
    date_end: str | None
    date_text: str | None
    notes: str | None
    protected: bool
    import_key: str
    technologies: tuple[TechnologyLink, ...] = ()
    employment_import_key: str | None = None
    source_sha256: str | None = None
    verified_at: str | None = None
    approval_scope: str | None = None
    approved_source_sha256: str | None = None

    def claims(self) -> dict[str, bool]:
        return claim_eligibility(
            verification_status=self.verification_status,
            scope=self.scope,
            description=self.description,
            notes=self.notes,
        )

    @property
    def employer_claim_allowed(self) -> bool:
        return self.claims()[ClaimDestination.EMPLOYER_SPECIFIC.value]


@dataclass(frozen=True)
class ParseWarning:
    code: str
    message: str
    source_ref: str | None = None
