from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from jobfinder.daily_storage import default_project_root


DOCUMENT_SUFFIXES = {".md", ".txt", ".docx", ".pdf", ".rtf", ".doc"}
SKIP_DIRECTORIES = {".git", "data", "__pycache__", ".venv", "node_modules", ".cursor", "Jobs Applied"}


@dataclass(frozen=True)
class ResumeFileInventory:
    path: str
    size_bytes: int
    modified_at: str
    git_history: tuple[str, ...]
    employment_headings: int | None
    contains_linkedin_profile: bool
    contains_full_stack_hyphen: bool
    contains_optimizely: bool
    asea_date_line: str | None


def inventory_resumes(root: Path | None = None) -> list[ResumeFileInventory]:
    """Find resume-like files inside this repository. This does not read other directories."""

    project_root = root or default_project_root()
    found: list[ResumeFileInventory] = []
    for path in _candidate_files(project_root):
        text = path.read_text(encoding="utf-8", errors="replace")
        stat = path.stat()
        found.append(
            ResumeFileInventory(
                path=path.relative_to(project_root).as_posix(),
                size_bytes=stat.st_size,
                modified_at=datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
                git_history=tuple(_git_history(project_root, path)),
                employment_headings=_employment_heading_count(text),
                contains_linkedin_profile=bool(re.search(r"linkedin\.com/in/", text, re.I)),
                contains_full_stack_hyphen="Full-Stack" in text or "full-stack" in text,
                contains_optimizely="Optimizely" in text or "optimizely" in text,
                asea_date_line=_asea_date_line(text),
            )
        )
    return found


def render_resume_reconciliation(root: Path | None = None) -> list[str]:
    files = inventory_resumes(root)
    lines = [
        "The repository was searched for resume file names and markdown employment sections.",
        "Directories outside the repository were not searched.",
        "The ChatGPT master resume described in review is not present as a local file.",
        "It must be supplied by the candidate before either version can be treated as authoritative.",
        "The discrepancy table was not used to reconstruct that resume.",
        "",
    ]
    if not files:
        lines.append("No resume files were found.")
        return lines
    for item in files:
        lines.append(f"### {item.path}")
        lines.append("")
        lines.append(f"- Size: {item.size_bytes} bytes")
        lines.append(f"- File modification time: {item.modified_at}")
        lines.append(f"- Employment headings: {item.employment_headings if item.employment_headings is not None else 'not a parsed employment section'}")
        lines.append(f"- LinkedIn profile URL present: {'yes' if item.contains_linkedin_profile else 'no'}")
        lines.append(f"- Hyphenated Full-Stack title present: {'yes' if item.contains_full_stack_hyphen else 'no'}")
        lines.append(f"- Optimizely employer wording present: {'yes' if item.contains_optimizely else 'no'}")
        lines.append(f"- ASEA date line: {item.asea_date_line or 'not found'}")
        if item.git_history:
            lines.append("- Git history:")
            lines.extend(f"  - {entry}" for entry in item.git_history)
        else:
            lines.append("- Git history: none recorded for this path.")
        lines.append("")
    lines.extend(
        [
            "Reported external differences, unverified because the other resume is not in the repository:",
            "",
            "- ASEA end date: the local file contains the date line shown above. A September 2026 end date was reported from the unavailable resume.",
            "- Title punctuation: the local file uses `Senior Full Stack Developer` where that title appears. `Senior Full-Stack Developer` was reported from the unavailable resume.",
            "- LinkedIn: the local file has no LinkedIn profile URL. A LinkedIn profile was reported as present in the unavailable resume.",
            "- Episerver name: the local file uses `EPISERVER` and does not contain Optimizely. `Episerver (Now Optimizely)` was reported from the unavailable resume.",
            "",
            "Neither version is marked correct. The local file remains unchanged.",
            "`Documentation/current-skills.md` is a skill inventory used by discovery. It is not a second resume.",
        ]
    )
    return lines


def _candidate_files(root: Path) -> list[Path]:
    matches: list[Path] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRECTORIES for part in path.relative_to(root).parts):
            continue
        name = path.name.lower()
        if path.suffix.lower() not in DOCUMENT_SUFFIXES:
            continue
        if "resume" not in name and "curriculum" not in name:
            continue
        matches.append(path)
    return sorted(matches)


def _employment_heading_count(text: str) -> int | None:
    lines = text.splitlines()
    start = next((index for index, line in enumerate(lines) if line.strip() == "# Professional Experience"), None)
    if start is None:
        return None
    count = 0
    for line in lines[start + 1 :]:
        if line.startswith("# "):
            break
        if line.startswith("## "):
            count += 1
    return count


def _asea_date_line(text: str) -> str | None:
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() == "## ASEA":
            for follower in lines[index + 1 : index + 6]:
                if "202" in follower and "–" in follower:
                    return follower.strip()
    return None


def _git_history(root: Path, path: Path) -> list[str]:
    relative = path.relative_to(root).as_posix()
    try:
        completed = subprocess.run(
            ["git", "log", "--follow", "--date=iso", "--format=%H %ad %s", "--", relative],
            cwd=root,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return []
    if completed.returncode != 0:
        return []
    return [line for line in completed.stdout.splitlines() if line.strip()]
