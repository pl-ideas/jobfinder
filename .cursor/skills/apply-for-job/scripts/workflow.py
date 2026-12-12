"""Local state, naming, and approval gates for one job application."""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

from pdf_resume import PdfValidationError, render_resume_pdf, validate_resume_pdf


class WorkflowError(Exception):
    """A workflow step cannot continue."""


class DuplicateApplicationError(WorkflowError):
    """An existing application already matches this job."""

    def __init__(self, matches: list[dict[str, object]]) -> None:
        self.matches = matches
        super().__init__("An existing application matches this job.")


STATES = (
    "job_retrieved",
    "resume_generated",
    "awaiting_resume_approval",
    "resume_approved",
    "application_in_progress",
    "awaiting_user_input",
    "awaiting_submission_approval",
    "submitted",
    "submission_unverified",
    "blocked",
    "cancelled",
)

_TRANSITIONS: dict[str, set[str]] = {
    "job_retrieved": {"resume_generated", "blocked", "cancelled"},
    "resume_generated": {"awaiting_resume_approval", "blocked", "cancelled"},
    "awaiting_resume_approval": {"blocked", "cancelled"},
    "resume_approved": {"application_in_progress", "blocked", "cancelled"},
    "application_in_progress": {
        "awaiting_user_input",
        "awaiting_submission_approval",
        "blocked",
        "cancelled",
    },
    "awaiting_user_input": {"application_in_progress", "blocked", "cancelled"},
    "awaiting_submission_approval": {"application_in_progress", "blocked", "cancelled"},
    "submitted": set(),
    "submission_unverified": {"blocked", "cancelled"},
    "blocked": set(),
    "cancelled": set(),
}

_FIELD_UPDATES = {
    "employer",
    "job_title",
    "job_requisition_id",
    "application_url",
    "location",
    "employment_type",
    "workplace",
    "compensation",
    "posting_date",
}

_SECRET_KEY = re.compile(r"password|token|cookie|secret|authorization|session", re.IGNORECASE)
_RESERVED_WINDOWS = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
_MASTER_RESUME = Path("Documentation") / "current-resume.md"
_APPROVAL_STATUSES = {"not_requested", "pending", "approved", "invalidated"}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def new_application_id() -> str:
    return secrets.token_hex(4)


def resume_pdf_name(application_id: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{8}", application_id):
        raise WorkflowError("Application id must be eight lowercase hexadecimal characters.")
    return f"phillip-lundquist-{application_id}.pdf"


def validate_job_url(value: str) -> str:
    if value is None or not str(value).strip():
        raise WorkflowError("A job posting URL is required.")
    raw = str(value).strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise WorkflowError("The job URL must use HTTP or HTTPS.")
    if not parsed.netloc or any(char.isspace() for char in parsed.netloc):
        raise WorkflowError("The job URL is not syntactically valid.")
    if parsed.username or parsed.password:
        raise WorkflowError("The job URL must not include credentials.")
    return raw


def canonical_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(validate_job_url(value))
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower() if parsed.hostname else ""
    port = parsed.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = f"{host}:{port}"
    else:
        netloc = host
    path = parsed.path.rstrip("/") or "/"
    return urllib.parse.urlunsplit((scheme, netloc, path, parsed.query, ""))


def normalize_job_name(title: str) -> str:
    if title is None or not str(title).strip():
        raise WorkflowError("A job title is required to name the application folder.")
    text = str(title).casefold()
    text = text.replace("\u2013", " ").replace("\u2014", " ")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-. ")
    if text in {"", ".", ".."} or ".." in text.split("-"):
        raise WorkflowError("The job title cannot be used as a folder name.")
    if "/" in text or "\\" in text or ":" in text:
        raise WorkflowError("The job title cannot be used as a folder name.")
    if text.upper() in _RESERVED_WINDOWS:
        text = f"job-{text}"
    text = text[:60].rstrip("-")
    if not text:
        raise WorkflowError("The job title cannot be used as a folder name.")
    return text


def application_folder_name(title: str, application_id: str) -> str:
    return f"{normalize_job_name(title)}-{application_id}"


def _reject_secret_keys(value: object, path: str = "job-details") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if _SECRET_KEY.search(str(key)):
                raise WorkflowError(f"Refusing to store credential material in {path}.{key}.")
            _reject_secret_keys(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secret_keys(child, f"{path}[{index}]")


def _require_under(root: Path, candidate: Path) -> Path:
    resolved_root = root.resolve()
    resolved = candidate.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise WorkflowError(f"Path escapes {root.name}: {candidate}")
    return resolved


def assert_not_master_resume(path: Path, repo_root: Path) -> None:
    master = (repo_root / _MASTER_RESUME).resolve()
    if path.resolve() == master:
        raise WorkflowError("Documentation/current-resume.md is read-only.")


def write_text(path: Path, text: str, repo_root: Path) -> None:
    assert_not_master_resume(path, repo_root)
    database = (repo_root / "data").resolve()
    resolved = path.resolve()
    if resolved == database or database in resolved.parents:
        raise WorkflowError("The career profile database is not an application artifact.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def next_action(details: dict[str, object]) -> str:
    state = str(details.get("state"))
    actions = {
        "job_retrieved": "Read Documentation/current-resume.md and write the tailored resume.",
        "resume_generated": "Render and validate the PDF, then stop for resume approval.",
        "awaiting_resume_approval": "Stop. Wait for explicit approval of this PDF hash.",
        "resume_approved": "Begin the application. Resume approval is not submission approval.",
        "application_in_progress": "Complete the application, then stop before submission.",
        "awaiting_user_input": "Wait for the user to supply the missing information.",
        "awaiting_submission_approval": "Stop. Wait for a separate authorization to submit.",
        "submitted": "No further action. Do not submit this application again.",
        "submission_unverified": "Stop. Do not retry submission until the user directs a review.",
        "blocked": str(details.get("block_reason") or "Resolve the recorded blocker before continuing."),
        "cancelled": "This application is cancelled.",
    }
    return actions.get(state, "Read job-details.json and continue from its state.")


def new_details(
    *,
    application_id: str,
    job_title: str,
    original_posting_url: str,
    created_at: str | None = None,
) -> dict[str, object]:
    timestamp = created_at or utc_now()
    return {
        "application_id": application_id,
        "employer": None,
        "job_title": job_title,
        "job_requisition_id": None,
        "original_posting_url": validate_job_url(original_posting_url),
        "application_url": None,
        "location": None,
        "employment_type": None,
        "workplace": None,
        "compensation": None,
        "posting_date": None,
        "date_created": timestamp,
        "date_last_updated": timestamp,
        "state": "job_retrieved",
        "blocked_from_state": None,
        "block_reason": None,
        "resume_source_path": "Documentation/current-resume.md",
        "resume_source_sha256": None,
        "generated_resume_path": None,
        "generated_resume_sha256": None,
        "generated_pdf_path": None,
        "generated_pdf_sha256": None,
        "resume_approval_status": "not_requested",
        "resume_approval_timestamp": None,
        "approved_pdf_sha256": None,
        "submission_approval_status": "not_requested",
        "submission_approval_timestamp": None,
        "approved_application_sha256": None,
        "submission_status": "not_submitted",
        "submission_timestamp": None,
        "confirmation_reference": None,
        "confirmation_message": None,
    }


def details_path(application_dir: Path) -> Path:
    return application_dir / "job-details.json"


def load_details(application_dir: Path) -> dict[str, object]:
    path = details_path(application_dir)
    if not path.is_file():
        raise WorkflowError(f"Missing application state: {path}")
    details = json.loads(path.read_text(encoding="utf-8"))
    if details.get("state") not in STATES:
        raise WorkflowError("The application state is not recognized.")
    if details.get("resume_approval_status") not in _APPROVAL_STATUSES:
        raise WorkflowError("The resume approval status is not recognized.")
    return details


def save_details(application_dir: Path, details: dict[str, object]) -> None:
    _reject_secret_keys(details)
    details["date_last_updated"] = utc_now()
    target = details_path(application_dir)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(details, indent=2) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(target)


def _iter_applications(jobs_root: Path) -> list[tuple[Path, dict[str, object]]]:
    if not jobs_root.exists():
        return []
    found: list[tuple[Path, dict[str, object]]] = []
    for child in sorted(jobs_root.iterdir()):
        if child.is_dir() and (child / "job-details.json").is_file():
            found.append((child, load_details(child)))
    return found


def _same_text(left: object, right: object) -> bool:
    if left is None or right is None:
        return False
    return " ".join(str(left).casefold().split()) == " ".join(str(right).casefold().split())


def find_duplicates(
    jobs_root: Path,
    *,
    original_posting_url: str,
    employer: str | None = None,
    job_requisition_id: str | None = None,
    job_title: str | None = None,
) -> list[dict[str, object]]:
    target_url = canonical_url(original_posting_url)
    matches: list[dict[str, object]] = []
    for folder, details in _iter_applications(jobs_root):
        reasons: list[str] = []
        try:
            same_url = canonical_url(str(details.get("original_posting_url"))) == target_url
        except WorkflowError:
            same_url = False
        if same_url:
            reasons.append("posting_url")
        if _same_text(employer, details.get("employer")) and _same_text(
            job_requisition_id, details.get("job_requisition_id")
        ):
            reasons.append("employer_and_requisition")
        if _same_text(employer, details.get("employer")) and _same_text(
            job_title, details.get("job_title")
        ):
            reasons.append("employer_and_title")
        if reasons:
            matches.append(
                {
                    "folder": str(folder),
                    "application_id": details.get("application_id"),
                    "state": details.get("state"),
                    "employer": details.get("employer"),
                    "job_title": details.get("job_title"),
                    "reasons": reasons,
                }
            )
    return matches


def _used_ids(jobs_root: Path) -> set[str]:
    used: set[str] = set()
    for folder, details in _iter_applications(jobs_root):
        used.add(str(details.get("application_id")))
        suffix = folder.name.rsplit("-", 1)[-1]
        if re.fullmatch(r"[0-9a-f]{8}", suffix):
            used.add(suffix)
    return used


def allocate_application_id(jobs_root: Path, slug: str) -> str:
    used = _used_ids(jobs_root)
    for _ in range(12):
        application_id = new_application_id()
        if application_id in used:
            continue
        if (jobs_root / f"{slug}-{application_id}").exists():
            continue
        return application_id
    raise WorkflowError("Could not allocate a unique application folder.")


def init_application(
    jobs_root: Path,
    *,
    job_title: str,
    original_posting_url: str,
    employer: str | None = None,
    job_requisition_id: str | None = None,
    description: str,
    retrieved_on: str,
    authorize_duplicate: bool = False,
    repo_root: Path | None = None,
) -> Path:
    validate_job_url(original_posting_url)
    if description is None or len(description.strip()) < 40:
        raise WorkflowError("The job description is incomplete. No application folder was created.")
    slug = normalize_job_name(job_title)
    matches = find_duplicates(
        jobs_root,
        original_posting_url=original_posting_url,
        employer=employer,
        job_requisition_id=job_requisition_id,
        job_title=job_title,
    )
    if matches and not authorize_duplicate:
        raise DuplicateApplicationError(matches)
    application_id = allocate_application_id(jobs_root, slug)
    folder = jobs_root / application_folder_name(job_title, application_id)
    _require_under(jobs_root, folder)
    folder.mkdir(parents=False, exist_ok=False)
    details = new_details(
        application_id=application_id,
        job_title=job_title.strip(),
        original_posting_url=original_posting_url,
    )
    details["employer"] = employer.strip() if employer else None
    details["job_requisition_id"] = job_requisition_id.strip() if job_requisition_id else None
    if repo_root is not None:
        write_text(
            folder / "job-description.md",
            render_job_description(
                employer=details["employer"],
                position=details["job_title"],
                url=str(details["original_posting_url"]),
                retrieved_on=retrieved_on,
                description=description,
            ),
            repo_root,
        )
    else:
        (folder / "job-description.md").write_text(
            render_job_description(
                employer=details["employer"],
                position=str(details["job_title"]),
                url=str(details["original_posting_url"]),
                retrieved_on=retrieved_on,
                description=description,
            ),
            encoding="utf-8",
            newline="\n",
        )
    save_details(folder, details)
    return folder


def render_job_description(
    *,
    employer: object,
    position: object,
    url: str,
    retrieved_on: str,
    description: str,
) -> str:
    employer_text = employer if isinstance(employer, str) and employer.strip() else "Unknown"
    position_text = position if isinstance(position, str) and position.strip() else "Unknown"
    return (
        "# Job description\n\n"
        f"- Employer: {employer_text}\n"
        f"- Position: {position_text}\n"
        f"- Original job URL: {url}\n"
        f"- Retrieval date: {retrieved_on}\n\n"
        "## Retrieved job description\n\n"
        f"{description.strip()}\n"
    )


def update_fields(application_dir: Path, updates: dict[str, object]) -> dict[str, object]:
    unknown = set(updates) - _FIELD_UPDATES
    if unknown:
        raise WorkflowError(f"Unsupported application fields: {', '.join(sorted(unknown))}")
    details = load_details(application_dir)
    if details["state"] in {"submitted", "cancelled"}:
        raise WorkflowError("This application can no longer be edited.")
    for key, value in updates.items():
        if value is not None and not isinstance(value, str):
            raise WorkflowError(f"{key} must be a string or null.")
        if key == "application_url" and value is not None:
            validate_job_url(str(value))
        details[key] = value.strip() if isinstance(value, str) and value.strip() else None
    _invalidate_submission_if_needed(details)
    save_details(application_dir, details)
    return details


def transition(application_dir: Path, new_state: str) -> dict[str, object]:
    if new_state not in STATES:
        raise WorkflowError(f"Unknown application state: {new_state}")
    if new_state in {"resume_approved", "submitted", "submission_unverified"}:
        raise WorkflowError("That state is set only by its approval or submission command.")
    details = load_details(application_dir)
    current = str(details["state"])
    if new_state == current == "application_in_progress":
        return details
    if new_state not in _TRANSITIONS[current]:
        raise WorkflowError(f"Cannot move from {current} to {new_state}.")
    if new_state == "application_in_progress":
        _require_current_resume_approval(details, application_dir)
        if current == "awaiting_submission_approval":
            _invalidate_submission_if_needed(details)
    if new_state == "blocked":
        raise WorkflowError("Use the block command so the previous state is saved.")
    details["state"] = new_state
    if new_state == "awaiting_submission_approval":
        details["submission_approval_status"] = "pending"
    save_details(application_dir, details)
    return details


def block_application(application_dir: Path, reason: str) -> dict[str, object]:
    if not reason or not reason.strip():
        raise WorkflowError("A blocked application needs a reason.")
    details = load_details(application_dir)
    current = str(details["state"])
    if current in {"submitted", "cancelled"}:
        raise WorkflowError(f"Cannot block an application in {current}.")
    if current != "blocked":
        details["blocked_from_state"] = current
    details["state"] = "blocked"
    details["block_reason"] = reason.strip()
    save_details(application_dir, details)
    return details


def resume_blocked(application_dir: Path) -> dict[str, object]:
    details = load_details(application_dir)
    if details["state"] != "blocked":
        raise WorkflowError("Only a blocked application can be resumed this way.")
    previous = details.get("blocked_from_state")
    if previous not in STATES or previous in {"blocked", "submitted", "cancelled"}:
        raise WorkflowError("The blocked application has no resumable state.")
    details["state"] = previous
    details["blocked_from_state"] = None
    details["block_reason"] = None
    save_details(application_dir, details)
    return details


def record_source_resume(application_dir: Path, repo_root: Path) -> dict[str, object]:
    path = (repo_root / _MASTER_RESUME).resolve()
    if not path.is_file():
        raise WorkflowError("Documentation/current-resume.md does not exist or cannot be read.")
    before = path.read_bytes()
    text = before.decode("utf-8")
    if len(text.strip()) < 200:
        raise WorkflowError("Documentation/current-resume.md does not contain enough information.")
    if path.read_bytes() != before:
        raise WorkflowError("The default resume changed while it was being read.")
    details = load_details(application_dir)
    details["resume_source_path"] = "Documentation/current-resume.md"
    details["resume_source_sha256"] = sha256_bytes(before)
    save_details(application_dir, details)
    if path.read_bytes() != before:
        raise WorkflowError("The default resume was modified.")
    return details


def mark_resume_generated(application_dir: Path, repo_root: Path) -> dict[str, object]:
    details = load_details(application_dir)
    resume_path = _require_under(application_dir, application_dir / "resume.md")
    if not resume_path.is_file():
        raise WorkflowError("resume.md has not been written.")
    assert_not_master_resume(resume_path, repo_root)
    if details["state"] == "job_retrieved":
        details["state"] = "resume_generated"
    elif details["state"] not in {
        "resume_generated",
        "awaiting_resume_approval",
        "resume_approved",
        "application_in_progress",
        "awaiting_user_input",
        "awaiting_submission_approval",
    }:
        raise WorkflowError(f"Cannot update the resume from {details['state']}.")
    resume_hash = sha256_file(resume_path)
    changed = details.get("generated_resume_sha256") not in {None, resume_hash}
    details["generated_resume_path"] = "resume.md"
    details["generated_resume_sha256"] = resume_hash
    if changed:
        _invalidate_resume_approval(details)
        if details.get("resume_approval_status") == "invalidated":
            details["state"] = "awaiting_resume_approval"
    save_details(application_dir, details)
    return details


def render_application_pdf(application_dir: Path, repo_root: Path) -> dict[str, object]:
    details = load_details(application_dir)
    if details["state"] in {"submitted", "submission_unverified", "cancelled", "blocked"}:
        raise WorkflowError(f"Cannot render a resume PDF from {details['state']}.")
    resume_path = application_dir / "resume.md"
    if not resume_path.is_file():
        raise WorkflowError("resume.md has not been written.")
    markdown = resume_path.read_text(encoding="utf-8")
    try:
        pdf_bytes = render_resume_pdf(markdown)
        validate_resume_pdf(pdf_bytes, markdown)
    except PdfValidationError as exc:
        raise WorkflowError(f"PDF validation failed: {exc}") from exc
    pdf_name = resume_pdf_name(str(details["application_id"]))
    pdf_path = _require_under(application_dir, application_dir / pdf_name)
    assert_not_master_resume(pdf_path, repo_root)
    pdf_path.write_bytes(pdf_bytes)
    digest = sha256_bytes(pdf_bytes)
    details["generated_resume_path"] = "resume.md"
    details["generated_resume_sha256"] = sha256_file(resume_path)
    details["generated_pdf_path"] = pdf_name
    details["generated_pdf_sha256"] = digest
    if details.get("approved_pdf_sha256") and details.get("approved_pdf_sha256") != digest:
        _invalidate_resume_approval(details)
    elif details.get("resume_approval_status") != "approved":
        details["resume_approval_status"] = "pending"
        details["resume_approval_timestamp"] = None
    if details["state"] in {"resume_generated", "job_retrieved", "awaiting_resume_approval"}:
        details["state"] = "awaiting_resume_approval"
    elif details.get("resume_approval_status") != "approved":
        details["state"] = "awaiting_resume_approval"
    save_details(application_dir, details)
    return details


def approve_resume(application_dir: Path, confirmation: str) -> dict[str, object]:
    if confirmation is None or len(confirmation.strip()) < 8:
        raise WorkflowError("Resume approval requires an explicit confirmation.")
    details = load_details(application_dir)
    if details["state"] != "awaiting_resume_approval":
        raise WorkflowError("Resume approval is only accepted while awaiting resume approval.")
    pdf_hash = details.get("generated_pdf_sha256")
    pdf_name = details.get("generated_pdf_path")
    if not isinstance(pdf_hash, str) or not isinstance(pdf_name, str):
        raise WorkflowError("There is no validated PDF to approve.")
    current_hash = sha256_file(application_dir / pdf_name)
    if current_hash != pdf_hash or resume_pdf_name(str(details["application_id"])) != pdf_name:
        raise WorkflowError("The PDF on disk does not match the recorded resume.")
    details["resume_approval_status"] = "approved"
    details["resume_approval_timestamp"] = utc_now()
    details["approved_pdf_sha256"] = pdf_hash
    details["state"] = "resume_approved"
    save_details(application_dir, details)
    return details


def approve_submission(application_dir: Path, confirmation: str) -> dict[str, object]:
    if confirmation is None or len(confirmation.strip()) < 8:
        raise WorkflowError("Submission approval requires an explicit confirmation.")
    details = load_details(application_dir)
    if details["state"] != "awaiting_submission_approval":
        raise WorkflowError("Submission approval is only accepted before submission.")
    _require_current_resume_approval(details, application_dir)
    application = application_dir / "application.md"
    if not application.is_file():
        raise WorkflowError("application.md has not been written.")
    details["submission_approval_status"] = "approved"
    details["submission_approval_timestamp"] = utc_now()
    details["approved_application_sha256"] = sha256_file(application)
    save_details(application_dir, details)
    return details


def record_submission(
    application_dir: Path,
    *,
    verified: bool,
    confirmation_reference: str | None = None,
    confirmation_message: str | None = None,
) -> dict[str, object]:
    details = load_details(application_dir)
    if details["state"] != "awaiting_submission_approval":
        raise WorkflowError("Submission can be recorded only from awaiting submission approval.")
    if details.get("submission_approval_status") != "approved":
        raise WorkflowError("Submission approval is missing.")
    _require_current_resume_approval(details, application_dir)
    application = application_dir / "application.md"
    if sha256_file(application) != details.get("approved_application_sha256"):
        _invalidate_submission_if_needed(details)
        details["state"] = "awaiting_submission_approval"
        save_details(application_dir, details)
        raise WorkflowError("Application contents changed after submission approval.")
    details["submission_timestamp"] = utc_now()
    if verified:
        if not confirmation_message or not confirmation_message.strip():
            raise WorkflowError("A confirmed submission needs the confirmation message.")
        details["state"] = "submitted"
        details["submission_status"] = "submitted"
        details["confirmation_message"] = confirmation_message.strip()
        details["confirmation_reference"] = (
            confirmation_reference.strip() if confirmation_reference and confirmation_reference.strip() else None
        )
    else:
        details["state"] = "submission_unverified"
        details["submission_status"] = "unverified"
        details["confirmation_message"] = None
        details["confirmation_reference"] = None
    save_details(application_dir, details)
    return details


def note_application_changed(application_dir: Path) -> dict[str, object]:
    details = load_details(application_dir)
    if details["state"] in {"submitted", "submission_unverified", "cancelled"}:
        raise WorkflowError("Submitted application records are not rewritten automatically.")
    _invalidate_submission_if_needed(details)
    if details["state"] == "awaiting_submission_approval":
        details["submission_approval_status"] = "pending"
    save_details(application_dir, details)
    return details


def _invalidate_resume_approval(details: dict[str, object]) -> None:
    if details.get("resume_approval_status") in {"approved", "pending"} or details.get("approved_pdf_sha256"):
        if details.get("resume_approval_status") == "approved" or details.get("approved_pdf_sha256"):
            details["resume_approval_status"] = "invalidated"
        details["resume_approval_timestamp"] = None
        _invalidate_submission_if_needed(details)


def _invalidate_submission_if_needed(details: dict[str, object]) -> None:
    if details.get("submission_approval_status") == "approved":
        details["submission_approval_status"] = "invalidated"
        details["submission_approval_timestamp"] = None


def _require_current_resume_approval(details: dict[str, object], application_dir: Path) -> None:
    if details.get("resume_approval_status") != "approved":
        raise WorkflowError("The resume is not approved.")
    pdf_name = details.get("generated_pdf_path")
    approved = details.get("approved_pdf_sha256")
    current = details.get("generated_pdf_sha256")
    if not isinstance(pdf_name, str) or not isinstance(approved, str) or approved != current:
        raise WorkflowError("The approved PDF hash does not match the current PDF.")
    if sha256_file(application_dir / pdf_name) != approved:
        raise WorkflowError("The PDF on disk does not match the approved resume.")
