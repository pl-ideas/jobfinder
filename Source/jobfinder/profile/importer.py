from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from jobfinder.profile.dates import parse_date_line
from jobfinder.profile.models import (
    EmploymentRecord,
    EvidenceSource,
    ExperienceCategory,
    ExperienceRecord,
    ExperienceScope,
    IdentityRecord,
    ParseWarning,
    TechnologyLink,
    VerificationStatus,
)
from jobfinder.profile.store import ProfileStore, master_resume_path
from jobfinder.profile.technologies import competency_technology, find_technologies


@dataclass
class ParsedResume:
    identity: IdentityRecord | None
    employment: list[EmploymentRecord] = field(default_factory=list)
    experience: list[ExperienceRecord] = field(default_factory=list)
    warnings: list[ParseWarning] = field(default_factory=list)
    source_sha256: str = ""


def read_master_resume(path: Path | None = None) -> tuple[Path, str, str]:
    resume_path = path or master_resume_path()
    data = resume_path.read_bytes()
    return resume_path, data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def import_master_resume(store: ProfileStore, path: Path | None = None) -> dict[str, int]:
    """Read the master resume and upsert profile rows. This function does not write the resume file."""

    resume_path, text, digest = read_master_resume(path)
    parsed = parse_master_resume(text, _display_source(resume_path))
    counts = store.replace_import(
        source_path=_display_source(resume_path),
        source_sha256=digest,
        identity=parsed.identity,
        employment=parsed.employment,
        experience=parsed.experience,
        warnings=parsed.warnings,
    )
    counts["warnings"] = len(parsed.warnings)
    counts["source_sha256"] = digest
    return counts


def parse_master_resume(text: str, source_name: str) -> ParsedResume:
    lines = text.splitlines()
    headings = [(index, len(match.group(1)), match.group(2).strip()) for index, line in enumerate(lines) if (match := re.match(r"^(#{1,2})\s+(.+?)\s*$", line))]
    result = ParsedResume(identity=None, source_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest())
    if not headings:
        result.warnings.append(ParseWarning("no_headings", "The resume has no markdown headings and was not imported."))
        return result

    name_index, name_level, name = headings[0]
    if name_level != 1:
        result.warnings.append(ParseWarning("missing_name", "The first heading is not a level-1 name heading."))
    second_heading = headings[1][0] if len(headings) > 1 else len(lines)
    headline_lines = [lines[index].strip() for index in range(name_index + 1, second_heading) if lines[index].strip()]
    headline = headline_lines[0] if headline_lines else ""
    if not headline:
        result.warnings.append(ParseWarning("missing_headline", "No professional headline was found under the name."))

    summary = _section_body(lines, headings, "Executive Summary", len(lines))
    if summary is None:
        result.warnings.append(ParseWarning("missing_summary", "The Executive Summary section was not found."))
        summary_text = ""
        summary_ref = f"{source_name}:missing-summary"
    else:
        summary_text, summary_start = summary
        summary_ref = f"{source_name}:{summary_start + 1}"

    result.identity = IdentityRecord(
        id=str(uuid.uuid4()),
        person_name=name,
        headline=headline,
        summary=summary_text.strip(),
        verification_status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
        evidence_source=EvidenceSource.MASTER_RESUME.value,
        source_ref=f"{source_name}:{name_index + 1}",
        source_text=summary_text.strip(),
        protected=False,
        import_key="identity:master-resume",
    )
    result.warnings.append(
        ParseWarning(
            "missing_contact",
            "The master resume does not contain contact information. None was invented.",
            result.identity.source_ref,
        )
    )
    result.warnings.append(
        ParseWarning(
            "missing_profile_links",
            "The master resume does not contain professional profile links. None were invented.",
            result.identity.source_ref,
        )
    )

    competencies = _section_span(headings, "Core Competencies", len(lines))
    if competencies is None:
        result.warnings.append(ParseWarning("missing_competencies", "The Core Competencies section was not found."))
    else:
        result.experience.extend(_parse_competencies(lines, headings, competencies, source_name))

    experience = _section_span(headings, "Professional Experience", len(lines))
    if experience is None:
        result.warnings.append(ParseWarning("missing_experience", "The Professional Experience section was not found."))
    else:
        employment, bullets, warnings = _parse_employment(lines, headings, experience, source_name)
        result.employment.extend(employment)
        result.experience.extend(bullets)
        result.warnings.extend(warnings)

    known = {"executive summary", "core competencies", "professional experience"}
    for index, level, title in headings:
        if level == 1 and title.casefold() not in known and index != name_index:
            body = _body_until_next_heading(lines, headings, index)
            result.warnings.append(
                ParseWarning(
                    "unparsed_section",
                    f"Section '{title}' was not mapped to profile records. Source text follows: {body.strip()}",
                    f"{source_name}:{index + 1}",
                )
            )
    return result


def _parse_competencies(
    lines: list[str],
    headings: list[tuple[int, int, str]],
    span: tuple[int, int],
    source_name: str,
) -> list[ExperienceRecord]:
    records: list[ExperienceRecord] = []
    start, end = span
    group = "Core Competencies"
    for index in range(start + 1, end):
        level_match = re.match(r"^(#{1,2})\s+(.+?)\s*$", lines[index])
        if level_match and len(level_match.group(1)) == 2:
            group = level_match.group(2).strip()
            continue
        bullet = _bullet_text(lines[index])
        if bullet is None:
            continue
        phrase = competency_technology(bullet)
        technologies = ()
        if phrase is not None:
            technologies = (TechnologyLink(phrase.name, phrase.version_text, bullet),)
        records.append(
            ExperienceRecord(
                id=str(uuid.uuid4()),
                scope=ExperienceScope.CAREER_WIDE.value,
                category=ExperienceCategory.SKILL.value,
                description=bullet,
                employment_id=None,
                verification_status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
                evidence_source=EvidenceSource.MASTER_RESUME.value,
                source_ref=f"{source_name}:{index + 1}",
                source_text=lines[index],
                date_start=None,
                date_end=None,
                date_text=None,
                notes=f"Competency group: {group}. This skill is not an employer-specific claim.",
                protected=False,
                import_key=f"skill:{_key(group)}:{_key(bullet)}",
                technologies=technologies,
            )
        )
    return records


def _parse_employment(
    lines: list[str],
    headings: list[tuple[int, int, str]],
    span: tuple[int, int],
    source_name: str,
) -> tuple[list[EmploymentRecord], list[ExperienceRecord], list[ParseWarning]]:
    employment_rows: list[EmploymentRecord] = []
    experience_rows: list[ExperienceRecord] = []
    warnings: list[ParseWarning] = []
    start, end = span
    employer_headings = [
        (index, title)
        for index, level, title in headings
        if start < index < end and level == 2
    ]
    for position, (index, employer_name) in enumerate(employer_headings):
        next_index = employer_headings[position + 1][0] if position + 1 < len(employer_headings) else end
        section_lines = lines[index:next_index]
        source_text = "\n".join(section_lines).strip()
        title = ""
        date_text = ""
        parsed_dates = None
        for offset, raw_line in enumerate(section_lines[1:], start=1):
            if not raw_line.strip() or raw_line.startswith("#"):
                continue
            if _bullet_text(raw_line) is not None:
                break
            if parsed_dates is None and (parse_date_line(raw_line).parsed or _looks_like_date_attempt(raw_line)):
                date_text = raw_line.strip()
                parsed_dates = parse_date_line(raw_line)
                continue
            if not title:
                title = raw_line.strip()
                continue
            warnings.append(
                ParseWarning(
                    "unparsed_role_prose",
                    f"Non-bullet prose under {employer_name} was kept in the employment source text and was not turned into an experience record: {raw_line.strip()}",
                    f"{source_name}:{index + offset + 1}",
                )
            )
        source_ref = f"{source_name}:{index + 1}"
        if not employer_name.strip():
            warnings.append(ParseWarning("missing_employer", "An employment heading was empty and was not stored.", source_ref))
            continue
        if not title:
            warnings.append(
                ParseWarning(
                    "missing_title",
                    "No job title was found for "
                    f"{employer_name}. The employment record was not stored. Source text follows: {source_text}",
                    source_ref,
                )
            )
            continue
        if parsed_dates is None:
            warnings.append(
                ParseWarning(
                    "missing_dates",
                    f"No employment dates were found for {employer_name}. The record was stored without invented dates.",
                    source_ref,
                )
            )
            start_date = None
            end_date = None
            date_text = ""
        elif not parsed_dates.parsed:
            warnings.append(
                ParseWarning(
                    "unparsed_dates",
                    f"Employment dates for {employer_name} could not be parsed: {date_text}",
                    source_ref,
                )
            )
            start_date = None
            end_date = None
        else:
            start_date = parsed_dates.start_date
            end_date = parsed_dates.end_date
            if parsed_dates.open_ended:
                warnings.append(
                    ParseWarning(
                        "open_ended_dates",
                        f"{employer_name} has an open-ended date line. No end date was invented.",
                        source_ref,
                    )
                )
        employment = EmploymentRecord(
            id=str(uuid.uuid4()),
            employer_name=employer_name.strip(),
            job_title=title,
            start_date=start_date,
            end_date=end_date,
            date_precision="month",
            date_text=date_text,
            verification_status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
            evidence_source=EvidenceSource.MASTER_RESUME.value,
            source_ref=source_ref,
            source_text=source_text,
            protected=False,
            import_key=(
                "employment:"
                f"{_key(employer_name)}|{_key(title)}|{start_date or 'unknown'}|{end_date or 'open'}"
            ),
        )
        employment_rows.append(employment)
        for line_number, raw_line in enumerate(lines[index:next_index], start=index + 1):
            bullet = _bullet_text(raw_line)
            if bullet is None:
                continue
            technologies = tuple(
                TechnologyLink(phrase.name, phrase.version_text, phrase.name if phrase.version_text is None else f"{phrase.name} {phrase.version_text}")
                for phrase in find_technologies(bullet)
            )
            experience_rows.append(
                ExperienceRecord(
                    id=str(uuid.uuid4()),
                    scope=ExperienceScope.EMPLOYMENT.value,
                    category=ExperienceCategory.ACHIEVEMENT.value,
                    description=bullet,
                    employment_id=None,
                    employment_import_key=employment.import_key,
                    verification_status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
                    evidence_source=EvidenceSource.MASTER_RESUME.value,
                    source_ref=f"{source_name}:{line_number}",
                    source_text=raw_line,
                    date_start=None,
                    date_end=None,
                    date_text=None,
                    notes=(
                        "Stored as an achievement bullet from the master resume. "
                        "It was not split into leadership, mentorship, collaboration, or responsibility records."
                    ),
                    protected=False,
                    import_key=f"{employment.import_key}:bullet:{hashlib.sha256(raw_line.encode('utf-8')).hexdigest()}",
                    technologies=technologies,
                )
            )
            if re.search(r"\$\s*\d|\d+(?:\.\d+)?\s*%", bullet):
                experience_rows.append(
                    ExperienceRecord(
                        id=str(uuid.uuid4()),
                        scope=ExperienceScope.EMPLOYMENT.value,
                        category=ExperienceCategory.METRIC.value,
                        description=bullet,
                        employment_id=None,
                        employment_import_key=employment.import_key,
                        verification_status=VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
                        evidence_source=EvidenceSource.MASTER_RESUME.value,
                        source_ref=f"{source_name}:{line_number}",
                        source_text=raw_line,
                        date_start=None,
                        date_end=None,
                        date_text=None,
                        notes="The measurable phrase is kept in the original sentence. The number was not rewritten.",
                        protected=False,
                        import_key=f"{employment.import_key}:metric:{hashlib.sha256(raw_line.encode('utf-8')).hexdigest()}",
                        technologies=(),
                    )
                )
    return employment_rows, experience_rows, warnings


def _section_body(
    lines: list[str],
    headings: list[tuple[int, int, str]],
    title: str,
    line_count: int,
) -> tuple[str, int] | None:
    span = _section_span(headings, title, line_count)
    if span is None:
        return None
    start, end = span
    body = "\n".join(lines[start + 1 : end]).strip()
    return body, start


def _section_span(
    headings: list[tuple[int, int, str]],
    title: str,
    line_count: int,
) -> tuple[int, int] | None:
    for position, (index, level, heading) in enumerate(headings):
        if level == 1 and heading.casefold() == title.casefold():
            for later_index, later_level, _later_title in headings[position + 1 :]:
                if later_level == 1:
                    return index, later_index
            return index, line_count
    return None


def _body_until_next_heading(lines: list[str], headings: list[tuple[int, int, str]], heading_index: int) -> str:
    end = len(lines)
    for index, _level, _title in headings:
        if index > heading_index:
            end = index
            break
    return "\n".join(lines[heading_index:end])


def _bullet_text(line: str) -> str | None:
    stripped = line.strip()
    if stripped.startswith("* "):
        return stripped[2:].strip()
    return None


def _looks_like_date_attempt(line: str) -> bool:
    return bool(re.search(r"\b(?:19|20)\d{2}\b", line)) and bool(re.search(r"[–—-]", line))


def _key(value: str) -> str:
    return " ".join(value.casefold().split())


def _display_source(path: Path) -> str:
    try:
        relative = path.resolve().relative_to(master_resume_path().resolve().parents[1])
        return relative.as_posix()
    except ValueError:
        return path.name
