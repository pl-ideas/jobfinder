from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterator

from jobfinder.job_requirements import canonical_json
from jobfinder.job_descriptions import sha256_text


PROVIDER_JOB_SCHEMA_VERSION = "r5.2c.provider_jobs.v2"
JOB_STATUSES = {"queued", "running", "completed", "failed", "cancelled", "interrupted"}
TERMINAL_STATUSES = {"completed", "failed", "cancelled", "interrupted"}
AUTHORIZATION_STATUSES = {"issued", "consumed", "cancelled"}


class ProviderExecutionError(ValueError):
    pass


@dataclass(frozen=True)
class ProviderRequestJob:
    id: int
    request_id: str
    operation_type: str
    provider_id: str
    model_id: str | None
    idempotency_key: str
    authorization_id: str | None
    dependencies_json: dict[str, object]
    model_config_json: dict[str, object]
    status: str
    created_at: str
    started_at: str | None
    completed_at: str | None
    error_classification: str | None
    error_message: str | None
    usage_json: dict[str, object]
    estimated_cost_json: dict[str, object]
    result_kind: str | None
    result_id: int | None


@dataclass(frozen=True)
class EnqueueResult:
    job: ProviderRequestJob
    created_new_job: bool


class ProviderExecutionStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_execution_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            self._migrate_provider_request_jobs(connection)
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_request_jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    request_id TEXT NOT NULL UNIQUE,
                    operation_type TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT,
                    idempotency_key TEXT NOT NULL,
                    authorization_id TEXT UNIQUE,
                    dependencies_json TEXT NOT NULL,
                    model_config_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    error_classification TEXT,
                    error_message TEXT,
                    usage_json TEXT NOT NULL,
                    estimated_cost_json TEXT NOT NULL,
                    result_kind TEXT,
                    result_id INTEGER
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_request_authorizations (
                    authorization_id TEXT PRIMARY KEY,
                    operation_type TEXT NOT NULL,
                    provider_id TEXT NOT NULL,
                    model_id TEXT,
                    job_identity TEXT NOT NULL,
                    description_version_id INTEGER NOT NULL,
                    description_content_sha256 TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    dependencies_json TEXT NOT NULL,
                    model_config_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    request_id TEXT,
                    created_at TEXT NOT NULL,
                    consumed_at TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX IF NOT EXISTS provider_request_jobs_active_fingerprint
                ON provider_request_jobs(operation_type, provider_id, idempotency_key)
                WHERE status IN ('queued', 'running')
                """
            )
            connection.execute(
                """
                INSERT INTO provider_execution_meta (key, value)
                VALUES ('schema_version', ?)
                ON CONFLICT(key) DO NOTHING
                """,
                (PROVIDER_JOB_SCHEMA_VERSION,),
            )
            connection.execute(
                """
                UPDATE provider_execution_meta
                SET value = ?
                WHERE key = 'schema_version'
                """,
                (PROVIDER_JOB_SCHEMA_VERSION,),
            )

    def issue_authorization(
        self,
        *,
        operation_type: str,
        provider_id: str,
        model_id: str | None,
        job_identity: str,
        description_version_id: int,
        description_content_sha256: str,
        dependencies: dict[str, object],
        model_config: dict[str, object],
    ) -> str:
        self.initialize()
        authorization_id = f"auth-{uuid.uuid4()}"
        idempotency_key = _idempotency_key(operation_type, dependencies, model_config)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO provider_request_authorizations (
                    authorization_id, operation_type, provider_id, model_id,
                    job_identity, description_version_id, description_content_sha256,
                    idempotency_key, dependencies_json, model_config_json, status, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'issued', ?)
                """,
                (
                    authorization_id,
                    operation_type,
                    provider_id,
                    model_id,
                    job_identity,
                    description_version_id,
                    description_content_sha256,
                    idempotency_key,
                    canonical_json(dependencies),
                    canonical_json(model_config),
                    _timestamp(),
                ),
            )
        return authorization_id

    def enqueue(
        self,
        *,
        request_id: str,
        operation_type: str,
        provider_id: str,
        model_id: str | None,
        dependencies: dict[str, object],
        model_config: dict[str, object],
        authorization_id: str | None = None,
    ) -> EnqueueResult:
        if not request_id or not operation_type or not provider_id:
            raise ProviderExecutionError("Provider job requires request, operation, and provider identifiers.")
        self.initialize()
        idempotency_key = _idempotency_key(operation_type, dependencies, model_config)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = self._active_duplicate(connection, operation_type, provider_id, idempotency_key)
            if authorization_id:
                authorized = self._consume_authorization(
                    connection,
                    authorization_id=authorization_id,
                    operation_type=operation_type,
                    provider_id=provider_id,
                    idempotency_key=idempotency_key,
                    dependencies=dependencies,
                    model_config=model_config,
                    existing=existing,
                )
                if authorized is not None:
                    return EnqueueResult(authorized, False)
            if existing is not None:
                return EnqueueResult(existing, False)
            cursor = connection.execute(
                """
                INSERT INTO provider_request_jobs (
                    request_id, operation_type, provider_id, model_id, idempotency_key,
                    authorization_id, dependencies_json, model_config_json, status, created_at,
                    usage_json, estimated_cost_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, '{}', '{}')
                """,
                (
                    request_id,
                    operation_type,
                    provider_id,
                    model_id,
                    idempotency_key,
                    authorization_id,
                    canonical_json(dependencies),
                    canonical_json(model_config),
                    _timestamp(),
                ),
            )
            if authorization_id:
                connection.execute(
                    """
                    UPDATE provider_request_authorizations
                    SET status = 'consumed', request_id = ?, consumed_at = ?
                    WHERE authorization_id = ?
                    """,
                    (request_id, _timestamp(), authorization_id),
                )
            return EnqueueResult(self._get(connection, int(cursor.lastrowid)), True)

    def start_next(self) -> ProviderRequestJob | None:
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if self._running(connection) is not None:
                return None
            row = connection.execute(
                """
                SELECT id FROM provider_request_jobs
                WHERE status = 'queued'
                ORDER BY created_at, id
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            timestamp = _timestamp()
            connection.execute(
                """
                UPDATE provider_request_jobs
                SET status = 'running', started_at = ?
                WHERE id = ?
                """,
                (timestamp, int(row["id"])),
            )
            return self._get(connection, int(row["id"]))

    def complete(
        self,
        job_id: int,
        *,
        usage: dict[str, object] | None = None,
        estimated_cost: dict[str, object] | None = None,
        result_kind: str | None = None,
        result_id: int | None = None,
    ) -> ProviderRequestJob:
        return self._finish(
            job_id,
            status="completed",
            usage=usage or {},
            estimated_cost=estimated_cost or {},
            result_kind=result_kind,
            result_id=result_id,
        )

    def fail(self, job_id: int, *, classification: str, message: str) -> ProviderRequestJob:
        return self._finish(job_id, status="failed", classification=classification, message=_sanitize_error(message))

    def cancel(self, job_id: int) -> ProviderRequestJob:
        return self._finish(job_id, status="cancelled", classification="cancellation", message="Provider operation was cancelled.")

    def mark_interrupted_running(self) -> int:
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE provider_request_jobs
                SET status = 'interrupted',
                    completed_at = ?,
                    error_classification = 'interrupted',
                    error_message = 'Provider operation was interrupted before completion.'
                WHERE status = 'running'
                """,
                (_timestamp(),),
            )
            return int(cursor.rowcount)

    def latest_for_request(self, request_id: str) -> ProviderRequestJob | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute("SELECT id FROM provider_request_jobs WHERE request_id = ?", (request_id,)).fetchone()
            return None if row is None else self._get(connection, int(row["id"]))

    def list_jobs(self) -> tuple[ProviderRequestJob, ...]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute("SELECT id FROM provider_request_jobs ORDER BY id DESC").fetchall()
            return tuple(self._get(connection, int(row["id"])) for row in rows)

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

    def _finish(
        self,
        job_id: int,
        *,
        status: str,
        classification: str | None = None,
        message: str | None = None,
        usage: dict[str, object] | None = None,
        estimated_cost: dict[str, object] | None = None,
        result_kind: str | None = None,
        result_id: int | None = None,
    ) -> ProviderRequestJob:
        if status not in TERMINAL_STATUSES:
            raise ProviderExecutionError("Invalid terminal provider job status.")
        self.initialize()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = self._get(connection, job_id)
            if job.status in TERMINAL_STATUSES:
                return job
            connection.execute(
                """
                UPDATE provider_request_jobs
                SET status = ?, completed_at = ?, error_classification = ?, error_message = ?,
                    usage_json = ?, estimated_cost_json = ?, result_kind = ?, result_id = ?
                WHERE id = ?
                """,
                (
                    status,
                    _timestamp(),
                    classification,
                    message,
                    canonical_json(usage or {}),
                    canonical_json(estimated_cost or {}),
                    result_kind,
                    result_id,
                    job_id,
                ),
            )
            return self._get(connection, job_id)

    def _consume_authorization(
        self,
        connection: sqlite3.Connection,
        *,
        authorization_id: str,
        operation_type: str,
        provider_id: str,
        idempotency_key: str,
        dependencies: dict[str, object],
        model_config: dict[str, object],
        existing: ProviderRequestJob | None,
    ) -> ProviderRequestJob | None:
        row = connection.execute(
            "SELECT * FROM provider_request_authorizations WHERE authorization_id = ?",
            (authorization_id,),
        ).fetchone()
        if row is None:
            raise ProviderExecutionError("Provider authorization was not issued by this application session.")
        if row["operation_type"] != operation_type or row["provider_id"] != provider_id or row["idempotency_key"] != idempotency_key:
            raise ProviderExecutionError("Provider authorization does not match the current request.")
        if row["dependencies_json"] != canonical_json(dependencies) or row["model_config_json"] != canonical_json(model_config):
            raise ProviderExecutionError("Provider authorization payload changed.")
        if row["status"] == "consumed":
            request_id = row["request_id"]
            if not request_id:
                raise ProviderExecutionError("Provider authorization was consumed without a request reference.")
            consumed = self._get_by_request_id(connection, request_id)
            if consumed is None:
                raise ProviderExecutionError("Consumed provider authorization request could not be found.")
            return consumed
        if row["status"] != "issued":
            raise ProviderExecutionError("Provider authorization is no longer available.")
        if existing is not None:
            connection.execute(
                """
                UPDATE provider_request_authorizations
                SET status = 'consumed', request_id = ?, consumed_at = ?
                WHERE authorization_id = ?
                """,
                (existing.request_id, _timestamp(), authorization_id),
            )
            return existing
        return None

    def _get(self, connection: sqlite3.Connection, job_id: int) -> ProviderRequestJob:
        row = connection.execute("SELECT * FROM provider_request_jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise ProviderExecutionError("Provider job was not found.")
        return _job_from_row(row)

    def _get_by_request_id(self, connection: sqlite3.Connection, request_id: str) -> ProviderRequestJob | None:
        row = connection.execute("SELECT id FROM provider_request_jobs WHERE request_id = ?", (request_id,)).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _active_duplicate(
        self,
        connection: sqlite3.Connection,
        operation_type: str,
        provider_id: str,
        idempotency_key: str,
    ) -> ProviderRequestJob | None:
        row = connection.execute(
            """
            SELECT id FROM provider_request_jobs
            WHERE operation_type = ?
              AND provider_id = ?
              AND idempotency_key = ?
              AND status IN ('queued', 'running')
            ORDER BY id
            LIMIT 1
            """,
            (operation_type, provider_id, idempotency_key),
        ).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _running(self, connection: sqlite3.Connection) -> ProviderRequestJob | None:
        row = connection.execute(
            "SELECT id FROM provider_request_jobs WHERE status = 'running' ORDER BY id LIMIT 1"
        ).fetchone()
        return None if row is None else self._get(connection, int(row["id"]))

    def _migrate_provider_request_jobs(self, connection: sqlite3.Connection) -> None:
        table = connection.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'provider_request_jobs'").fetchone()
        if table is None:
            return
        sql = str(table["sql"] or "")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(provider_request_jobs)").fetchall()}
        has_old_status_unique = "UNIQUE(operation_type, provider_id, idempotency_key, status)" in sql
        if not has_old_status_unique and "authorization_id" in columns:
            return
        legacy_name = f"provider_request_jobs_legacy_{int(datetime.now(timezone.utc).timestamp())}"
        connection.execute(f"ALTER TABLE provider_request_jobs RENAME TO {legacy_name}")
        connection.execute(
            """
            CREATE TABLE provider_request_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL UNIQUE,
                operation_type TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                model_id TEXT,
                idempotency_key TEXT NOT NULL,
                authorization_id TEXT UNIQUE,
                dependencies_json TEXT NOT NULL,
                model_config_json TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                error_classification TEXT,
                error_message TEXT,
                usage_json TEXT NOT NULL,
                estimated_cost_json TEXT NOT NULL,
                result_kind TEXT,
                result_id INTEGER
            )
            """
        )
        connection.execute(
            f"""
            INSERT INTO provider_request_jobs (
                id, request_id, operation_type, provider_id, model_id, idempotency_key,
                dependencies_json, model_config_json, status, created_at, started_at,
                completed_at, error_classification, error_message, usage_json,
                estimated_cost_json, result_kind, result_id
            )
            SELECT id, request_id, operation_type, provider_id, model_id, idempotency_key,
                   dependencies_json, model_config_json, status, created_at, started_at,
                   completed_at, error_classification, error_message, usage_json,
                   estimated_cost_json, result_kind, result_id
            FROM {legacy_name}
            """
        )


class BackgroundProviderExecutor:
    def __init__(self, store: ProviderExecutionStore, runner: Callable[[ProviderRequestJob], tuple[dict[str, object], dict[str, object], str | None, int | None]]) -> None:
        self.store = store
        self.runner = runner
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start_once(self) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            job = self.store.start_next()
            if job is None:
                return False
            self._thread = threading.Thread(target=self._run, args=(job,), name="jobfinder-provider-operation", daemon=True)
            self._thread.start()
            return True

    def _run(self, job: ProviderRequestJob) -> None:
        try:
            usage, estimated_cost, result_kind, result_id = self.runner(job)
        except Exception as error:  # Background boundary converts arbitrary provider errors to sanitized state.
            classification = getattr(error, "classification", "application_validation_failure")
            try:
                self.store.fail(job.id, classification=str(classification), message=str(error))
            except Exception:
                # Startup recovery marks any still-running job interrupted; never let a worker exception kill the process.
                return
            return
        try:
            self.store.complete(job.id, usage=usage, estimated_cost=estimated_cost, result_kind=result_kind, result_id=result_id)
        except Exception as error:  # Background boundary converts arbitrary provider errors to sanitized state.
            try:
                self.store.fail(job.id, classification="provider_lifecycle_persistence_failure", message=str(error))
            except Exception:
                return


def _job_from_row(row: sqlite3.Row) -> ProviderRequestJob:
    return ProviderRequestJob(
        id=int(row["id"]),
        request_id=row["request_id"],
        operation_type=row["operation_type"],
        provider_id=row["provider_id"],
        model_id=row["model_id"],
        idempotency_key=row["idempotency_key"],
        authorization_id=row["authorization_id"] if "authorization_id" in row.keys() else None,
        dependencies_json=json.loads(row["dependencies_json"]),
        model_config_json=json.loads(row["model_config_json"]),
        status=row["status"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
        error_classification=row["error_classification"],
        error_message=row["error_message"],
        usage_json=json.loads(row["usage_json"]),
        estimated_cost_json=json.loads(row["estimated_cost_json"]),
        result_kind=row["result_kind"],
        result_id=row["result_id"],
    )


def _idempotency_key(operation_type: str, dependencies: dict[str, object], model_config: dict[str, object]) -> str:
    return sha256_text(canonical_json({"operation_type": operation_type, "dependencies": dependencies, "model_config": model_config}))


def _sanitize_error(message: str) -> str:
    compact = " ".join(message.split())
    if len(compact) > 400:
        return compact[:397] + "..."
    return compact


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
