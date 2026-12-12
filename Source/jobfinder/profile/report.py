from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from jobfinder.daily_storage import default_project_root
from jobfinder.profile.models import CLAIM_DESTINATIONS, ClaimDestination, ExperienceScope, VerificationStatus
from jobfinder.profile.resume_inventory import render_resume_reconciliation
from jobfinder.profile.store import ProfileError, ProfileStore, master_resume_path
from jobfinder.profile.validate import validate_profile


def default_export_path() -> Path:
    return default_project_root() / "data" / "exports" / "career-profile.json"


def default_report_path() -> Path:
    return default_project_root() / "data" / "career-profile-review.md"


def assert_safe_output(path: Path) -> Path:
    resolved = path.resolve()
    master = master_resume_path().resolve()
    if resolved == master:
        raise ProfileError("Refusing to write Documentation/current-resume.md.")
    documentation = (default_project_root() / "Documentation").resolve()
    if resolved == documentation or documentation in resolved.parents:
        raise ProfileError("Refusing to write career profile output under Documentation/.")
    return resolved


def export_profile(store: ProfileStore, path: Path | None = None) -> Path:
    destination = assert_safe_output(path or default_export_path())
    destination.parent.mkdir(parents=True, exist_ok=True)
    identity = store.get_identity()
    payload = {
        "schemaVersion": store.schema_version(),
        "identity": None if identity is None else identity.__dict__,
        "links": [record.__dict__ for record in store.list_links()],
        "contacts": [record.__dict__ for record in store.list_contacts()],
        "employment": [record.__dict__ for record in store.list_employment()],
        "experience": [_experience_dict(record) for record in store.list_experience()],
        "careerWideSkills": [_experience_dict(record) for record in store.list_skills()],
        "warnings": [warning.__dict__ for warning in store.latest_warnings()],
        "findings": [finding.__dict__ for finding in validate_profile(store)],
    }
    destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return destination


def write_review_report(store: ProfileStore, path: Path | None = None) -> Path:
    destination = assert_safe_output(path or default_report_path())
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_review_report(store), encoding="utf-8")
    return destination


def render_review_report(store: ProfileStore) -> str:
    identity = store.get_identity()
    employment = store.list_employment()
    experience = store.list_experience()
    skills = store.list_skills()
    awaiting = store.list_awaiting_verification()
    unresolved_scope = store.list_confirmed_unresolved()
    rejected = store.list_rejected()
    warnings = store.latest_warnings()
    findings = validate_profile(store)
    supplements = [record for record in experience if record.evidence_source == "candidate_confirmation"]
    latest = store.latest_import()
    employers = {record.id: record.employer_name for record in employment}
    status_counts = Counter(record.verification_status for record in experience)
    scope_counts = Counter(record.scope for record in experience)
    claim_counts = {
        destination: sum(1 for record in experience if record.claims()[destination]) for destination in CLAIM_DESTINATIONS
    }
    lines = [
        "# Career profile review",
        "",
        "This report is private operational data. It is generated for candidate review.",
        "Imported master-resume facts keep their original evidence source until a person approves them.",
        "Approval has not been run by report generation.",
        "Overlaps, missing sections, and resume-version differences are listed. They were not corrected automatically.",
        "",
        "## Source resume",
        "",
    ]
    if latest is None:
        lines.append("No resume import is stored.")
    else:
        lines.append(f"- Imported path: {latest[0]}")
        lines.append(f"- Imported sha256: {latest[1]}")
    if identity is None:
        lines.extend(["", "No identity record is stored."])
    else:
        lines.extend(
            [
                "",
                "## Identity",
                "",
                f"- Name: {identity.person_name}",
                f"- Headline: {identity.headline or '(missing)'}",
                f"- Verification: {identity.verification_status}",
                f"- Evidence source: {identity.evidence_source}",
                f"- Source reference: {identity.source_ref}",
                f"- Source sha256: {identity.source_sha256 or '(none)'}",
                "",
                "### Summary as imported",
                "",
                identity.summary or "(missing)",
            ]
        )
    lines.extend(["", "## Counts", ""])
    lines.append(f"- Employment records: {len(employment)}")
    lines.append(f"- Experience records: {len(experience)}")
    lines.append(f"- Career-wide skills: {len(skills)}")
    lines.append(f"- Candidate-confirmed supplemental records: {len(supplements)}")
    lines.append(f"- Profile links: {len(store.list_links())}")
    lines.append(f"- Contact details: {len(store.list_contacts())}")
    lines.extend(["", "## Experience counts by verification status", ""])
    for status in VerificationStatus:
        lines.append(f"- {status.value}: {status_counts[status.value]}")
    lines.extend(["", "## Experience counts by scope", ""])
    for scope in ExperienceScope:
        lines.append(f"- {scope.value}: {scope_counts[scope.value]}")
    lines.extend(["", "## Eligibility counts by claim destination", ""])
    lines.append("These counts include only candidate-confirmed records that meet the destination rules.")
    for destination in CLAIM_DESTINATIONS:
        lines.append(f"- {destination}: {claim_counts[destination]}")
    lines.extend(["", "## Employment", ""])
    if not employment:
        lines.append("No employment records were imported.")
    for record in employment:
        lines.append(
            f"- {record.id} | {record.employer_name} | {record.job_title} | "
            f"{record.start_date or 'unparsed'} to {record.end_date or 'open'} | "
            f"source dates: {record.date_text or 'missing'} | {record.verification_status} | "
            f"{record.evidence_source} | {record.source_ref}"
        )
    lines.extend(["", "## Employer-specific technology associations", ""])
    for record in employment:
        names = sorted(
            {
                technology.name + (f" ({technology.version_text})" if technology.version_text else "")
                for item in experience
                if item.employment_id == record.id
                for technology in item.technologies
            }
        )
        rendered = ", ".join(names) if names else "(none linked; original bullets are unchanged)"
        lines.append(f"- {record.employer_name}: {rendered}")
    lines.extend(["", "## Records awaiting candidate approval", ""])
    lines.append("These records are supported by the master resume or pending verification. They are not generation-eligible.")
    if not awaiting:
        lines.append("No experience records are awaiting verification.")
    for record in awaiting:
        employer = employers.get(record.employment_id or "", "career-wide or unassigned")
        lines.append(
            f"- {record.id} | {record.scope} | {record.category} | {employer} | "
            f"{record.verification_status} | {record.evidence_source} | {record.source_ref} | {record.description}"
        )
    lines.extend(["", "## Candidate-confirmed records with unresolved scope", ""])
    lines.append("These records are confirmed. They are not employer claims and they are not independent-project claims.")
    if not unresolved_scope:
        lines.append("No candidate-confirmed records have unresolved scope.")
    for record in unresolved_scope:
        claims = record.claims()
        lines.append(
            f"- {record.id} | profile={claims[ClaimDestination.PROFESSIONAL_PROFILE.value]} | "
            f"expertise={claims[ClaimDestination.TECHNICAL_EXPERTISE.value]} | "
            f"employer={claims[ClaimDestination.EMPLOYER_SPECIFIC.value]} | "
            f"independent={claims[ClaimDestination.INDEPENDENT_PROJECT.value]} | {record.description}"
        )
    lines.extend(["", "## Rejected records", ""])
    if not rejected:
        lines.append("No experience records are rejected.")
    for record in rejected:
        lines.append(f"- {record.id} | {record.scope} | {record.description}")
    lines.extend(["", "## Candidate-confirmed supplemental experience", ""])
    if not supplements:
        lines.append("No supplemental records are stored. Run `profile apply-supplements` after the resume import.")
    for record in supplements:
        employer = employers.get(record.employment_id or "", "unresolved scope")
        claims = record.claims()
        lines.append(
            f"- {record.category} | {record.scope} | {employer} | "
            f"profile={claims[ClaimDestination.PROFESSIONAL_PROFILE.value]} | "
            f"expertise={claims[ClaimDestination.TECHNICAL_EXPERTISE.value]} | "
            f"employer_claim={claims[ClaimDestination.EMPLOYER_SPECIFIC.value]} | "
            f"independent={claims[ClaimDestination.INDEPENDENT_PROJECT.value]}"
        )
        lines.append(f"  {record.description}")
    lines.extend(["", "## Import parsing warnings", ""])
    if not warnings:
        lines.append("No import warnings are stored.")
    for warning in warnings:
        lines.append(f"- {warning.code}: {warning.message}")
    lines.extend(["", "## Potential employment date discrepancies", ""])
    date_findings = [finding for finding in findings if "date" in finding.code or finding.code == "overlapping_employment"]
    if not date_findings:
        lines.append("No date findings are stored.")
    for finding in date_findings:
        lines.append(f"- {finding.severity} {finding.code}: {finding.message}")
    other_findings = [finding for finding in findings if finding not in date_findings]
    lines.extend(["", "## Other validation findings", ""])
    if not other_findings:
        lines.append("No other validation findings.")
    for finding in other_findings:
        lines.append(f"- {finding.severity} {finding.code}: {finding.message}")
    lines.extend(["", "## Missing optional profile information", ""])
    if not store.list_contacts():
        lines.append("- No contact information was present in the imported resume. None was invented.")
    if not store.list_links():
        lines.append("- No professional profile links were present in the imported resume. None were invented.")
    lines.append("- Achievement bullets were not split into leadership, mentorship, collaboration, or responsibility records.")
    lines.append(
        "- Technology release-date validation is not implemented. The integration point is "
        "`jobfinder.profile.validate.technology_release_date_findings`."
    )
    lines.extend(["", "## Resume version reconciliation", ""])
    lines.extend(render_resume_reconciliation())
    digest = latest[1] if latest else "<source-sha256>"
    lines.extend(
        [
            "",
            "## Commands for candidate approval",
            "",
            "Run these from the `Source` directory. Preview writes nothing.",
            "Do not treat this report as an approval. The authorization text must be supplied by the candidate.",
            "",
            "```powershell",
            "python -m jobfinder.cli profile approve-import --preview",
            "python -m jobfinder.cli profile approve-import --authorize \"I approve the imported master resume records for this source hash\"",
            "python -m jobfinder.cli profile approve-employer --employment EMPLOYMENT_ID --preview",
            "python -m jobfinder.cli profile approve-employer --employment EMPLOYMENT_ID --authorize \"I approve the imported records for this employer and source hash\"",
            "python -m jobfinder.cli profile confirm EXPERIENCE_ID",
            "python -m jobfinder.cli profile reject EXPERIENCE_ID",
            "```",
            "",
            f"The latest imported sha256 is `{digest}`.",
            "Add `--source-sha256` when approving a hash other than the latest import.",
            "An approval of one hash does not approve records imported from a different hash.",
            "Rejected records stay rejected.",
            "",
            "## Questions requiring candidate confirmation",
            "",
            "- Supply the newer master resume if it should replace `Documentation/current-resume.md` as the import source. The current file was not modified.",
            "- Decide whether the local ASEA end date, title punctuation, missing LinkedIn URL, and Episerver name should stay as imported.",
            "- Approve or reject the imported records with the commands above. Report generation did not approve them.",
            "- Confirm whether month-boundary overlaps are concurrent employment or date-line precision.",
            "- GitHub Actions, MCP integration, AI agents, and tool calling remain eligible for profile and technical-expertise claims only. They have no employer.",
            "- Git confirmation does not identify which employers hosted repositories on GitHub.",
            "- On-call confirmation does not include frequency, response time, or service-level metrics.",
            "",
        ]
    )
    return "\n".join(lines)


def _experience_dict(record) -> dict[str, object]:
    payload = record.__dict__.copy()
    payload["technologies"] = [item.__dict__ for item in record.technologies]
    payload["claimEligibility"] = record.claims()
    payload["employerClaimAllowed"] = record.employer_claim_allowed
    return payload
