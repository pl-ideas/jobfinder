from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from jobfinder.daily_storage import default_project_root
from jobfinder.profile.models import (
    CATEGORY_VALUES,
    EVIDENCE_VALUES,
    SCOPE_VALUES,
    VERIFICATION_VALUES,
    ContactRecord,
    EmploymentRecord,
    EvidenceSource,
    ExperienceCategory,
    ExperienceRecord,
    ExperienceScope,
    IdentityRecord,
    LinkRecord,
    ParseWarning,
    TechnologyLink,
    VerificationStatus,
)
from jobfinder.profile.schema import SCHEMA_V1, SCHEMA_V2_TABLES, SCHEMA_VERSION


class ProfileError(RuntimeError):
    pass


@dataclass(frozen=True)
class ApprovalItem:
    kind: str
    record_id: str
    label: str
    source_ref: str
    evidence_source: str
    source_sha256: str | None


@dataclass(frozen=True)
class ApprovalPreview:
    source_path: str | None
    source_sha256: str
    approval_scope: str
    employment_id: str | None
    items: tuple[ApprovalItem, ...]


@dataclass(frozen=True)
class ApprovalResult:
    preview: ApprovalPreview
    approval_id: str
    approved_at: str


def default_profile_db_path() -> Path:
    return default_project_root() / "data" / "jobfinder.sqlite3"


def master_resume_path() -> Path:
    return default_project_root() / "Documentation" / "current-resume.md"


class ProfileStore:
    def __init__(self, database_path: Path | None = None) -> None:
        self.database_path = database_path or default_profile_db_path()

    def initialize(self) -> None:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            current = self._schema_version(connection)
            if current is None:
                connection.executescript(SCHEMA_V1)
                self._apply_schema_v2(connection)
                connection.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?)",
                    (1, _now(), "Initial career profile schema"),
                )
                connection.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?)",
                    (SCHEMA_VERSION, _now(), "Verification timestamps, source hashes, and approval records"),
                )
            elif current > SCHEMA_VERSION:
                raise ProfileError(
                    f"Database schema version {current} is newer than this application ({SCHEMA_VERSION})."
                )
            elif current < SCHEMA_VERSION:
                if current != 1:
                    raise ProfileError(
                        f"Database schema version {current} has no migration to {SCHEMA_VERSION}."
                    )
                self._apply_schema_v2(connection)
                connection.execute(
                    "INSERT INTO schema_migrations (version, applied_at, description) VALUES (?, ?, ?)",
                    (SCHEMA_VERSION, _now(), "Verification timestamps, source hashes, and approval records"),
                )

    def schema_version(self) -> int | None:
        if not self.database_path.exists():
            return None
        with self._connect() as connection:
            return self._schema_version(connection)

    def replace_import(
        self,
        *,
        source_path: str,
        source_sha256: str,
        identity: IdentityRecord | None,
        employment: list[EmploymentRecord],
        experience: list[ExperienceRecord],
        warnings: list[ParseWarning],
    ) -> dict[str, int]:
        self.initialize()
        created = {"identity": 0, "employment": 0, "experience": 0}
        preserved = {"identity": 0, "employment": 0, "experience": 0}
        conflicts: list[ParseWarning] = []
        with self._connect() as connection:
            with connection:
                run_id = str(uuid.uuid4())
                if identity is not None:
                    identity_created, identity_conflict = self._upsert_identity(connection, identity, source_sha256)
                    if identity_created:
                        created["identity"] = 1
                    else:
                        preserved["identity"] = 1
                    if identity_conflict is not None:
                        conflicts.append(identity_conflict)
                for record in employment:
                    employment_created, employment_conflict = self._upsert_employment(connection, record, source_sha256)
                    if employment_created:
                        created["employment"] += 1
                    else:
                        preserved["employment"] += 1
                    if employment_conflict is not None:
                        conflicts.append(employment_conflict)
                for record in experience:
                    experience_created, experience_conflict = self._upsert_experience(
                        connection, record, source_sha256
                    )
                    if experience_created:
                        created["experience"] += 1
                    else:
                        preserved["experience"] += 1
                    if experience_conflict is not None:
                        conflicts.append(experience_conflict)
                connection.execute(
                    """
                    INSERT INTO import_runs (id, source_path, source_sha256, imported_at, warnings_json)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        source_path,
                        source_sha256,
                        _now(),
                        json.dumps([warning.__dict__ for warning in [*warnings, *conflicts]]),
                    ),
                )
        return {"created": created, "preserved": preserved, "conflicts": len(conflicts)}

    def latest_warnings(self) -> list[ParseWarning]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT warnings_json FROM import_runs ORDER BY imported_at DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return []
        payload = json.loads(row["warnings_json"])
        return [ParseWarning(**item) for item in payload]

    def get_identity(self) -> IdentityRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM identity LIMIT 1").fetchone()
        return _identity_from_row(row) if row else None

    def list_links(self) -> list[LinkRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM profile_links ORDER BY label").fetchall()
        return [_link_from_row(row) for row in rows]

    def list_contacts(self) -> list[ContactRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM contact_details ORDER BY kind").fetchall()
        return [_contact_from_row(row) for row in rows]

    def list_employment(self) -> list[EmploymentRecord]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM employment ORDER BY start_date IS NULL, start_date, employer_name"
            ).fetchall()
        return [_employment_from_row(row) for row in rows]

    def get_employment(self, employment_id: str) -> EmploymentRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM employment WHERE id = ?", (employment_id,)).fetchone()
        return _employment_from_row(row) if row else None

    def get_employment_by_import_key(self, import_key: str) -> EmploymentRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM employment WHERE import_key = ?", (import_key,)).fetchone()
        return _employment_from_row(row) if row else None

    def list_experience(self) -> list[ExperienceRecord]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM experience ORDER BY category, description").fetchall()
            return [self._experience_from_row(connection, row) for row in rows]

    def get_experience(self, experience_id: str) -> ExperienceRecord | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM experience WHERE id = ?", (experience_id,)).fetchone()
            if row is None:
                return None
            return self._experience_from_row(connection, row)

    def list_skills(self) -> list[ExperienceRecord]:
        return [
            record
            for record in self.list_experience()
            if record.scope == ExperienceScope.CAREER_WIDE.value and record.category == ExperienceCategory.SKILL.value
        ]

    def list_awaiting_verification(self) -> list[ExperienceRecord]:
        """Imported or pending records that still need a candidate decision."""

        return [
            record
            for record in self.list_experience()
            if record.verification_status
            in {
                VerificationStatus.PENDING_VERIFICATION.value,
                VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
            }
        ]

    def list_confirmed_unresolved(self) -> list[ExperienceRecord]:
        """Candidate-confirmed records whose employer or project scope is still unresolved."""

        return [
            record
            for record in self.list_experience()
            if record.scope == ExperienceScope.UNRESOLVED.value
            and record.verification_status == VerificationStatus.CANDIDATE_CONFIRMED.value
        ]

    def list_rejected(self) -> list[ExperienceRecord]:
        return [
            record
            for record in self.list_experience()
            if record.verification_status == VerificationStatus.REJECTED.value
        ]

    def list_unresolved(self) -> list[ExperienceRecord]:
        """Backward-compatible alias for records awaiting candidate verification."""

        return self.list_awaiting_verification()

    def confirm_experience(self, experience_id: str) -> ExperienceRecord:
        return self._set_experience_status(experience_id, VerificationStatus.CANDIDATE_CONFIRMED.value)

    def reject_experience(self, experience_id: str) -> ExperienceRecord:
        return self._set_experience_status(experience_id, VerificationStatus.REJECTED.value)

    def associate_experience(self, experience_id: str, employment_id: str) -> ExperienceRecord:
        """Attach unresolved experience to an employer. This command is the candidate's approval."""

        employment = self.get_employment(employment_id)
        if employment is None:
            raise ProfileError(f"Unknown employment id: {employment_id}")
        if employment.verification_status == VerificationStatus.REJECTED.value:
            raise ProfileError("Cannot associate experience with a rejected employment record.")
        with self._connect() as connection:
            with connection:
                row = connection.execute("SELECT * FROM experience WHERE id = ?", (experience_id,)).fetchone()
                if row is None:
                    raise ProfileError(f"Unknown experience id: {experience_id}")
                if row["verification_status"] == VerificationStatus.REJECTED.value:
                    raise ProfileError("Rejected experience cannot be associated. Confirm it again before associating.")
                if row["scope"] != ExperienceScope.UNRESOLVED.value:
                    raise ProfileError(
                        "Only unresolved experience can be associated with an employer. "
                        "Career-wide skills are not copied onto an employer by this command."
                    )
                connection.execute(
                    """
                    UPDATE experience
                    SET scope = ?, employment_id = ?, verification_status = ?, protected = 1,
                        verified_at = ?, approval_scope = 'individual', approved_source_sha256 = source_sha256
                    WHERE id = ?
                    """,
                    (
                        ExperienceScope.EMPLOYMENT.value,
                        employment_id,
                        VerificationStatus.CANDIDATE_CONFIRMED.value,
                        _now(),
                        experience_id,
                    ),
                )
                updated = connection.execute("SELECT * FROM experience WHERE id = ?", (experience_id,)).fetchone()
                return self._experience_from_row(connection, updated)

    def add_experience(self, record: ExperienceRecord) -> bool:
        """Insert one experience record. Returns False when a protected record already owns the import key."""

        self.initialize()
        with self._connect() as connection:
            with connection:
                return self._upsert_experience(connection, record, record.source_sha256)[0]

    def latest_import(self) -> tuple[str, str] | None:
        if not self.database_path.exists():
            return None
        with self._connect() as connection:
            row = connection.execute(
                "SELECT source_path, source_sha256 FROM import_runs ORDER BY imported_at DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return row["source_path"], row["source_sha256"]

    def preview_approval(
        self,
        *,
        approval_scope: str,
        source_sha256: str | None = None,
        employment_id: str | None = None,
    ) -> ApprovalPreview:
        """List records a bulk approval would confirm. This method does not write."""

        if approval_scope not in {"import", "employer"}:
            raise ProfileError(f"Unsupported approval scope: {approval_scope}")
        if approval_scope == "employer" and not employment_id:
            raise ProfileError("Employer approval requires an employment id.")
        if approval_scope == "import" and employment_id:
            raise ProfileError("Import approval does not take an employment id. Use employer approval for one employer.")
        source_path, digest = self._resolve_source_hash(source_sha256)
        if approval_scope == "employer" and self.get_employment(employment_id or "") is None:
            raise ProfileError(f"Unknown employment id: {employment_id}")
        items: list[ApprovalItem] = []
        if approval_scope == "import":
            identity = self.get_identity()
            if identity is not None and _awaiting_source(identity, digest):
                items.append(
                    ApprovalItem(
                        "identity",
                        identity.id,
                        identity.person_name,
                        identity.source_ref,
                        identity.evidence_source,
                        identity.source_sha256,
                    )
                )
        for record in self.list_employment():
            if approval_scope == "employer" and record.id != employment_id:
                continue
            if _awaiting_source(record, digest):
                items.append(
                    ApprovalItem(
                        "employment",
                        record.id,
                        f"{record.employer_name} | {record.job_title} | {record.date_text}",
                        record.source_ref,
                        record.evidence_source,
                        record.source_sha256,
                    )
                )
        for record in self.list_experience():
            if approval_scope == "employer" and record.employment_id != employment_id:
                continue
            if _awaiting_source(record, digest):
                items.append(
                    ApprovalItem(
                        "experience",
                        record.id,
                        record.description,
                        record.source_ref,
                        record.evidence_source,
                        record.source_sha256,
                    )
                )
        return ApprovalPreview(source_path, digest, approval_scope, employment_id, tuple(items))

    def apply_approval(
        self,
        *,
        approval_scope: str,
        authorization: str,
        source_sha256: str | None = None,
        employment_id: str | None = None,
    ) -> ApprovalResult:
        """Confirm the previewed records. Rejected and already confirmed rows are left unchanged."""

        if authorization is None or not authorization.strip():
            raise ProfileError("Bulk approval requires explicit candidate authorization.")
        preview = self.preview_approval(
            approval_scope=approval_scope,
            source_sha256=source_sha256,
            employment_id=employment_id,
        )
        approved_at = _now()
        approval_id = str(uuid.uuid4())
        with self._connect() as connection:
            with connection:
                for item in preview.items:
                    self._confirm_imported_row(connection, item, approved_at, approval_scope, preview.source_sha256)
                connection.execute(
                    """
                    INSERT INTO verification_approvals (
                        id, approved_at, approval_scope, source_path, source_sha256, employment_id,
                        experience_id, record_count, authorization_text
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        approval_id,
                        approved_at,
                        approval_scope,
                        preview.source_path,
                        preview.source_sha256,
                        employment_id,
                        None,
                        len(preview.items),
                        authorization.strip(),
                    ),
                )
        return ApprovalResult(preview, approval_id, approved_at)

    def list_verification_approvals(self) -> list[sqlite3.Row]:
        with self._connect() as connection:
            return list(
                connection.execute(
                    "SELECT * FROM verification_approvals ORDER BY approved_at, id"
                ).fetchall()
            )

    def _set_experience_status(self, experience_id: str, status: str) -> ExperienceRecord:
        with self._connect() as connection:
            with connection:
                row = connection.execute("SELECT * FROM experience WHERE id = ?", (experience_id,)).fetchone()
                if row is None:
                    raise ProfileError(f"Unknown experience id: {experience_id}")
                if row["verification_status"] == status:
                    return self._experience_from_row(connection, row)
                verified_at = _now()
                connection.execute(
                    """
                    UPDATE experience
                    SET verification_status = ?, protected = 1, verified_at = ?, approval_scope = 'individual',
                        approved_source_sha256 = source_sha256
                    WHERE id = ?
                    """,
                    (status, verified_at, experience_id),
                )
                connection.execute(
                    """
                    INSERT INTO verification_approvals (
                        id, approved_at, approval_scope, source_path, source_sha256, employment_id,
                        experience_id, record_count, authorization_text
                    ) VALUES (?, ?, 'individual', NULL, ?, ?, ?, 1, ?)
                    """,
                    (
                        str(uuid.uuid4()),
                        verified_at,
                        row["source_sha256"],
                        row["employment_id"],
                        experience_id,
                        "individual confirmation"
                        if status == VerificationStatus.CANDIDATE_CONFIRMED.value
                        else "individual rejection",
                    ),
                )
                updated = connection.execute("SELECT * FROM experience WHERE id = ?", (experience_id,)).fetchone()
                return self._experience_from_row(connection, updated)

    def _upsert_identity(
        self,
        connection: sqlite3.Connection,
        record: IdentityRecord,
        source_sha256: str | None,
    ) -> tuple[bool, ParseWarning | None]:
        existing = connection.execute(
            "SELECT * FROM identity WHERE import_key = ?",
            (record.import_key,),
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO identity (
                    id, person_name, headline, summary, verification_status, evidence_source,
                    source_ref, source_text, protected, import_key, source_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.person_name,
                    record.headline,
                    record.summary,
                    record.verification_status,
                    record.evidence_source,
                    record.source_ref,
                    record.source_text,
                    int(record.protected),
                    record.import_key,
                    source_sha256,
                ),
            )
            return True, None
        if existing["protected"]:
            return False, _protected_conflict("identity", existing["source_ref"], existing["source_text"], record.source_text)
        connection.execute(
            """
            UPDATE identity
            SET person_name = ?, headline = ?, summary = ?, source_ref = ?, source_text = ?, source_sha256 = ?
            WHERE import_key = ? AND protected = 0
            """,
            (
                record.person_name,
                record.headline,
                record.summary,
                record.source_ref,
                record.source_text,
                source_sha256,
                record.import_key,
            ),
        )
        return False, None

    def _upsert_employment(
        self,
        connection: sqlite3.Connection,
        record: EmploymentRecord,
        source_sha256: str | None,
    ) -> tuple[bool, ParseWarning | None]:
        existing = connection.execute(
            "SELECT * FROM employment WHERE import_key = ?",
            (record.import_key,),
        ).fetchone()
        if existing is None:
            connection.execute(
                """
                INSERT INTO employment (
                    id, employer_name, job_title, start_date, end_date, date_precision, date_text,
                    verification_status, evidence_source, source_ref, source_text, protected, import_key,
                    source_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.id,
                    record.employer_name,
                    record.job_title,
                    record.start_date,
                    record.end_date,
                    record.date_precision,
                    record.date_text,
                    record.verification_status,
                    record.evidence_source,
                    record.source_ref,
                    record.source_text,
                    int(record.protected),
                    record.import_key,
                    source_sha256,
                ),
            )
            return True, None
        if existing["protected"]:
            return False, _protected_conflict(
                "employment",
                existing["source_ref"],
                existing["source_text"],
                record.source_text,
            )
        connection.execute(
            """
            UPDATE employment
            SET source_ref = ?, source_text = ?, date_text = ?, source_sha256 = ?
            WHERE import_key = ? AND protected = 0
            """,
            (record.source_ref, record.source_text, record.date_text, source_sha256, record.import_key),
        )
        return False, None

    def _upsert_experience(
        self,
        connection: sqlite3.Connection,
        record: ExperienceRecord,
        source_sha256: str | None,
    ) -> tuple[bool, ParseWarning | None]:
        if record.employment_import_key:
            resolved = connection.execute(
                "SELECT id FROM employment WHERE import_key = ?",
                (record.employment_import_key,),
            ).fetchone()
            if resolved is None:
                raise ProfileError(f"No employment record matches {record.employment_import_key}.")
            record = ExperienceRecord(**{**record.__dict__, "employment_id": resolved["id"]})
        self._validate_experience_values(record)
        existing = connection.execute(
            "SELECT * FROM experience WHERE import_key = ?",
            (record.import_key,),
        ).fetchone()
        if existing is not None and existing["protected"]:
            return False, _protected_conflict(
                "experience",
                existing["source_ref"],
                existing["description"],
                record.description,
            )
        experience_id = existing["id"] if existing else record.id
        if existing is None:
            connection.execute(
                """
                INSERT INTO experience (
                    id, scope, category, description, employment_id, verification_status, evidence_source,
                    source_ref, source_text, date_start, date_end, date_text, notes, protected, import_key,
                    source_sha256
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (*_experience_values(record), source_sha256),
            )
        else:
            connection.execute(
                """
                UPDATE experience
                SET source_ref = ?, source_text = ?, description = ?, notes = ?, source_sha256 = ?
                WHERE id = ? AND protected = 0
                """,
                (record.source_ref, record.source_text, record.description, record.notes, source_sha256, experience_id),
            )
            connection.execute("DELETE FROM experience_technologies WHERE experience_id = ?", (experience_id,))
        for link in record.technologies:
            self._link_technology(connection, experience_id, link)
        return existing is None, None

    def _link_technology(self, connection: sqlite3.Connection, experience_id: str, link: TechnologyLink) -> None:
        row = connection.execute(
            "SELECT id FROM technologies WHERE name = ? AND version_text IS ?",
            (link.name, link.version_text),
        ).fetchone()
        if row is None:
            technology_id = str(uuid.uuid4())
            connection.execute(
                "INSERT INTO technologies (id, name, version_text) VALUES (?, ?, ?)",
                (technology_id, link.name, link.version_text),
            )
        else:
            technology_id = row["id"]
        connection.execute(
            """
            INSERT OR IGNORE INTO experience_technologies (experience_id, technology_id, source_text)
            VALUES (?, ?, ?)
            """,
            (experience_id, technology_id, link.source_text),
        )

    def _experience_from_row(self, connection: sqlite3.Connection, row: sqlite3.Row) -> ExperienceRecord:
        tech_rows = connection.execute(
            """
            SELECT technologies.name, technologies.version_text, experience_technologies.source_text
            FROM experience_technologies
            JOIN technologies ON technologies.id = experience_technologies.technology_id
            WHERE experience_technologies.experience_id = ?
            ORDER BY technologies.name
            """,
            (row["id"],),
        ).fetchall()
        technologies = tuple(
            TechnologyLink(item["name"], item["version_text"], item["source_text"]) for item in tech_rows
        )
        return ExperienceRecord(
            id=row["id"],
            scope=row["scope"],
            category=row["category"],
            description=row["description"],
            employment_id=row["employment_id"],
            verification_status=row["verification_status"],
            evidence_source=row["evidence_source"],
            source_ref=row["source_ref"],
            source_text=row["source_text"],
            date_start=row["date_start"],
            date_end=row["date_end"],
            date_text=row["date_text"],
            notes=row["notes"],
            protected=bool(row["protected"]),
            import_key=row["import_key"],
            technologies=technologies,
            source_sha256=row["source_sha256"],
            verified_at=row["verified_at"],
            approval_scope=row["approval_scope"],
            approved_source_sha256=row["approved_source_sha256"],
        )

    def _validate_experience_values(self, record: ExperienceRecord) -> None:
        if record.verification_status not in VERIFICATION_VALUES:
            raise ProfileError(f"Invalid verification status: {record.verification_status}")
        if record.evidence_source not in EVIDENCE_VALUES:
            raise ProfileError(f"Invalid evidence source: {record.evidence_source}")
        if record.scope not in SCOPE_VALUES:
            raise ProfileError(f"Invalid experience scope: {record.scope}")
        if record.category not in CATEGORY_VALUES:
            raise ProfileError(f"Invalid experience category: {record.category}")
        if record.scope == ExperienceScope.EMPLOYMENT.value and not record.employment_id:
            raise ProfileError("Employment experience requires an employment id.")
        if record.scope != ExperienceScope.EMPLOYMENT.value and record.employment_id:
            raise ProfileError("Only employment-scoped experience can reference an employer.")
        if not record.source_ref or not record.evidence_source:
            raise ProfileError("Experience requires an evidence source and a source reference.")

    def _confirm_imported_row(
        self,
        connection: sqlite3.Connection,
        item: ApprovalItem,
        approved_at: str,
        approval_scope: str,
        source_sha256: str,
    ) -> None:
        table = {"identity": "identity", "employment": "employment", "experience": "experience"}[item.kind]
        cursor = connection.execute(
            f"""
            UPDATE {table}
            SET verification_status = ?, protected = 1, verified_at = ?, approval_scope = ?,
                approved_source_sha256 = source_sha256
            WHERE id = ?
              AND verification_status = ?
              AND evidence_source = ?
              AND source_sha256 = ?
            """,
            (
                VerificationStatus.CANDIDATE_CONFIRMED.value,
                approved_at,
                approval_scope,
                item.record_id,
                VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value,
                EvidenceSource.MASTER_RESUME.value,
                source_sha256,
            ),
        )
        if cursor.rowcount != 1:
            raise ProfileError(
                f"Approval aborted because {item.kind} {item.record_id} was no longer an eligible imported record."
            )

    def _resolve_source_hash(self, source_sha256: str | None) -> tuple[str | None, str]:
        with self._connect() as connection:
            if source_sha256 is None:
                row = connection.execute(
                    "SELECT source_path, source_sha256 FROM import_runs ORDER BY imported_at DESC LIMIT 1"
                ).fetchone()
            else:
                row = connection.execute(
                    """
                    SELECT source_path, source_sha256
                    FROM import_runs
                    WHERE source_sha256 = ?
                    ORDER BY imported_at DESC
                    LIMIT 1
                    """,
                    (source_sha256,),
                ).fetchone()
        if row is None:
            raise ProfileError("No imported resume matches the requested source hash.")
        return row["source_path"], row["source_sha256"]

    def _apply_schema_v2(self, connection: sqlite3.Connection) -> None:
        for statement in SCHEMA_V2_TABLES.split(";"):
            sql = statement.strip()
            if sql:
                connection.execute(sql)
        latest = connection.execute(
            "SELECT source_sha256 FROM import_runs ORDER BY imported_at DESC LIMIT 1"
        ).fetchone()
        if latest is None:
            return
        for table in ("identity", "employment", "experience"):
            connection.execute(
                f"""
                UPDATE {table}
                SET source_sha256 = ?
                WHERE evidence_source = 'master_resume' AND source_sha256 IS NULL
                """,
                (latest["source_sha256"],),
            )

    def _schema_version(self, connection: sqlite3.Connection) -> int | None:
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone()
        if table is None:
            return None
        row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
        if row is None or row["version"] is None:
            return None
        return int(row["version"])

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.database_path)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys = ON")
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _awaiting_source(record: IdentityRecord | EmploymentRecord | ExperienceRecord, source_sha256: str) -> bool:
    return (
        record.verification_status == VerificationStatus.SUPPORTED_BY_MASTER_RESUME.value
        and record.evidence_source == EvidenceSource.MASTER_RESUME.value
        and record.source_sha256 == source_sha256
    )


def _protected_conflict(
    kind: str,
    source_ref: str,
    current_text: str,
    incoming_text: str,
) -> ParseWarning | None:
    if current_text == incoming_text:
        return None
    return ParseWarning(
        "protected_source_changed",
        (
            f"A protected {kind} record differs from the newly imported source and was left unchanged. "
            "The new text was not approved."
        ),
        source_ref,
    )


def _experience_values(record: ExperienceRecord) -> tuple[object, ...]:
    return (
        record.id,
        record.scope,
        record.category,
        record.description,
        record.employment_id,
        record.verification_status,
        record.evidence_source,
        record.source_ref,
        record.source_text,
        record.date_start,
        record.date_end,
        record.date_text,
        record.notes,
        int(record.protected),
        record.import_key,
    )


def _identity_from_row(row: sqlite3.Row) -> IdentityRecord:
    return IdentityRecord(
        id=row["id"],
        person_name=row["person_name"],
        headline=row["headline"],
        summary=row["summary"],
        verification_status=row["verification_status"],
        evidence_source=row["evidence_source"],
        source_ref=row["source_ref"],
        source_text=row["source_text"],
        protected=bool(row["protected"]),
        import_key=row["import_key"],
        source_sha256=row["source_sha256"],
        verified_at=row["verified_at"],
        approval_scope=row["approval_scope"],
        approved_source_sha256=row["approved_source_sha256"],
    )


def _employment_from_row(row: sqlite3.Row) -> EmploymentRecord:
    return EmploymentRecord(
        id=row["id"],
        employer_name=row["employer_name"],
        job_title=row["job_title"],
        start_date=row["start_date"],
        end_date=row["end_date"],
        date_precision=row["date_precision"],
        date_text=row["date_text"],
        verification_status=row["verification_status"],
        evidence_source=row["evidence_source"],
        source_ref=row["source_ref"],
        source_text=row["source_text"],
        protected=bool(row["protected"]),
        import_key=row["import_key"],
        source_sha256=row["source_sha256"],
        verified_at=row["verified_at"],
        approval_scope=row["approval_scope"],
        approved_source_sha256=row["approved_source_sha256"],
    )


def _link_from_row(row: sqlite3.Row) -> LinkRecord:
    return LinkRecord(
        id=row["id"],
        label=row["label"],
        url=row["url"],
        verification_status=row["verification_status"],
        evidence_source=row["evidence_source"],
        source_ref=row["source_ref"],
        protected=bool(row["protected"]),
        import_key=row["import_key"],
    )


def _contact_from_row(row: sqlite3.Row) -> ContactRecord:
    return ContactRecord(
        id=row["id"],
        kind=row["kind"],
        value=row["value"],
        verification_status=row["verification_status"],
        evidence_source=row["evidence_source"],
        source_ref=row["source_ref"],
        protected=bool(row["protected"]),
        import_key=row["import_key"],
    )
