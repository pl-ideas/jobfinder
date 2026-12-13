from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator
from urllib.parse import urlsplit, urlunsplit

from jobfinder.daily_jobs import DailyJobRecord

SCHEMA_VERSION = 2
MAX_DESCRIPTION_CHARS = 120_000


class JobDescriptionError(ValueError):
    """Raised when a job description request cannot be persisted or loaded."""


@dataclass(frozen=True)
class JobIdentity:
    original_application_url: str
    normalized_application_url: str
    identity: str


@dataclass(frozen=True)
class DescriptionVersion:
    id: int
    job_identity: str
    version: int
    description_text: str
    content_sha256: str
    acquisition_method: str
    source_url: str
    source_label: str
    acquired_at: str
    created_at: str


@dataclass(frozen=True)
class JobDescriptionRecord:
    job_identity: str
    original_application_url: str
    normalized_application_url: str
    job_title: str
    company_name: str
    created_at: str
    updated_at: str
    current_version: DescriptionVersion | None


@dataclass(frozen=True)
class SaveDescriptionResult:
    record: JobDescriptionRecord
    version: DescriptionVersion
    created_new_version: bool


@dataclass(frozen=True)
class AcquisitionAttempt:
    id: int
    job_identity: str
    status: str
    method: str
    original_url: str
    final_url: str
    completeness: str
    content_sha256: str | None
    description_text: str
    source_label: str
    warnings: tuple[str, ...]
    diagnostics: dict[str, object]
    description_version_id: int | None
    created_at: str


@dataclass(frozen=True)
class SaveAcquisitionAttemptResult:
    attempt: AcquisitionAttempt
    version: DescriptionVersion | None


class JobDescriptionStore:
    """SQLite store for complete job descriptions keyed by normalized application URL."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_description_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_description_jobs (
                    job_identity TEXT PRIMARY KEY,
                    original_application_url TEXT NOT NULL,
                    normalized_application_url TEXT NOT NULL UNIQUE,
                    job_title TEXT NOT NULL,
                    company_name TEXT NOT NULL,
                    current_version_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY(current_version_id)
                        REFERENCES job_description_versions(id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_description_versions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_identity TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    description_text TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    acquisition_method TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    source_label TEXT NOT NULL,
                    acquired_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(job_identity, version),
                    UNIQUE(job_identity, content_sha256),
                    FOREIGN KEY(job_identity)
                        REFERENCES job_description_jobs(job_identity)
                        ON DELETE RESTRICT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS job_description_acquisition_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_identity TEXT NOT NULL,
                    status TEXT NOT NULL,
                    method TEXT NOT NULL,
                    original_url TEXT NOT NULL,
                    final_url TEXT NOT NULL,
                    completeness TEXT NOT NULL,
                    content_sha256 TEXT,
                    description_text TEXT NOT NULL DEFAULT '',
                    source_label TEXT NOT NULL,
                    warnings_json TEXT NOT NULL,
                    diagnostics_json TEXT NOT NULL,
                    description_version_id INTEGER,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_identity)
                        REFERENCES job_description_jobs(job_identity)
                        ON DELETE RESTRICT,
                    FOREIGN KEY(description_version_id)
                        REFERENCES job_description_versions(id)
                        ON DELETE SET NULL
                )
                """
            )
            _ensure_column(connection, "job_description_acquisition_attempts", "description_text", "TEXT NOT NULL DEFAULT ''")
            connection.execute(
                """
                INSERT INTO job_description_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (str(SCHEMA_VERSION),),
            )
            connection.execute(
                """
                UPDATE job_description_meta
                SET value = ?
                WHERE key = 'schema_version'
                """,
                (str(SCHEMA_VERSION),),
            )

    def get(self, job_identity: str) -> JobDescriptionRecord | None:
        self.initialize()
        with self._connect() as connection:
            return self._get_record(connection, job_identity)

    def has_current_description(self, job_identity: str) -> bool:
        record = self.get(job_identity)
        return record is not None and record.current_version is not None

    def list_versions(self, job_identity: str) -> tuple[DescriptionVersion, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, job_identity, version, description_text, content_sha256,
                       acquisition_method, source_url, source_label, acquired_at, created_at
                FROM job_description_versions
                WHERE job_identity = ?
                ORDER BY version DESC
                """,
                (job_identity,),
            ).fetchall()
        return tuple(_version_from_row(row) for row in rows)

    def list_acquisition_attempts(self, job_identity: str) -> tuple[AcquisitionAttempt, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, job_identity, status, method, original_url, final_url,
                       completeness, content_sha256, description_text, source_label, warnings_json,
                       diagnostics_json, description_version_id, created_at
                FROM job_description_acquisition_attempts
                WHERE job_identity = ?
                ORDER BY id DESC
                """,
                (job_identity,),
            ).fetchall()
        return tuple(_attempt_from_row(row) for row in rows)

    def save_manual_description(
        self,
        *,
        job: DailyJobRecord,
        description_text: str,
        acquired_at: datetime | None = None,
    ) -> SaveDescriptionResult:
        return self.save_description(
            job=job,
            description_text=description_text,
            acquisition_method="manual_paste",
            source_url=job.applicationUrl or job.jobUrl,
            source_label=job.source or "Manual paste",
            acquired_at=acquired_at,
        )

    def save_description(
        self,
        *,
        job: DailyJobRecord,
        description_text: str,
        acquisition_method: str,
        source_url: str,
        source_label: str,
        acquired_at: datetime | None = None,
    ) -> SaveDescriptionResult:
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl)
        content = normalize_description_text(description_text)
        if not content:
            raise JobDescriptionError("Description text is required.")
        if len(content) > MAX_DESCRIPTION_CHARS:
            raise JobDescriptionError(f"Description text must be {MAX_DESCRIPTION_CHARS:,} characters or less.")
        method = acquisition_method.strip() or "manual_paste"
        source = source_url.strip() or identity.original_application_url
        label = source_label.strip() or job.source or "Unknown source"

        timestamp = _timestamp(acquired_at)
        content_sha256 = sha256_text(content)
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("PRAGMA foreign_keys = ON")
            existing = self._get_record(connection, identity.identity)
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO job_description_jobs (
                        job_identity, original_application_url, normalized_application_url,
                        job_title, company_name, created_at, updated_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        identity.identity,
                        identity.original_application_url,
                        identity.normalized_application_url,
                        job.jobTitle,
                        job.companyName,
                        timestamp,
                        timestamp,
                    ),
                )
            else:
                if existing.normalized_application_url != identity.normalized_application_url:
                    raise JobDescriptionError("Job identity does not match the normalized application URL.")
                connection.execute(
                    """
                    UPDATE job_description_jobs
                    SET original_application_url = ?,
                        job_title = ?,
                        company_name = ?,
                        updated_at = ?
                    WHERE job_identity = ?
                    """,
                    (
                        identity.original_application_url,
                        job.jobTitle,
                        job.companyName,
                        timestamp,
                        identity.identity,
                    ),
                )

            duplicate = self._get_version_by_hash(connection, identity.identity, content_sha256)
            if duplicate is not None:
                connection.execute(
                    """
                    UPDATE job_description_jobs
                    SET current_version_id = ?,
                        updated_at = ?
                    WHERE job_identity = ?
                    """,
                    (duplicate.id, timestamp, identity.identity),
                )
                record = self._get_record(connection, identity.identity)
                if record is None:
                    raise JobDescriptionError("Saved description could not be reloaded.")
                return SaveDescriptionResult(record, duplicate, False)

            next_version = self._next_version(connection, identity.identity)
            cursor = connection.execute(
                """
                INSERT INTO job_description_versions (
                    job_identity, version, description_text, content_sha256,
                    acquisition_method, source_url, source_label, acquired_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    identity.identity,
                    next_version,
                    content,
                    content_sha256,
                    method,
                    source,
                    label,
                    timestamp,
                    timestamp,
                ),
            )
            version_id = int(cursor.lastrowid)
            connection.execute(
                """
                UPDATE job_description_jobs
                SET current_version_id = ?,
                    updated_at = ?
                WHERE job_identity = ?
                """,
                (version_id, timestamp, identity.identity),
            )
            record = self._get_record(connection, identity.identity)
            if record is None or record.current_version is None:
                raise JobDescriptionError("Saved description could not be reloaded.")
            return SaveDescriptionResult(record, record.current_version, True)

    def save_acquisition_attempt(
        self,
        *,
        job: DailyJobRecord,
        status: str,
        method: str,
        original_url: str,
        final_url: str,
        completeness: str,
        source_label: str,
        description_text: str = "",
        warnings: tuple[str, ...] = (),
        diagnostics: dict[str, object] | None = None,
        save_description: bool = False,
        acquired_at: datetime | None = None,
    ) -> SaveAcquisitionAttemptResult:
        version: DescriptionVersion | None = None
        if save_description and normalize_description_text(description_text):
            saved = self.save_description(
                job=job,
                description_text=description_text,
                acquisition_method=method,
                source_url=final_url or original_url,
                source_label=source_label,
                acquired_at=acquired_at,
            )
            version = saved.version
        identity = identity_for_application_url(job.applicationUrl or job.jobUrl)
        timestamp = _timestamp(acquired_at)
        content = normalize_description_text(description_text)
        content_sha256 = sha256_text(content) if content else None
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("PRAGMA foreign_keys = ON")
            self._ensure_job_row(connection, identity, job, timestamp)
            cursor = connection.execute(
                """
                INSERT INTO job_description_acquisition_attempts (
                    job_identity, status, method, original_url, final_url,
                    completeness, content_sha256, description_text, source_label, warnings_json,
                    diagnostics_json, description_version_id, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    identity.identity,
                    status,
                    method,
                    original_url,
                    final_url,
                    completeness,
                    content_sha256,
                    content,
                    source_label,
                    json.dumps(list(warnings), sort_keys=True),
                    json.dumps(diagnostics or {}, sort_keys=True),
                    version.id if version is not None else None,
                    timestamp,
                ),
            )
            attempt_row = connection.execute(
                """
                SELECT id, job_identity, status, method, original_url, final_url,
                       completeness, content_sha256, description_text, source_label, warnings_json,
                       diagnostics_json, description_version_id, created_at
                FROM job_description_acquisition_attempts
                WHERE id = ?
                """,
                (int(cursor.lastrowid),),
            ).fetchone()
            if attempt_row is None:
                raise JobDescriptionError("Saved acquisition attempt could not be reloaded.")
            return SaveAcquisitionAttemptResult(_attempt_from_row(attempt_row), version)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            if connection.in_transaction:
                connection.commit()
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise
        finally:
            connection.close()

    def _get_record(self, connection: sqlite3.Connection, job_identity: str) -> JobDescriptionRecord | None:
        row = connection.execute(
            """
            SELECT job_identity, original_application_url, normalized_application_url,
                   job_title, company_name, current_version_id, created_at, updated_at
            FROM job_description_jobs
            WHERE job_identity = ?
            """,
            (job_identity,),
        ).fetchone()
        if row is None:
            return None
        version = None
        if row["current_version_id"] is not None:
            version_row = connection.execute(
                """
                SELECT id, job_identity, version, description_text, content_sha256,
                       acquisition_method, source_url, source_label, acquired_at, created_at
                FROM job_description_versions
                WHERE id = ?
                """,
                (row["current_version_id"],),
            ).fetchone()
            if version_row is not None:
                version = _version_from_row(version_row)
        return JobDescriptionRecord(
            job_identity=row["job_identity"],
            original_application_url=row["original_application_url"],
            normalized_application_url=row["normalized_application_url"],
            job_title=row["job_title"],
            company_name=row["company_name"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            current_version=version,
        )

    def _get_version_by_hash(
        self,
        connection: sqlite3.Connection,
        job_identity: str,
        content_sha256: str,
    ) -> DescriptionVersion | None:
        row = connection.execute(
            """
            SELECT id, job_identity, version, description_text, content_sha256,
                   acquisition_method, source_url, source_label, acquired_at, created_at
            FROM job_description_versions
            WHERE job_identity = ? AND content_sha256 = ?
            """,
            (job_identity, content_sha256),
        ).fetchone()
        return None if row is None else _version_from_row(row)

    def _next_version(self, connection: sqlite3.Connection, job_identity: str) -> int:
        row = connection.execute(
            "SELECT COALESCE(MAX(version), 0) + 1 AS next_version FROM job_description_versions WHERE job_identity = ?",
            (job_identity,),
        ).fetchone()
        return int(row["next_version"])

    def _ensure_job_row(
        self,
        connection: sqlite3.Connection,
        identity: JobIdentity,
        job: DailyJobRecord,
        timestamp: str,
    ) -> None:
        existing = self._get_record(connection, identity.identity)
        if existing is None:
            connection.execute(
                """
                INSERT INTO job_description_jobs (
                    job_identity, original_application_url, normalized_application_url,
                    job_title, company_name, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    identity.identity,
                    identity.original_application_url,
                    identity.normalized_application_url,
                    job.jobTitle,
                    job.companyName,
                    timestamp,
                    timestamp,
                ),
            )
            return
        connection.execute(
            """
            UPDATE job_description_jobs
            SET original_application_url = ?,
                job_title = ?,
                company_name = ?,
                updated_at = ?
            WHERE job_identity = ?
            """,
            (
                identity.original_application_url,
                job.jobTitle,
                job.companyName,
                timestamp,
                identity.identity,
            ),
        )


def identity_for_application_url(application_url: str) -> JobIdentity:
    original = application_url.strip()
    normalized = normalize_application_url(original)
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    return JobIdentity(original, normalized, digest)


def normalize_application_url(application_url: str) -> str:
    text = application_url.strip()
    if not text:
        raise JobDescriptionError("Application URL is required.")
    parsed = urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise JobDescriptionError("Application URL must be an absolute http or https URL.")
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise JobDescriptionError("Application URL must include a hostname.")
    try:
        port = parsed.port
    except ValueError as error:
        raise JobDescriptionError("Application URL includes an invalid port.") from error
    netloc = hostname
    if port is not None and not ((parsed.scheme.lower() == "http" and port == 80) or (parsed.scheme.lower() == "https" and port == 443)):
        netloc = f"{netloc}:{port}"
    if parsed.username or parsed.password:
        raise JobDescriptionError("Application URL must not include credentials.")
    return urlunsplit((parsed.scheme.lower(), netloc, parsed.path or "/", parsed.query, ""))


def normalize_description_text(description_text: str) -> str:
    return description_text.replace("\r\n", "\n").replace("\r", "\n").strip()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _version_from_row(row: sqlite3.Row) -> DescriptionVersion:
    return DescriptionVersion(
        id=int(row["id"]),
        job_identity=row["job_identity"],
        version=int(row["version"]),
        description_text=row["description_text"],
        content_sha256=row["content_sha256"],
        acquisition_method=row["acquisition_method"],
        source_url=row["source_url"],
        source_label=row["source_label"],
        acquired_at=row["acquired_at"],
        created_at=row["created_at"],
    )


def _attempt_from_row(row: sqlite3.Row) -> AcquisitionAttempt:
    warnings_raw = row["warnings_json"] or "[]"
    diagnostics_raw = row["diagnostics_json"] or "{}"
    try:
        warnings_value = json.loads(warnings_raw)
    except json.JSONDecodeError:
        warnings_value = []
    try:
        diagnostics_value = json.loads(diagnostics_raw)
    except json.JSONDecodeError:
        diagnostics_value = {}
    return AcquisitionAttempt(
        id=int(row["id"]),
        job_identity=row["job_identity"],
        status=row["status"],
        method=row["method"],
        original_url=row["original_url"],
        final_url=row["final_url"],
        completeness=row["completeness"],
        content_sha256=row["content_sha256"],
        description_text=row["description_text"],
        source_label=row["source_label"],
        warnings=tuple(str(value) for value in warnings_value if value),
        diagnostics=diagnostics_value if isinstance(diagnostics_value, dict) else {},
        description_version_id=row["description_version_id"],
        created_at=row["created_at"],
    )


def _ensure_column(connection: sqlite3.Connection, table_name: str, column_name: str, definition: str) -> None:
    columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table_name})").fetchall()}
    if column_name not in columns:
        connection.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")


def _timestamp(value: datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
