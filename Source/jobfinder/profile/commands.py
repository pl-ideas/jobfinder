from __future__ import annotations

import argparse
from pathlib import Path

from jobfinder.profile.importer import import_master_resume
from jobfinder.profile.report import export_profile, write_review_report
from jobfinder.profile.store import ProfileError, ProfileStore, default_profile_db_path
from jobfinder.profile.supplements import apply_candidate_supplements
from jobfinder.profile.validate import error_findings, validate_profile


def register_profile_commands(subparsers: argparse._SubParsersAction) -> None:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", type=Path, help="Resume-intelligence SQLite path. Defaults to data/jobfinder.sqlite3.")
    profile = subparsers.add_parser("profile", help="Manage the private structured career profile.")
    commands = profile.add_subparsers(dest="profile_command", required=True)

    commands.add_parser("init", parents=[common], help="Create the career profile database if it does not exist.")
    import_resume = commands.add_parser(
        "import-resume",
        parents=[common],
        help="Import Documentation/current-resume.md without modifying it.",
    )
    import_resume.add_argument("--resume", type=Path, help="Resume markdown to read. Defaults to the master resume.")
    commands.add_parser(
        "apply-supplements",
        parents=[common],
        help="Record candidate-confirmed supplemental experience. Does not infer employers for unresolved items.",
    )
    commands.add_parser("show", parents=[common], help="Print identity and profile counts.")
    commands.add_parser("list-employment", parents=[common], help="List employment records.")
    commands.add_parser("list-experience", parents=[common], help="List experience records.")
    commands.add_parser("list-skills", parents=[common], help="List career-wide skills.")
    commands.add_parser("list-unresolved", parents=[common], help="List imported records that still await candidate verification.")
    commands.add_parser(
        "list-unresolved-scope",
        parents=[common],
        help="List candidate-confirmed records whose employer or project scope is unresolved.",
    )
    confirm = commands.add_parser("confirm", parents=[common], help="Mark one experience record as candidate-confirmed.")
    confirm.add_argument("experience_id")
    reject = commands.add_parser("reject", parents=[common], help="Mark one experience record as rejected.")
    reject.add_argument("experience_id")
    associate = commands.add_parser(
        "associate",
        parents=[common],
        help="Associate unresolved experience with an employer. This command is the candidate's explicit approval.",
    )
    associate.add_argument("experience_id")
    associate.add_argument("--employment", required=True, dest="employment_id")
    export = commands.add_parser("export", parents=[common], help="Write a JSON profile export under data/ unless --output is set.")
    export.add_argument("--output", type=Path)
    report = commands.add_parser("report", parents=[common], help="Write the private career profile review report.")
    report.add_argument("--output", type=Path)
    commands.add_parser(
        "validate",
        parents=[common],
        help="Run deterministic profile checks. Overlaps are reported and are not failures.",
    )
    approve_import = commands.add_parser(
        "approve-import",
        parents=[common],
        help="Preview or approve every eligible record from one imported resume hash.",
    )
    approve_import.add_argument("--preview", action="store_true", help="Show the records that would be approved and do not write.")
    approve_import.add_argument("--authorize", help="Explicit candidate authorization. Required when not previewing.")
    approve_import.add_argument("--source-sha256", help="Imported resume hash to approve. Defaults to the latest import.")
    approve_employer = commands.add_parser(
        "approve-employer",
        parents=[common],
        help="Preview or approve eligible imported records for one employer.",
    )
    approve_employer.add_argument("--employment", required=True, dest="employment_id")
    approve_employer.add_argument("--preview", action="store_true", help="Show the records that would be approved and do not write.")
    approve_employer.add_argument("--authorize", help="Explicit candidate authorization. Required when not previewing.")
    approve_employer.add_argument("--source-sha256", help="Imported resume hash to approve. Defaults to the latest import.")


def run_profile_command(args: argparse.Namespace) -> None:
    try:
        _run_profile_command(args)
    except ProfileError as error:
        raise SystemExit(f"error: {error}") from error


def _run_profile_command(args: argparse.Namespace) -> None:
    store = ProfileStore(args.db or default_profile_db_path())
    store.initialize()
    command = args.profile_command
    if command == "init":
        store.initialize()
        print(f"Career profile database: {store.database_path}")
        print(f"Schema version: {store.schema_version()}")
        return
    if command == "import-resume":
        counts = import_master_resume(store, args.resume)
        print(f"Imported resume into {store.database_path}")
        print(
            "Created "
            f"identity={counts['created']['identity']}, "
            f"employment={counts['created']['employment']}, "
            f"experience={counts['created']['experience']}"
        )
        print(
            "Preserved protected "
            f"identity={counts['preserved']['identity']}, "
            f"employment={counts['preserved']['employment']}, "
            f"experience={counts['preserved']['experience']}"
        )
        print(f"Warnings: {counts['warnings']}")
        print(f"Source sha256: {counts['source_sha256']}")
        return
    if command == "apply-supplements":
        store.initialize()
        result = apply_candidate_supplements(store)
        print(f"Supplemental records created: {result['created']}")
        print(f"Supplemental records preserved: {result['preserved']}")
        print(f"Employment records considered: {result['employment_considered']}")
        return
    if command == "show":
        _print_show(store)
        return
    if command == "list-employment":
        for record in store.list_employment():
            print(
                f"{record.id} | {record.employer_name} | {record.job_title} | "
                f"{record.start_date or 'unparsed'}..{record.end_date or 'open'} | {record.verification_status}"
            )
        return
    if command == "list-experience":
        for record in store.list_experience():
            print(
                f"{record.id} | {record.scope} | {record.category} | {record.verification_status} | "
                f"profile={record.claims()['professional_profile']} | "
                f"expertise={record.claims()['technical_expertise']} | "
                f"employer_claim={record.employer_claim_allowed} | "
                f"independent={record.claims()['independent_project']} | {record.description}"
            )
        return
    if command == "list-skills":
        for record in store.list_skills():
            print(f"{record.id} | {record.verification_status} | {record.description}")
        return
    if command == "list-unresolved":
        for record in store.list_awaiting_verification():
            print(f"{record.id} | {record.scope} | {record.verification_status} | {record.description}")
        return
    if command == "list-unresolved-scope":
        for record in store.list_confirmed_unresolved():
            claims = record.claims()
            print(
                f"{record.id} | {record.verification_status} | "
                f"profile={claims['professional_profile']} | expertise={claims['technical_expertise']} | "
                f"employer_claim={claims['employer_specific']} | independent={claims['independent_project']} | "
                f"{record.description}"
            )
        return
    if command == "confirm":
        record = store.confirm_experience(args.experience_id)
        print(f"Confirmed {record.id}. Evidence source remains {record.evidence_source}.")
        return
    if command == "reject":
        record = store.reject_experience(args.experience_id)
        print(f"Rejected {record.id}.")
        return
    if command == "associate":
        record = store.associate_experience(args.experience_id, args.employment_id)
        print(f"Associated {record.id} with employment {record.employment_id}.")
        return
    if command == "export":
        path = export_profile(store, args.output)
        print(f"Exported career profile: {path}")
        return
    if command == "report":
        path = write_review_report(store, args.output)
        print(f"Career profile review report: {path}")
        return
    if command == "validate":
        findings = validate_profile(store)
        errors = error_findings(findings)
        for finding in findings:
            print(f"{finding.severity}: {finding.code}: {finding.message}")
        if errors:
            raise ProfileError(f"{len(errors)} validation error(s).")
        print(f"Validation completed with {len(findings)} non-error finding(s).")
        return
    if command == "approve-import":
        _run_bulk_approval(store, approval_scope="import", args=args, employment_id=None)
        return
    if command == "approve-employer":
        _run_bulk_approval(store, approval_scope="employer", args=args, employment_id=args.employment_id)
        return
    raise ProfileError(f"Unknown profile command: {command}")


def _print_show(store: ProfileStore) -> None:
    identity = store.get_identity()
    if identity is None:
        print("No career profile identity is stored.")
    else:
        print(identity.person_name)
        print(identity.headline)
        print(f"Verification: {identity.verification_status}")
        print(f"Evidence: {identity.evidence_source}")
    print(f"Employment: {len(store.list_employment())}")
    print(f"Experience: {len(store.list_experience())}")
    print(f"Career-wide skills: {len(store.list_skills())}")
    print(f"Awaiting verification: {len(store.list_awaiting_verification())}")
    print(f"Confirmed with unresolved scope: {len(store.list_confirmed_unresolved())}")
    print(f"Rejected: {len(store.list_rejected())}")
    print(f"Database: {store.database_path}")


def _run_bulk_approval(store: ProfileStore, *, approval_scope: str, args: argparse.Namespace, employment_id: str | None) -> None:
    if args.preview and args.authorize:
        raise ProfileError("Choose either --preview or --authorize.")
    if not args.preview and not args.authorize:
        raise ProfileError("Bulk approval requires --preview or an explicit --authorize statement.")
    if args.preview:
        preview = store.preview_approval(
            approval_scope=approval_scope,
            source_sha256=args.source_sha256,
            employment_id=employment_id,
        )
        _print_approval_preview(preview)
        print("Preview only. No records were approved.")
        return
    result = store.apply_approval(
        approval_scope=approval_scope,
        authorization=args.authorize,
        source_sha256=args.source_sha256,
        employment_id=employment_id,
    )
    _print_approval_preview(result.preview)
    print(f"Approved {len(result.preview.items)} record(s) at {result.approved_at}.")
    print(f"Approval id: {result.approval_id}")
    print("Evidence sources and source references were not changed.")


def _print_approval_preview(preview) -> None:
    print(f"Source path: {preview.source_path}")
    print(f"Source sha256: {preview.source_sha256}")
    print(f"Approval scope: {preview.approval_scope}")
    if preview.employment_id:
        print(f"Employment id: {preview.employment_id}")
    print(f"Records included: {len(preview.items)}")
    for item in preview.items:
        print(f"- {item.kind} | {item.record_id} | {item.source_ref} | {item.evidence_source} | {item.label}")
