# JobFinder Progress

## Current phase

Milestone 0 is accepted. Milestone 1 is implemented and provisionally reviewed. The corrections for resume reconciliation, bulk approval, and context-specific claim eligibility are in the working tree. Milestone 1 is not finally accepted. Milestone 2 has not started.

HEAD remains `93aa6056008bbef1382c6ee9ee196fad8ef71d5a` on `main`. Milestone 0 and Milestone 1 are not committed.

## What already exists

Verified in source and in the 2026-11-29 audit:

- Python 3.11 CLI for Remotive fetch into SQLite, with keyword filters.
- Four-stage JSON discovery for public boards and company career pages, with skill classification, keyword rank, and employer lead filters.
- Hand-written master resume and skill notes under `Documentation/`.
- Discovery snapshots under `Job Database/`, last generated 2026-08-19.
- `Source/tests/test_daily_discovery.py`.
- Milestone 1 career profile package at `Source/jobfinder/profile/`, with a private database at `data/jobfinder.sqlite3`. Discovery ranking still reads the markdown resume.
- A localhost results page at `python -m jobfinder.cli ui`. It lists stage-1 jobs and can rerun the no-auth board scan. Milestone 7, the review UI, is still not started.

Company-career discovery is implemented. `Documentation/Goal.md` still lists automatic applying as a non-goal. That non-goal remains in force.

## Approved roadmap

Each milestone needs implementation, tests, documentation, and human review before the next one starts. Status below is the state after Milestone 1 implementation.

| Milestone | Scope | Status |
| --- | --- | --- |
| M0 | Repository privacy and data protection | Accepted |
| M1 | Structured career profile and verification | Corrections implemented, awaiting final review |
| M2 | Job description intake and requirements extraction | Not started |
| M3 | Candidate fit and evidence analysis | Not started |
| M4 | Tailored resume generation and integrity validation | Not started |
| M5 | Independent AI screening and resume refinement | Not started |
| M6 | DOCX and PDF export | Not started |
| M7 | Local web application | Not started |
| M8 | Discovery pipeline integration | Not started |
| M9 | Application management | Not started |
| M10 | Application outcome analysis | Not started |

Milestones 0 through 5 are the approved MVP. Milestones 6 through 10 are approved direction and are outside the MVP.

The earlier proposal milestone that would change discovery ranking inputs is withdrawn. Discovery ranking stays on the current markdown keyword behavior.

No production model provider is selected. Later milestones may use a fake client, a manual prompt-and-response exchange with an external assistant, or a direct API. Provider SDKs, credentials, and paid calls are not part of Milestone 0 or Milestone 1.

## Milestone acceptance criteria

### M0 — Repository privacy and data protection

- A root `.gitignore` exists.
- Future private data under `data/`, new local databases, generated resumes, AI transcripts, and credential files are ignored.
- Tracked resume and discovery files stay tracked.
- The master resume and discovery behavior are unchanged.
- Architecture, progress, proposal, and context documents match the approved decisions.
- The existing unit tests pass.
- No resume-intelligence feature is added.

Review result: accepted.

### M1 — Structured career profile and verification

- A private profile store distinguishes career-wide skills from employer-specific experience.
- Imported resume facts start as `supported_by_master_resume` and are not generation-eligible.
- Candidate-confirmed supplements record Git, on-call, GitHub Actions, MCP, AI agents, and tool calling without inventing employers, dates, or metrics.
- The master resume file is not modified.
- Discovery ranking code is not modified.

Review result: provisional acceptance, with corrections required before final acceptance. Those corrections are implemented in the working tree and are awaiting review.

Verified on 2026-11-29:

- Database: `data/jobfinder.sqlite3`, schema version 2. Git ignores it.
- Import of `Documentation/current-resume.md`: 10 employment records, 26 career-wide skills, 71 experience rows before supplements, 95 after supplements.
- Supplements created: 24. Re-applying them creates 0.
- Validation errors: 0. Seven overlapping month ranges are reported as information, not failures.
- `python -m unittest tests.test_daily_discovery tests.test_career_profile`: 75 tests ran, 75 passed, 0 failed, 0 skipped. The discovery module remains 58 tests.
- Master resume bytes were unchanged by import, supplement application, and validation.

Correction status:

- The repository contains one resume, `Documentation/current-resume.md`. The reported ChatGPT resume is not stored locally and was not reconstructed.
- Bulk approval can preview or explicitly approve one source hash, all eligible imported records, or one employer. Rejected rows and rows from a different hash are not approved.
- Claim eligibility is separate for professional profile, technical expertise, employer experience, and independent projects.
- The real career profile has not received a bulk approval.

### M2 — Job description intake and requirements extraction

- A person can import a full job description without changing discovery JSON.
- Required and preferred qualifications are stored separately.
- Resume generation cannot start until the person accepts the extracted requirements.

### M3 — Candidate fit and evidence analysis

- Fit uses verified role-scoped evidence.
- A career-wide skill hit is not treated as experience at a named employer.
- Gaps are reported before a resume is generated.

### M4 — Tailored resume generation and integrity validation

- A job-specific resume is stored as a new version.
- Employer names, titles, and dates come from verified profile rows.
- Unsupported claims are blocked.
- The writer refuses `Documentation/current-resume.md`.
- Human approval is required before a version is application-ready.

### M5 — Independent AI screening and resume refinement

- Screening is a separate step from generation and is stored as a simulated assessment.
- A favorable screen cannot approve a blocked resume.
- Refinement creates a new version and runs the integrity gate again.
- Screening and refinement history is kept with the resume versions.

### M6 — DOCX and PDF export

- Export reads an approved version.
- Markdown remains available from M4.
- Export does not change the master resume.

### M7 — Local web application

- A localhost interface reviews gaps, flags, and approval.
- Approval uses the same rules as the CLI.

### M8 — Discovery pipeline integration

- Discovery records can be imported when a full description is available.
- Stage JSON and keyword ranking behavior stay intact except for an explicitly reviewed additive change.

### M9 — Application management

- A local record can point at one approved resume version.
- The application does not submit applications to employers.

### M10 — Application outcome analysis

- Local outcomes such as responses, interviews, and decisions can be recorded and reviewed.
- Outcome analysis does not submit applications and does not change discovery ranking.
- Detailed measures for this milestone still need review before implementation.

## Milestone 0 verification

Checked on 2026-11-29 without creating private or credential files:

- `git check-ignore` matches `data/jobfinder.sqlite3`, `data/exports/tailored-resume.md`, `data/ai-history/interaction.json`, `.env`, and `Source/jobfinder.sqlite3`.
- The same check does not match `Documentation/current-resume.md`, the four `Job Database/` snapshots, discovery source, or tests.
- `git ls-files` still lists the master resume, `Job Database/01-job-board-results/jobs.json`, and the already tracked bytecode under `Source/jobfinder/__pycache__/`.
- Ignore rules do not remove those tracked paths and do not rewrite history. Copies already in Git remain in history.
- `python -m unittest tests.test_daily_discovery` from `Source/`: 58 tests ran, 58 passed, 0 failed, 0 skipped.

## Notes

Update this file when a milestone review finishes or when implementation status changes. Feature design stays in the architecture proposal. Do not start Milestone 2 until Milestone 1 is accepted.
