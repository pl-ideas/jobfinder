from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterator

from jobfinder.daily_jobs import DailyJobRecord, deduplicate_jobs, duplicate_key
from jobfinder.daily_storage import default_project_root, job_board_database_path, load_daily_jobs, parse_daily_database

_GENERATED_DATE_KEY = "generated_date"


def default_board_job_database_path() -> Path:
    return default_project_root() / "data" / "job-board.sqlite3"


def resolve_board_job_database_path(
    database_path: Path | None = None,
    output_dir: Path | None = None,
) -> Path:
    if database_path is not None:
        return database_path
    if output_dir is not None:
        return output_dir / "job-board.sqlite3"
    return default_board_job_database_path()


class BoardJobStore:
    """SQLite store for stage-1 board jobs. This is not the career-profile database."""

    def __init__(self, database_path: Path | None = None) -> None:
        self.database_path = database_path or default_board_job_database_path()

    def initialize(self) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS board_jobs (
                    dedupe_key TEXT PRIMARY KEY,
                    company_name TEXT NOT NULL,
                    job_title TEXT NOT NULL,
                    job_url TEXT NOT NULL,
                    application_url TEXT NOT NULL,
                    source TEXT NOT NULL,
                    location TEXT,
                    remote INTEGER,
                    salary TEXT,
                    date_posted TEXT,
                    date_discovered TEXT,
                    work_mode TEXT NOT NULL,
                    work_mode_evidence TEXT,
                    classification TEXT NOT NULL,
                    matched_skills TEXT NOT NULL,
                    excluded_skills_found TEXT NOT NULL,
                    exclusion_reason TEXT,
                    rank INTEGER NOT NULL,
                    rank_evidence TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS board_job_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    def list_jobs(self) -> list[DailyJobRecord]:
        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT company_name, job_title, job_url, application_url, source, location, remote,
                       salary, date_posted, date_discovered, work_mode, work_mode_evidence,
                       classification, matched_skills, excluded_skills_found, exclusion_reason,
                       rank, rank_evidence
                FROM board_jobs
                """
            ).fetchall()
        return deduplicate_jobs([_job_from_row(row) for row in rows])

    def generated_date(self) -> str | None:
        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM board_job_meta WHERE key = ?",
                (_GENERATED_DATE_KEY,),
            ).fetchone()
        if row is None:
            return None
        return str(row["value"])

    def merge(self, jobs: list[DailyJobRecord], *, generated_on: date | None = None) -> list[DailyJobRecord]:
        merged = deduplicate_jobs(self.list_jobs() + jobs)
        self.replace_all(merged, generated_on=generated_on or date.today())
        return merged

    def replace_all(self, jobs: list[DailyJobRecord], *, generated_on: date) -> None:
        self.initialize()
        rows = [_row_from_job(job.normalized(generated_on)) for job in jobs]
        with self._connect() as connection:
            connection.execute("DELETE FROM board_jobs")
            connection.executemany(
                """
                INSERT INTO board_jobs (
                    dedupe_key, company_name, job_title, job_url, application_url, source,
                    location, remote, salary, date_posted, date_discovered, work_mode,
                    work_mode_evidence, classification, matched_skills, excluded_skills_found,
                    exclusion_reason, rank, rank_evidence
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            connection.execute(
                """
                INSERT INTO board_job_meta (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (_GENERATED_DATE_KEY, generated_on.isoformat()),
            )

    def import_json_if_empty(self, json_path: Path | None = None) -> bool:
        path = json_path or job_board_database_path()
        if self.list_jobs() or not path.exists():
            return False
        payload = parse_daily_database(path)
        generated = payload.get("generatedDate")
        generated_on = date.fromisoformat(generated) if isinstance(generated, str) and generated else date.today()
        self.replace_all(load_daily_jobs(path), generated_on=generated_on)
        return True

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()


def _row_from_job(job: DailyJobRecord) -> tuple[object, ...]:
    remote = None if job.remote is None else int(job.remote)
    return (
        duplicate_key(job),
        job.companyName,
        job.jobTitle,
        job.jobUrl,
        job.applicationUrl,
        job.source,
        job.location,
        remote,
        job.salary,
        job.datePosted,
        job.dateDiscovered,
        job.workMode,
        job.workModeEvidence,
        job.classification,
        json.dumps(list(job.matchedSkills)),
        json.dumps(list(job.excludedSkillsFound)),
        job.exclusionReason,
        job.rank,
        json.dumps(list(job.rankEvidence)),
    )


def _job_from_row(row: sqlite3.Row) -> DailyJobRecord:
    remote = row["remote"]
    return DailyJobRecord(
        companyName=row["company_name"],
        jobTitle=row["job_title"],
        jobUrl=row["job_url"],
        applicationUrl=row["application_url"],
        source=row["source"],
        location=row["location"],
        remote=None if remote is None else bool(remote),
        salary=row["salary"],
        datePosted=row["date_posted"],
        dateDiscovered=row["date_discovered"],
        workMode=row["work_mode"],
        workModeEvidence=row["work_mode_evidence"],
        classification=row["classification"],
        matchedSkills=tuple(json.loads(row["matched_skills"])),
        excludedSkillsFound=tuple(json.loads(row["excluded_skills_found"])),
        exclusionReason=row["exclusion_reason"],
        rank=row["rank"],
        rankEvidence=tuple(json.loads(row["rank_evidence"])),
    )
