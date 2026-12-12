from __future__ import annotations

SCHEMA_VERSION = 2

SCHEMA_V1 = """
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL,
    description TEXT NOT NULL
);

CREATE TABLE import_runs (
    id TEXT PRIMARY KEY,
    source_path TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    warnings_json TEXT NOT NULL
);

CREATE TABLE identity (
    id TEXT PRIMARY KEY,
    person_name TEXT NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    source_text TEXT NOT NULL,
    protected INTEGER NOT NULL DEFAULT 0,
    import_key TEXT NOT NULL UNIQUE,
    CHECK (verification_status IN (
        'supported_by_master_resume',
        'candidate_confirmed',
        'pending_verification',
        'rejected'
    )),
    CHECK (evidence_source IN ('master_resume', 'candidate_confirmation'))
);

CREATE TABLE profile_links (
    id TEXT PRIMARY KEY,
    identity_id TEXT NOT NULL REFERENCES identity(id),
    label TEXT NOT NULL,
    url TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    protected INTEGER NOT NULL DEFAULT 0,
    import_key TEXT NOT NULL UNIQUE
);

CREATE TABLE contact_details (
    id TEXT PRIMARY KEY,
    identity_id TEXT NOT NULL REFERENCES identity(id),
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    protected INTEGER NOT NULL DEFAULT 0,
    import_key TEXT NOT NULL UNIQUE
);

CREATE TABLE employment (
    id TEXT PRIMARY KEY,
    employer_name TEXT NOT NULL,
    job_title TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    date_precision TEXT NOT NULL,
    date_text TEXT NOT NULL,
    verification_status TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    source_text TEXT NOT NULL,
    protected INTEGER NOT NULL DEFAULT 0,
    import_key TEXT NOT NULL UNIQUE,
    CHECK (length(trim(employer_name)) > 0),
    CHECK (length(trim(job_title)) > 0),
    CHECK (verification_status IN (
        'supported_by_master_resume',
        'candidate_confirmed',
        'pending_verification',
        'rejected'
    )),
    CHECK (evidence_source IN ('master_resume', 'candidate_confirmation')),
    CHECK (date_precision = 'month')
);

CREATE TABLE experience (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    employment_id TEXT REFERENCES employment(id),
    verification_status TEXT NOT NULL,
    evidence_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    source_text TEXT NOT NULL,
    date_start TEXT,
    date_end TEXT,
    date_text TEXT,
    notes TEXT,
    protected INTEGER NOT NULL DEFAULT 0,
    import_key TEXT NOT NULL UNIQUE,
    CHECK (scope IN ('employment', 'career_wide', 'independent', 'unresolved')),
    CHECK (category IN (
        'responsibility',
        'technology',
        'architecture',
        'business_domain',
        'leadership',
        'mentorship',
        'collaboration',
        'production_operations',
        'achievement',
        'metric',
        'skill'
    )),
    CHECK (verification_status IN (
        'supported_by_master_resume',
        'candidate_confirmed',
        'pending_verification',
        'rejected'
    )),
    CHECK (evidence_source IN ('master_resume', 'candidate_confirmation')),
    CHECK (
        (scope = 'employment' AND employment_id IS NOT NULL)
        OR (scope <> 'employment' AND employment_id IS NULL)
    )
);

CREATE TABLE technologies (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version_text TEXT
);

CREATE UNIQUE INDEX technologies_name_version ON technologies (name, ifnull(version_text, ''));

CREATE TABLE experience_technologies (
    experience_id TEXT NOT NULL REFERENCES experience(id),
    technology_id TEXT NOT NULL REFERENCES technologies(id),
    source_text TEXT NOT NULL,
    PRIMARY KEY (experience_id, technology_id)
);

CREATE INDEX employment_dates ON employment (start_date, end_date);
CREATE INDEX experience_employment ON experience (employment_id);
CREATE INDEX experience_scope ON experience (scope, verification_status);
"""

SCHEMA_V2_TABLES = """
ALTER TABLE identity ADD COLUMN source_sha256 TEXT;
ALTER TABLE identity ADD COLUMN verified_at TEXT;
ALTER TABLE identity ADD COLUMN approval_scope TEXT;
ALTER TABLE identity ADD COLUMN approved_source_sha256 TEXT;

ALTER TABLE employment ADD COLUMN source_sha256 TEXT;
ALTER TABLE employment ADD COLUMN verified_at TEXT;
ALTER TABLE employment ADD COLUMN approval_scope TEXT;
ALTER TABLE employment ADD COLUMN approved_source_sha256 TEXT;

ALTER TABLE experience ADD COLUMN source_sha256 TEXT;
ALTER TABLE experience ADD COLUMN verified_at TEXT;
ALTER TABLE experience ADD COLUMN approval_scope TEXT;
ALTER TABLE experience ADD COLUMN approved_source_sha256 TEXT;

CREATE TABLE verification_approvals (
    id TEXT PRIMARY KEY,
    approved_at TEXT NOT NULL,
    approval_scope TEXT NOT NULL,
    source_path TEXT,
    source_sha256 TEXT,
    employment_id TEXT,
    experience_id TEXT,
    record_count INTEGER NOT NULL,
    authorization_text TEXT NOT NULL,
    CHECK (approval_scope IN ('individual', 'employer', 'import')),
    CHECK (record_count >= 0)
);
"""
