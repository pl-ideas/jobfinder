"""Command line for the apply-for-job skill. It does not contact employers."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import workflow
from workflow import DuplicateApplicationError, WorkflowError


def repo_root() -> Path:
    return Path(__file__).resolve().parents[4]


def _emit(payload: object) -> None:
    json.dump(payload, sys.stdout, indent=2)
    sys.stdout.write("\n")


def _details_payload(folder: Path, details: dict[str, object]) -> dict[str, object]:
    return {
        "folder": str(folder),
        "application_id": details.get("application_id"),
        "state": details.get("state"),
        "next_action": workflow.next_action(details),
        "resume_approval_status": details.get("resume_approval_status"),
        "approved_pdf_sha256": details.get("approved_pdf_sha256"),
        "generated_pdf_sha256": details.get("generated_pdf_sha256"),
        "submission_approval_status": details.get("submission_approval_status"),
        "submission_status": details.get("submission_status"),
    }


def _application_dir(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = repo_root() / path
    return path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="apply_for_job")
    sub = parser.add_subparsers(dest="command", required=True)

    validate = sub.add_parser("validate-url")
    validate.add_argument("url")

    title = sub.add_parser("normalize-title")
    title.add_argument("--title", required=True)

    digest = sub.add_parser("hash-file")
    digest.add_argument("path")

    duplicates = sub.add_parser("find-duplicates")
    duplicates.add_argument("--url", required=True)
    duplicates.add_argument("--employer")
    duplicates.add_argument("--requisition")
    duplicates.add_argument("--title")
    duplicates.add_argument("--jobs-root", default="Jobs Applied")

    init = sub.add_parser("init")
    init.add_argument("--title", required=True)
    init.add_argument("--url", required=True)
    init.add_argument("--employer")
    init.add_argument("--requisition")
    init.add_argument("--description-file", required=True)
    init.add_argument("--retrieved-on", required=True)
    init.add_argument("--authorize-duplicate", action="store_true")
    init.add_argument("--jobs-root", default="Jobs Applied")

    fields = sub.add_parser("update-fields")
    fields.add_argument("--application", required=True)
    fields.add_argument("--json", required=True, dest="fields_json")

    move = sub.add_parser("transition")
    move.add_argument("--application", required=True)
    move.add_argument("--state", required=True)

    block = sub.add_parser("block")
    block.add_argument("--application", required=True)
    block.add_argument("--reason", required=True)

    resume = sub.add_parser("resume-blocked")
    resume.add_argument("--application", required=True)

    source = sub.add_parser("record-source-resume")
    source.add_argument("--application", required=True)

    generated = sub.add_parser("mark-resume-generated")
    generated.add_argument("--application", required=True)

    render = sub.add_parser("render-pdf")
    render.add_argument("--application", required=True)

    approve = sub.add_parser("approve-resume")
    approve.add_argument("--application", required=True)
    approve.add_argument("--confirm", required=True)

    submission = sub.add_parser("approve-submission")
    submission.add_argument("--application", required=True)
    submission.add_argument("--confirm", required=True)

    recorded = sub.add_parser("record-submission")
    recorded.add_argument("--application", required=True)
    recorded.add_argument("--verified", action="store_true")
    recorded.add_argument("--unverified", action="store_true")
    recorded.add_argument("--reference")
    recorded.add_argument("--message")

    changed = sub.add_parser("note-application-changed")
    changed.add_argument("--application", required=True)

    status = sub.add_parser("status")
    status.add_argument("--application", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    root = repo_root()
    try:
        if args.command == "validate-url":
            _emit({"url": workflow.validate_job_url(args.url), "canonical_url": workflow.canonical_url(args.url)})
        elif args.command == "normalize-title":
            slug = workflow.normalize_job_name(args.title)
            _emit({"job_name": slug})
        elif args.command == "hash-file":
            path = Path(args.path)
            if not path.is_absolute():
                path = root / path
            _emit({"path": str(path), "sha256": workflow.sha256_file(path)})
        elif args.command == "find-duplicates":
            jobs = root / args.jobs_root if not Path(args.jobs_root).is_absolute() else Path(args.jobs_root)
            _emit(
                {
                    "matches": workflow.find_duplicates(
                        jobs,
                        original_posting_url=args.url,
                        employer=args.employer,
                        job_requisition_id=args.requisition,
                        job_title=args.title,
                    )
                }
            )
        elif args.command == "init":
            jobs = root / args.jobs_root if not Path(args.jobs_root).is_absolute() else Path(args.jobs_root)
            description_path = Path(args.description_file)
            if not description_path.is_absolute():
                description_path = root / description_path
            description = description_path.read_text(encoding="utf-8")
            folder = workflow.init_application(
                jobs,
                job_title=args.title,
                original_posting_url=args.url,
                employer=args.employer,
                job_requisition_id=args.requisition,
                description=description,
                retrieved_on=args.retrieved_on,
                authorize_duplicate=args.authorize_duplicate,
                repo_root=root,
            )
            _emit(_details_payload(folder, workflow.load_details(folder)))
        elif args.command == "update-fields":
            folder = _application_dir(args.application)
            details = workflow.update_fields(folder, json.loads(args.fields_json))
            _emit(_details_payload(folder, details))
        elif args.command == "transition":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.transition(folder, args.state)))
        elif args.command == "block":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.block_application(folder, args.reason)))
        elif args.command == "resume-blocked":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.resume_blocked(folder)))
        elif args.command == "record-source-resume":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.record_source_resume(folder, root)))
        elif args.command == "mark-resume-generated":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.mark_resume_generated(folder, root)))
        elif args.command == "render-pdf":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.render_application_pdf(folder, root)))
        elif args.command == "approve-resume":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.approve_resume(folder, args.confirm)))
        elif args.command == "approve-submission":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.approve_submission(folder, args.confirm)))
        elif args.command == "record-submission":
            if args.verified == args.unverified:
                raise WorkflowError("Choose exactly one of --verified or --unverified.")
            folder = _application_dir(args.application)
            _emit(
                _details_payload(
                    folder,
                    workflow.record_submission(
                        folder,
                        verified=args.verified,
                        confirmation_reference=args.reference,
                        confirmation_message=args.message,
                    ),
                )
            )
        elif args.command == "note-application-changed":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.note_application_changed(folder)))
        elif args.command == "status":
            folder = _application_dir(args.application)
            _emit(_details_payload(folder, workflow.load_details(folder)))
        else:
            raise WorkflowError(f"Unknown command: {args.command}")
    except DuplicateApplicationError as exc:
        _emit({"error": str(exc), "matches": exc.matches})
        return 3
    except (WorkflowError, OSError, json.JSONDecodeError) as exc:
        _emit({"error": str(exc)})
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
