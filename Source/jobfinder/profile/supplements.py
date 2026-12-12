from __future__ import annotations

from jobfinder.profile.models import (
    EvidenceSource,
    ExperienceCategory,
    ExperienceRecord,
    ExperienceScope,
    TechnologyLink,
    VerificationStatus,
)
from jobfinder.profile.store import ProfileStore


GIT_DESCRIPTION = (
    "Git has been used throughout the candidate's documented software engineering career as a "
    "source-control repository system. Git command-line workflows are part of normal day-to-day "
    "development, including creating branches, merging branches, and resolving merge conflicts. "
    "This employer association comes from the candidate's explicit career-wide confirmation. "
    "It does not establish that the employer used GitHub as its repository hosting provider."
)

ON_CALL_DESCRIPTION = (
    "The candidate has participated in on-call rotations at this employer. "
    "Incident frequency, response times, service-level agreements, and other operational metrics "
    "were not confirmed."
)

GITHUB_ACTIONS_DESCRIPTION = (
    "The candidate has used GitHub Actions with CI/CD workflows. "
    "Employer association and implementation details are unconfirmed."
)

MCP_DESCRIPTION = (
    "The candidate has connected to and integrated with MCP servers using Claude, Cursor Desktop, "
    "and Visual Studio Code. Employer association, project details, and dates are unconfirmed. "
    "This record does not state that the candidate designed, implemented, hosted, or operated "
    "production MCP servers."
)

AI_AGENTS_DESCRIPTION = (
    "The candidate has worked with AI agents. Employer associations, specific projects, "
    "implementation details, and dates are unconfirmed. This record does not state LLM API "
    "experience, production AI infrastructure, or autonomous agent development."
)

TOOL_CALLING_DESCRIPTION = (
    "The candidate has worked with tool calling. Employer associations, specific projects, "
    "implementation details, and dates are unconfirmed. This record does not state LLM API "
    "experience, production AI infrastructure, or autonomous agent development."
)


def apply_candidate_supplements(store: ProfileStore) -> dict[str, int]:
    """Record facts the candidate confirmed for Milestone 1. Idempotent, and it does not edit the resume."""

    created = 0
    preserved = 0
    employment_rows = [
        row for row in store.list_employment() if row.verification_status != VerificationStatus.REJECTED.value
    ]
    pending: list[ExperienceRecord] = []
    for employment in employment_rows:
        pending.append(_employment_supplement(
            import_suffix="git",
            employment_import_key=employment.import_key,
            category=ExperienceCategory.TECHNOLOGY.value,
            description=GIT_DESCRIPTION,
            notes="Explicit career-wide Git confirmation applied to this documented employer. GitHub hosting was not confirmed.",
            technologies=(TechnologyLink("Git", None, "Git"),),
            source_ref="candidate-confirmation:milestone-1:git",
        ))
        pending.append(_employment_supplement(
            import_suffix="on-call",
            employment_import_key=employment.import_key,
            category=ExperienceCategory.PRODUCTION_OPERATIONS.value,
            description=ON_CALL_DESCRIPTION,
            notes="Explicit confirmation of on-call participation. No operational metrics were added.",
            technologies=(),
            source_ref="candidate-confirmation:milestone-1:on-call",
        ))
    pending.extend(
        [
            _unresolved_supplement(
                import_key="supplement:github-actions",
                description=GITHUB_ACTIONS_DESCRIPTION,
                notes="Candidate-confirmed. Employer association remains unresolved.",
                technologies=(TechnologyLink("GitHub Actions", None, "GitHub Actions"),),
                source_ref="candidate-confirmation:milestone-1:github-actions",
            ),
            _unresolved_supplement(
                import_key="supplement:mcp",
                description=MCP_DESCRIPTION,
                notes=(
                    "Candidate-confirmed MCP client integration. "
                    "Not classified as personal experience. Not a claim of operating production MCP servers."
                ),
                technologies=(
                    TechnologyLink("MCP", None, "MCP"),
                    TechnologyLink("Claude", None, "Claude"),
                    TechnologyLink("Cursor Desktop", None, "Cursor Desktop"),
                    TechnologyLink("Visual Studio Code", None, "Visual Studio Code"),
                ),
                source_ref="candidate-confirmation:milestone-1:mcp",
            ),
            _unresolved_supplement(
                import_key="supplement:ai-agents",
                description=AI_AGENTS_DESCRIPTION,
                notes="Candidate-confirmed. Scope is unresolved. Not classified as personal experience.",
                technologies=(TechnologyLink("AI agents", None, "AI agents"),),
                source_ref="candidate-confirmation:milestone-1:ai-agents",
            ),
            _unresolved_supplement(
                import_key="supplement:tool-calling",
                description=TOOL_CALLING_DESCRIPTION,
                notes="Candidate-confirmed. Scope is unresolved. Not classified as personal experience.",
                technologies=(TechnologyLink("tool calling", None, "tool calling"),),
                source_ref="candidate-confirmation:milestone-1:tool-calling",
            ),
        ]
    )
    for record in pending:
        if store.add_experience(record):
            created += 1
        else:
            preserved += 1
    return {"created": created, "preserved": preserved, "employment_considered": len(employment_rows)}


def _employment_supplement(
    *,
    import_suffix: str,
    employment_import_key: str,
    category: str,
    description: str,
    notes: str,
    technologies: tuple[TechnologyLink, ...],
    source_ref: str,
) -> ExperienceRecord:
    return ExperienceRecord(
        id=_stable_placeholder(f"{import_suffix}:{employment_import_key}"),
        scope=ExperienceScope.EMPLOYMENT.value,
        category=category,
        description=description,
        employment_id=None,
        verification_status=VerificationStatus.CANDIDATE_CONFIRMED.value,
        evidence_source=EvidenceSource.CANDIDATE_CONFIRMATION.value,
        source_ref=source_ref,
        source_text=description,
        date_start=None,
        date_end=None,
        date_text=None,
        notes=notes,
        protected=True,
        import_key=f"supplement:{import_suffix}:{employment_import_key}",
        technologies=technologies,
        employment_import_key=employment_import_key,
    )


def _unresolved_supplement(
    *,
    import_key: str,
    description: str,
    notes: str,
    technologies: tuple[TechnologyLink, ...],
    source_ref: str,
) -> ExperienceRecord:
    return ExperienceRecord(
        id=_stable_placeholder(import_key),
        scope=ExperienceScope.UNRESOLVED.value,
        category=ExperienceCategory.TECHNOLOGY.value,
        description=description,
        employment_id=None,
        verification_status=VerificationStatus.CANDIDATE_CONFIRMED.value,
        evidence_source=EvidenceSource.CANDIDATE_CONFIRMATION.value,
        source_ref=source_ref,
        source_text=description,
        date_start=None,
        date_end=None,
        date_text=None,
        notes=notes,
        protected=True,
        import_key=import_key,
        technologies=technologies,
    )


def _stable_placeholder(value: str) -> str:
    return f"new:{value}"
