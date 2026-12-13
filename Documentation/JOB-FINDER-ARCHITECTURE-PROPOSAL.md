# Job Finder Architecture Proposal

Status: approved on 2026-11-29 with the adjustments in section 19. Milestone 0 is accepted. Milestone 1 is implemented in the working tree and is waiting for review. Milestones 2 through 10 are not started.  
Date: 2026-11-29. Approval recorded in the same working tree.  
Baseline: `Documentation/JOB-FINDER-CONTEXT.md` and commit `93aa6056008bbef1382c6ee9ee196fad8ef71d5a` on `main`.  
`Documentation/Architecture.md` and `Documentation/Progress.md` now separate existing behavior from this approved plan. Where an older sentence in this proposal disagrees with section 19, section 19 wins.

Labels used below:

- **Verified** — observed in the current source, tests, or stored files.
- **Approved** — a decision accepted on 2026-11-29. It is not application behavior unless a milestone has implemented it.
- **Recommendation** — a design detail that is still the working approach inside an approved direction.
- **Assumption** — a planning premise that still needs confirmation.

## 1. Executive summary

Job Finder should grow into a local, single-user resume intelligence platform without rewriting the discovery pipeline that already works. Discovery keeps writing its JSON stages. A new application layer, beside that pipeline, owns the career profile, imported job descriptions, evaluations, resume versions, and later application records.

The approved MVP is milestones 0 through 5: privacy rules, a verified role-scoped profile, a pasted job description with accepted requirements, an evidence report, an integrity-gated resume version, and independent simulated screening with bounded refinement. DOCX, PDF, a local web UI, discovery import, application tracking, and outcome analysis come after that MVP.

**Approved direction:**

- Keep Python 3.11, the existing CLI discovery commands, and the current keyword-ranking behavior.
- Add new packages for profile, job descriptions, resume integrity, evaluation, and a provider-neutral model client. No provider SDK is installed in Milestone 0.
- Use a new local SQLite database under `data/` as the system of record for resume intelligence. Leave the discovery JSON files and the Remotive SQLite path in place. The `data/` directory is gitignored and has not been created.
- Drive the workflow with ordinary Python functions and human gates. Do not add an autonomous agent framework.
- Treat `Documentation/current-resume.md` as read-only input for generators. Job-specific resumes are new versions in private storage.
- Require verification before a technology, responsibility, or achievement is associated with an employer. Career-wide skills are not employer evidence.
- Require human acceptance of extracted requirements before generation, and human approval before a resume is application-ready.
- Preserve resume versions and evaluation history.
- Label every model screening result as a simulated assessment. Keep the existing keyword `rank` as a discovery score.
- Do not implement automated application submission.

## 2. Current architecture assessment

### Verified baseline

The running application is one local Python process with no web UI, accounts, scheduler, or model client. Runtime dependencies in `Source/pyproject.toml` are empty. HTTP uses the standard library.

Two pipelines do not share a store:

| Pipeline | Model | Store | Description retained |
| --- | --- | --- | --- |
| `fetch` (Remotive) | `JobPosting` in `Source/jobfinder/models.py` | SQLite table `jobs` via `Source/jobfinder/storage.py` | Yes, on `JobPosting.description` and the `description` column |
| Board and company discovery | `DailyJobRecord` in `Source/jobfinder/daily_jobs.py` | `Job Database/01-job-board-results/jobs.json` and `04-matched-company-jobs/verified-jobs.json` | No. Description text is used in memory and dropped |

`DailyJobRecord` persists company, title, URLs, location, salary text, work mode, a short evidence snippet, keyword classification, and keyword rank. It has no description field. The committed stage files from 2026-08-19 match that shape. Tailoring those stored jobs from disk is not possible until the description is imported or fetched again.

Discovery classification (`Source/jobfinder/skill_matching.py`) and ranking (`Source/jobfinder/job_ranking.py`) read markdown bullets from `Documentation/current-skills.md`, `Documentation/job-exclusions.md`, and `Documentation/current-resume.md`. They do not parse employer headings, titles, or dates. `current-skills.md` is a career-wide inventory. A skill hit is not evidence that a named employer used that skill.

`Documentation/current-resume.md` is the only resume. It is hand-written markdown: identity, summary, competency bullets, and one section per employer with a title line, a date line, and achievement bullets. The generator-relevant structure is visible to a person and is not a data model. The file is committed to a GitHub remote (`origin` `https://github.com/pl-ideas/jobfinder.git`).

Keyword `rank` is an integer from 1 to 10 computed from term overlap. It is not an employer ATS result. EXCLUDE jobs are dropped before JSON save. Employer-name filtering in `Source/jobfinder/employer_exclusions.py` is a lead-quality rule for discovered companies. It must not be applied to the candidate's own employment history. Waypath Consulting is a real role in the master resume and would match the discovery exclusion vocabulary.

`Documentation/Goal.md` already lists automatic applying and mutating third-party systems as non-goals. This proposal keeps those non-goals.

### What is strong enough to keep

- Source adapters and stage orchestration for boards and company careers.
- Stage JSON merge, company-plus-title dedupe, and the CLI commands documented in `Documentation/run-commands.md`.
- Deterministic keyword classification as a discovery filter, with its existing tests.
- The standard-library HTTP and HTML extraction helpers, including `html_to_text()`.
- The unittest style that uses temp files and fake fetchers so tests do not call the network.

### What cannot carry resume intelligence

- The markdown skill list as an evidence ledger.
- `rank`, `matchedSkills`, and `workModeEvidence` as a job-description substitute.
- A single shared "job" type forced onto both pipelines before the resume path works.
- Any design that writes a tailored resume back to `Documentation/current-resume.md`.

`Documentation/Progress.md` records the approved milestone roadmap. Company-career stages are implemented. Discovery ranking is frozen by the 2026-11-29 approval.

## 3. Proposed target architecture

**Recommendation.** Add a resume-intelligence core next to discovery. Discovery remains a producer of leads. The new core is the system of record for descriptions, profile evidence, resume versions, and reviews.

```text
Discovery CLI (existing, unchanged at first)
    JSON stages and Remotive SQLite
            |
            | optional import adapters (later milestones)
            v
Job description store  <----  manual paste / text file (first milestone)
            |
            v
Requirement extraction  (model call, schema-validated)
            |
            v
Career profile (role-scoped evidence, private)
            |
            +--> deterministic fit and gap report
            |
            v
Resume draft generator  (model call returns structured claims)
            |
            v
Integrity gate  (deterministic; blocks bad claims)
            |
            v
Simulated screening  (separate model call; cannot approve)
            |
            v
Bounded refinement  (new version each pass; gate runs again)
            |
            v
Human approval
            |
            +--> Markdown, then DOCX and PDF
            +--> application record pointing at the approved version
```

Control stays in application code. Each box is a function with typed inputs and stored outputs. A model is called only inside the boxes marked as model calls. Validators do not call a model.

Proposed runtime boundaries:

| Boundary | Responsibility |
| --- | --- |
| Discovery | Existing fetch and stage commands. No resume writes. |
| Profile | Authoritative employment, personal work, and career-wide skills, with verification status. |
| Job descriptions | Full text plus source metadata, independent of which pipeline found the job. |
| Requirements | Required and preferred qualifications extracted from one description version. |
| Fit | Which requirements have role-scoped evidence, and which are gaps. |
| Resume versions | Structured drafts, rendered text, claim-to-evidence links, approval state. |
| Integrity | Employer, title, dates, technology evidence, historical availability, unconfirmed flags. |
| Simulated screening | A second model opinion over the job text and the rendered resume. |
| Export | Render an approved version to a file. |
| Applications | Local status and the link to one approved resume version. Later. |
| Model gateway | One interface, fixture implementation for tests, real provider behind configuration. |
| Interfaces | CLI first. Local web review later. Both call the same services. |

**Assumption.** One person uses this on one machine. No multi-user auth is required for the milestones in this proposal.

## 4. Functional domain boundaries

### Job Discovery

Owns board adapters, company-career stages, keyword classification, keyword rank, employer lead filters, and the current JSON stage files.

It may later copy a posting into the job-description store. It does not extract qualifications, generate resumes, or record applications.

Stay unchanged until a specific milestone says otherwise: `discovery.py`, `sources/web_boards.py`, `sources/remotive.py`, `company_careers.py`, `daily_jobs.py`, `daily_storage.py`, `skill_matching.py`, `job_ranking.py`, `employer_exclusions.py`, `filters.py`, `storage.py`, and the existing CLI discovery commands.

### Career Profile

Owns identity, employment history, role-scoped technologies and achievements, personal or independent technical work, and career-wide skills. Verification status lives here.

This domain is the only source a generator may use for employer names, titles, dates, and technology claims. The discovery skill file remains a keyword list for job search until a later, explicit decision points discovery at the profile.

### Job Evaluation

Owns requirement extraction, coverage of required and preferred items, and the evidence map from a requirement to profile records. Discovery `classification` and `rank` stay in the discovery domain. Evaluation results are a different record type.

### Resume Intelligence

Owns structured drafts, integrity, simulated screening, refinement versions, human approval, and export. It reads the profile and the evaluation. It writes only under the private resume-version store.

### Application Management

Owns a local application record: which job, which approved resume version, status, and notes. It does not submit applications to employers. That remains a non-goal unless a future decision explicitly changes `Documentation/Goal.md`.

Domain rule: discovery modules do not import resume or model modules. Resume modules do not call board scrapers. Import adapters are the only place that reads a `DailyJobRecord` or a `JobPosting` and writes a job description.

## 5. Proposed repository structure

**Recommendation.** Add new packages beside the current modules. Do not move discovery files in the first milestones. A move would churn imports and tests without helping the manual resume path.

Future layout, after the milestones that need each directory:

```text
Source/jobfinder/
├── cli.py                      Existing commands kept. New subcommands added.
├── models.py                   Existing Remotive model. Leave it.
├── storage.py                  Existing Remotive SQLite. Leave it.
├── daily_jobs.py               Existing discovery record. Leave it.
├── daily_storage.py            Existing JSON stages. Leave it.
├── discovery.py
├── company_careers.py
├── skill_matching.py
├── job_ranking.py
├── employer_exclusions.py
├── filters.py
├── sources/                    Existing adapters.
├── profile/                    New. Career profile model and repository.
├── jobs/                       New. Unified description, importers, requirements.
├── evaluation/                 New. Fit, gaps, rubric, deterministic checks.
├── resume/                     New. Drafts, integrity, render, approval, export.
├── applications/               New, later. Local application records.
├── ai/                         New. Client protocol, fake client, usage log.
│   └── providers/              New, when a real provider is approved.
└── prompts/                    New. Versioned templates and JSON schemas.

Source/tests/
├── test_daily_discovery.py     Existing. Keep.
├── profile/
├── jobs/
├── evaluation/
├── resume/
└── ai/

Documentation/
├── JOB-FINDER-CONTEXT.md
├── JOB-FINDER-ARCHITECTURE-PROPOSAL.md
├── current-resume.md           Read-only master narrative until a migration is approved.
├── current-skills.md           Still used by discovery ranking.
└── schemas/                    New. Published schemas and a synthetic profile example.

data/                           Approved private directory. Ignored by .gitignore. Not created in Milestone 0.
├── jobfinder.sqlite3           Future resume-intelligence database. Not the Remotive file.
├── exports/
└── ai-history/                 Optional file spill for large payloads. Prefer SQLite rows.
```

| Existing area | Proposal |
| --- | --- |
| Discovery modules and stage JSON | Unchanged through the manual-resume MVP. |
| `current-resume.md` and `current-skills.md` | Remain where they are. Generators do not write them. |
| `Job Database/` | Remain the discovery working set. |
| Remotive `JobStore` | Unchanged. A later importer may read it. |
| New domain packages | Added only when a milestone needs them. |
| Eventual grouping of discovery modules into a subpackage | Optional cleanup after resume intelligence is stable. Not part of the MVP. |

Private operational data, credentials, generated resumes, and model transcripts do not belong under `Documentation/` or `Source/`. Schemas, prompt templates, and a fake profile used in tests do.

**Verified after Milestone 0.** The root `.gitignore` ignores `data/`, local SQLite files, credential files, virtual environments, and Python caches. It does not untrack `Documentation/current-resume.md`, `Job Database/`, or the bytecode already in the index. Those bytecode files remain tracked until a later, explicit untrack decision. Ignore rules do not rewrite Git history.

## 6. Career profile data model

**Recommendation.** Store a structured profile in the new SQLite database. Build the first profile by a human-reviewed transcription of `Documentation/current-resume.md`, plus explicit technology rows a person confirms. Do not auto-promote competency bullets or `current-skills.md` into employer experience.

### Professional identity

| Field | Purpose |
| --- | --- |
| `person_name` | Display name. Verified present in the master resume heading. |
| `headline` | Target line under the name. |
| `summary_notes` | Approved facts the summary may draw from. |
| `profile_version` | Increments when the person edits the profile. Resume versions record which profile version they used. |

### Employment history

One row per role. The authoritative strings are copied into generated resumes and are not rewritten by a model.

| Field | Purpose |
| --- | --- |
| `id` | Stable id. Claims reference it. |
| `employer_name` | Exact employer label the person accepts on a resume. |
| `title` | Job title for that role. |
| `start_date`, `end_date` | Month precision is enough (`YYYY-MM`). Open-ended current roles use a null end date plus a flag. |
| `verification_status` | See the Milestone 1 statuses below. |
| `source_note` | Where the row came from, such as the master resume section. |

The master resume's date lines are prose (`Dec 2025 – June 2026`). Parsing them into month fields is a transcription step a person checks. **Assumption:** month precision is acceptable. Exact days are not in the source document.

Child collections, each with its own id and `verification_status`:

| Collection | Examples from the master resume | Rule |
| --- | --- | --- |
| Responsibilities | Ongoing duties stated for that employer | May be shortened in wording. May not move to another employer. |
| Achievements | Bullets under that employer | Wording may be edited. The underlying fact stays tied to this role. |
| Metrics | Figures already stated, such as a portal value or an uptime figure | A metric can appear only if its achievement id is verified. The model may not invent a number. |
| Technologies | Tools named in that role's bullets, with optional version | Angular 7 on one role is not Angular on every role. |
| Projects | Named efforts inside the role | Optional. Use when one role contains distinct efforts. |
| Leadership | Architecture ownership, incident lead, migration lead | Must cite a verified achievement or responsibility on that role. |
| Collaboration | Work with platform, content, or partner teams when the source bullet says so | Same citation rule. |

`verification_status` values implemented in Milestone 1:

- `supported_by_master_resume` — the text appears in `Documentation/current-resume.md`. This is not an external verification and it is not candidate confirmation. These rows are not eligible for resume generation.
- `candidate_confirmed` — the candidate explicitly confirmed the fact. Evidence source stays independent. Eligibility depends on scope and claim destination. A confirmed fact with unresolved scope can support a professional profile or technical expertise claim when its wording does not assert an employer or an independent project. It is not an employer claim and it is not an independent-project claim.
- `pending_verification` — stored for later review. Import does not create this status.
- `rejected` — must not be used. A later import does not clear a rejection.

The earlier sketch that used only `verified` and `unconfirmed` is superseded by these four statuses. `jobfinder.profile.validate.technology_release_date_findings` is the unused integration point for historical technology checks.

### Career-wide skills

Separate table. Fields: `id`, `name`, `category`, `verification_status`. No `employer_id`.

These rows may influence which jobs are worth opening and which summary themes are fair. They must not produce a bullet of the form "{Employer}: used {skill}" unless a technology, achievement, or responsibility on that employer already says so.

**Verified reason for the split.** `skill_matching.py` loads skills from the career-wide markdown inventory and never attaches them to the employer headings in `current-resume.md`.

### Personal and independent experience

Separate table: `id`, `label`, `kind` (`personal_project`, `independent_study`, `open_source`, or `other`), date range, technologies, achievements, `verification_status`.

Rendered output must show this work as personal or independent. It must not be placed under an employer heading.

### Technology versions and historical availability

A technology row stores `name`, optional `version`, optional `version_note` (for ranges such as "Angular 7–14" or "AngularJS"), and the parent role or personal-experience id.

A small local catalog, maintained by the person, may store `name` and `earliest_known_date` for technologies that matter to this profile. The catalog is incomplete by design.

Integrity rules:

- A claim that names a technology on a role is allowed when that role has a `verified` technology row for it.
- A claim that names a technology with no row on that role is an unsupported claim, even if the career-wide skill list contains it.
- If the catalog says the technology was not publicly available before the role start, the claim is blocked or flagged even when a row exists. That catches a bad row.
- If the catalog has no entry, the result is `not_checked`, which is a review flag. Absence of a catalog row is not approval.

**Assumption.** The catalog will be a short curated list, not a general technology-history database.

### Profile and the master markdown

During the transition, two representations exist:

- `Documentation/current-resume.md` remains the human narrative and the file discovery ranking still reads.
- The structured profile is what resume generation reads.

They can diverge. The profile store should record `source_document` and `source_heading` for each role so a person can see which markdown section was transcribed. A later milestone can diff them. This proposal does not make the structured profile overwrite the markdown, and it does not make the markdown overwrite a verified profile row automatically.

## 7. Job description data model

**Recommendation.** Introduce one `job_descriptions` record in the new database. Discovery files stay as they are. Importers copy into this record.

### Core fields

| Field | Purpose |
| --- | --- |
| `id` | Local id. |
| `origin` | `manual`, `discovery_json`, `remotive_sqlite`, or a future source name. |
| `origin_key` | Stable pointer: file-job URL, SQLite `stable_key`, or a content hash for manual paste. |
| `employer_name` | Hiring employer as stated by the posting. This is not a profile employer. |
| `job_title` | Posting title. |
| `location`, `work_mode`, `salary_text` | Optional facts from the source. |
| `source_url`, `application_url` | Optional links. |
| `description_text` | Full description as imported. Required for evaluation and generation. |
| `description_format` | `plain_text`, `markdown`, or `html_stripped`. |
| `content_hash` | Hash of the normalized description, so a re-import of the same text is detectable. |
| `imported_at` | Timestamp. |
| `discovery_classification`, `discovery_rank` | Optional copies of the discovery fields. Informational. Not fit scores. |

Requirements are a child table, not free text stuffed back onto the discovery JSON:

| Field | Purpose |
| --- | --- |
| `id` | Referenced by coverage results. |
| `job_description_id` | Parent. |
| `kind` | `required` or `preferred`. Unknown weight is stored as `unspecified` and treated as a review item, not silently as required. |
| `statement` | Short qualification statement. |
| `evidence_quote` | Span from `description_text` that supports the statement. |
| `extractor` | `model` plus prompt version, or `manual`. |
| `review_status` | `unreviewed`, `accepted`, or `rejected` by the person. |

Extraction writes these rows. The person can correct them before generation. Generation uses accepted rows. If none have been reviewed, the MVP may proceed with `unreviewed` rows and must show that fact on the draft. **Open decision:** whether the first useful version blocks generation until the person accepts the requirement list. Section 19 recommends blocking, because a bad extraction steers the whole resume.

### How full text is retained without disrupting discovery

**Verified.** `JobPosting` already has `description`. `DailyJobRecord.to_json_dict()` does not. Stage merge rewrites the JSON file from the dataclass. Adding a field to the dataclass later changes the written schema for every subsequent save.

**Recommendation.**

1. For the MVP, full text enters only through manual import into `job_descriptions`. Discovery code stays untouched.
2. When discovery import is built, the importer reads a `DailyJobRecord` and, if no description is available, refuses to create an evaluable job and asks for a paste or a refetch. It still stores the URL and rank as context.
3. A later discovery enhancement may add an optional description field to `DailyJobRecord` and to the JSON writer. Old files keep loading because `_job_from_json()` already uses `.get()` for fields. New scans would then retain text. That change should be its own milestone, with a test that old JSON without the field still loads and that stage dedupe keys stay company-plus-title.
4. Remotive import reads the existing `description` column from whatever SQLite file `fetch` created. It does not change `JobStore` upsert behavior. No Remotive database is in the repository today.

Do not switch discovery over to the new database as part of adding descriptions. The stage files are the operational output reviewers already have.

### Future sources

A new origin value and a small importer function are enough. The importer's job is to fill `job_descriptions` and stop. Requirement extraction does not know whether the text was pasted, scraped, or returned by an API.

## 8. Resume generation workflow

**Recommendation.** Generate a structured document, then render it. The model does not write the master file and does not write the export file directly.

### Steps

1. Load the job description and its accepted requirements.
2. Load profile rows in `verified` status. Load `unconfirmed` rows only for the gap report, not as usable facts.
3. Build an evidence packet: each requirement, the role ids and technology or achievement ids that support it, and the gaps. This step is deterministic.
4. Call the model with the packet, the identity fields, and a versioned prompt. The requested output is JSON: summary lines and role blocks.
5. Validate the JSON against the schema. On failure, store the failed attempt and stop. Do not render a partial approved resume.
6. Run the integrity gate (section 9). A failing gate stores the version as `blocked`.
7. Render Markdown from the structured version for review.
8. Optionally run simulated screening and a bounded refinement loop. Each refinement creates a new version and passes the gate again.
9. The person approves one version.
10. Export copies the rendered form of that version. Approval does not edit the profile or the master resume.

### Structured resume version

| Field | Purpose |
| --- | --- |
| `id`, `parent_version_id` | Chain of drafts. |
| `job_description_id` | Which posting. |
| `profile_version` | Which profile snapshot. |
| `prompt_version`, `model_id` | Trace. |
| `status` | `draft`, `blocked`, `ready_for_review`, `approved`, `rejected`, `superseded`. |
| `roles` | Copies of `employer_name`, `title`, `start_date`, `end_date` from the profile. The model supplies bullet text only. |
| `claims` | `{ text, role_id or personal_experience_id, evidence_ids[], kind }`. |
| `integrity_report_id` | Latest gate result. |
| `rendered_markdown` | Render of this version, stored with the version so history does not depend on re-rendering. |

Employer name, title, and dates on a version are copied from the profile by application code after the model returns. If the model echoes different identity strings, the application keeps the profile strings and records the mismatch in the integrity report.

### Integrity rules enforced before approval

- Every role heading on the resume exists as a `verified` employment row, or as a `verified` personal-experience row labeled as personal.
- Employer name, title, and dates match the profile copy.
- Every technology named in a claim resolves to a `verified` technology on that same role or personal-experience record.
- Every metric resolves to a `verified` metric on that role.
- Career-wide skills do not create employer bullets by themselves.
- `unconfirmed` evidence produces a flag. The version stays `blocked` or `ready_for_review` with explicit flags, and cannot become `approved` while a flag is unresolved.
- The output path is under the private version store or `data/exports/`. The writer rejects `Documentation/current-resume.md` and any path inside `Documentation/`.

Wording may be tightened. New facts may not be introduced. A refinement that only rewrites prose still gets a new version id.

### Traceability

The exported Markdown that a person might send can be clean prose. The stored version keeps `claims` and `evidence_ids`. From any sentence in a stored version, a person can see the profile rows that were allowed to support it. Export does not drop the stored links.

## 9. Resume evaluation workflow

Evaluation is two different activities. They stay in separate records.

### Evidence fit, before generation

Deterministic coverage of each accepted requirement:

- `supported` — one or more `verified` role-scoped or personal-experience records match.
- `partial` — related verified evidence exists, and the requirement's exact demand is not met. The report says what is missing.
- `gap` — no verified evidence.
- `unconfirmed_only` — the only hits are `unconfirmed` profile rows. This is a human review item, not a match.

Career-wide skill hits are reported as `skill_inventory_only` and are not counted as `supported`.

This report is what generation is allowed to see. It is not a screening score.

### Simulated screening, after a draft exists

A second model call receives the job description text and the rendered resume. It does not receive the evidence packet, the generation prompt, or the integrity report. That separation is what "independent" means in this design.

The call returns the rubric below. Application code then attaches the integrity report beside it. The screener cannot change `status` to `approved`.

Every screening record includes:

- `assessment_type: simulated_screening`
- `not_an_employer_ats: true`
- model id, prompt version, and token usage
- a short statement, stored with the record and printed on export of the evaluation, that this is a local simulation and not an employer ATS score

The existing discovery field `rank` is not an input to this rubric and is not displayed as one of its dimensions.

### Rubric

Each dimension stores a result, evidence quotes or profile ids, and a recommendation. The result is a small ordinal (`absent`, `weak`, `adequate`, `strong`) or a coverage fraction. There is no project-wide instruction to maximize a single number.

| Dimension | Primary judge | What the evidence must be |
| --- | --- | --- |
| Required qualification coverage | Deterministic fit, then the screener may comment | Requirement ids marked `supported` or `gap` |
| Preferred qualification coverage | Same | Preferred rows only |
| Technical relevance | Both | Technologies that are on the supporting roles, not the career-wide list alone |
| Semantic alignment | Screener | Quoted resume lines and quoted job lines. Advisory |
| Supporting employment evidence | Deterministic integrity | `evidence_ids` |
| Readability | Screener | Advisory comments on structure and jargon |
| Conciseness | Both | Deterministic checks for repeated technology names and bullet length; screener may add comments |
| Historical accuracy | Deterministic integrity | Profile dates plus the availability catalog |
| Unsupported claims | Deterministic integrity | Claims with no verified evidence ids |
| Production ownership | Both | Only leadership or achievement rows that state ownership |
| Technical leadership | Both | Same |
| Collaboration | Both | Same, for collaboration rows |
| Job-specific competencies | Both | Requirement coverage for the accepted list, not a generic skill dump |

Deterministic failures on unsupported claims, identity drift, or historical impossibility set the version to `blocked` regardless of supportive screener comments.

### Refinement

The refiner receives the structured resume, the integrity findings, and the screening findings. It may revise claim text. It may not add an employer, change a date, or add a technology that is absent from the evidence packet.

Each pass stores a new version. The gate runs again. Default cap is two refinement passes after the initial draft. The loop stops when the gate is clear or the cap is reached. It does not stop when a score crosses a threshold, because there is no score threshold.

### Human approval

The person sees the rendered resume, unresolved flags, gaps that were left out on purpose, and the simulated screening labeled as simulated. Approval records `approved_at` and a profile version. Rejection records a note and leaves the version in history.

An override of a flag is an explicit action that also sets the underlying profile row to `verified` or removes the claim. A silent override is not part of the design.

## 10. AI provider architecture

**Recommendation.** A small gateway owned by the application. No agent runtime.

### Interface

One Python protocol, conceptually:

- `complete_structured(operation, prompt_version, variables, schema) -> StructuredResult`
- `StructuredResult` carries parsed JSON, raw text, provider name, model id, token counts, and latency
- The caller validates JSON against the schema again even if the provider claims to have done it

Operations are a fixed set: `extract_requirements`, `generate_resume`, `screen_resume`, `refine_resume`. Adding an operation is a code change, not a model decision.

### Implementations

| Implementation | Role | Approval state |
| --- | --- | --- |
| `FakeModelClient` | Returns fixture JSON from disk. Used by unit tests and by local dry runs. No network. | Approved for tests. Not built. |
| Manual exchange | Writes a prompt file for an external assistant and accepts a pasted structured response. No SDK and no paid call from this repository. | Approved as a possible workflow. Not built. |
| Direct provider adapter | Calls one LLM API. Lives in `ai/providers/`. | Deferred until a provider is selected. No SDK in Milestone 0. |
| Recording wrapper | Writes usage rows and, when enabled, the request and response. Off by default in tests. | Part of the approved privacy boundary. Not built. |

The rest of the application depends on the protocol. Tests never import a vendor SDK. Provider selection is a later milestone. Milestone 0 does not configure credentials or send a model request.

### Prompts

Source-controlled templates under `Source/jobfinder/prompts/{operation}/vN/`:

- `prompt.md` — instructions with named placeholders
- `schema.json` — required output shape

A stored result records `operation`, `prompt_version`, and `schema_version`. Old versions stay in the tree so a historical resume can be explained. Editing a prompt means adding `vN+1`, not rewriting `vN`.

Prompts instruct the model to use only the evidence packet, to leave identity fields untouched, and to return JSON. Those instructions are not the integrity gate. The gate still runs.

The screening prompt states that the result is a simulated review for the candidate, not an employer decision. That sentence is also stored as data so a UI cannot drop it by forgetting the prompt text.

### Configuration

Provider name, model id, and endpoint come from environment variables or a gitignored local config. The repository default is `fake`. A missing credential fails the real client with a clear error and does not fall through to a different provider.

### Token and cost tracking

Each real call writes a usage row: timestamp, operation, provider, model, prompt version, input tokens, output tokens, job id, resume version id. Estimated cost uses a local price table the person maintains. Unknown prices store tokens and a null cost. The fake client writes zeros and is excluded from cost totals.

### Error handling

- Network and provider errors: a short retry for transient failures, then stop. The last good version remains.
- Schema errors: store the raw payload on the attempt, mark it `blocked`, do not render it as a resume.
- Integrity errors: store the version as `blocked` with the report. Refinement may try within the cap.
- Empty extraction: do not generate. Ask for a manual requirement list or a better description.

### Testability

Unit tests use `FakeModelClient` and synthetic profiles. They assert integrity behavior: a fixture that invents an employer is blocked; a fixture that only rewrites a verified bullet can become `ready_for_review`; career-wide skills do not justify an employer technology. No test calls a paid API. A separate optional smoke command can call a real provider later and is not part of the default test run.

### Agents and orchestration frameworks

**Recommendation.** Do not use an autonomous agent or a graph orchestration framework for this workflow.

The steps are known, ordered, and gated. The application must decide when a model is called, what it is allowed to see, and whether the output can be approved. A tool-using agent would blur those boundaries and would invite browsing, re-fetching, and application actions that are out of scope. A framework would also be the first heavy dependency for a program that currently has none.

Plain functions, plus the fake client, are enough. If a later workflow truly needs open-ended tool choice, that decision can be revisited after the manual path is in use. Nothing in the current code base provides an agent runtime to extend.

## 11. Persistence strategy

**Recommendation.** Three stores, with a clear owner for each. Consolidate resume intelligence into one new SQLite database. Do not merge it with discovery JSON or with the Remotive database in the first milestones.

| Data | Store | Why |
| --- | --- | --- |
| Discovery stage outputs | Existing JSON under `Job Database/` | Operational pipeline already merges and dedupes there. Rewriting it is a discovery project. |
| Remotive postings | Existing `JobStore` SQLite, only when `fetch` is used | Already stores descriptions. No file is in the repo. Leave the class alone. |
| Career profile, job descriptions, requirements, fit reports, resume versions, integrity reports, screening reports, usage rows, application records | New SQLite file under `data/` | Versions, foreign keys, and approval state are relational. One file is easier to back up and to gitignore than a pile of JSON documents. |
| Prompt templates and output schemas | Source files | They are product code and must be versioned in Git. |
| Rendered exports | Files under `data/exports/` plus the rendered text stored on the version row | The row is the record. The file is a convenience copy. |
| Model transcripts | Rows in the new database, or files under `data/ai-history/` if payloads get large | Private. Never under `Documentation/` or `Source/`. |

SQLite is already a project dependency in the standard library, and `storage.py` shows the local pattern. The new database should be a different file and a different module so Remotive upserts cannot delete resume versions.

JSON remains a reasonable import and export format for a profile snapshot the person wants to read. The snapshot is not the system of record. If the process dies mid-write, SQLite transactions keep a version and its claims together. A directory of JSON files would need custom locking.

**Not recommended now.** Moving discovery stages into the new database. The stage commands, tests, and committed files would all change before the resume path exists.

**Not recommended.** Keeping every resume version only as Markdown files. The claim-to-evidence links would be lost or would live in a side file that can drift from the prose.

Schema changes belong to the new database only. Use explicit migrations when the schema starts changing, even if the first milestone creates the tables in one script. Do not migrate `Job Database/` or the Remotive schema as part of that script.

## 12. User interface recommendation

**Recommendation.** Shared application services, with the CLI as the first interface and a localhost review UI as a later milestone.

| Option | Assessment |
| --- | --- |
| CLI only | Matches the current program and is enough to import a description, run the gate, and write Markdown. Reading a gap report, claim flags, and a simulated review in stdout gets clumsy as soon as the person is approving line by line. |
| Local web application only | Fits review and approval. It would add a UI stack before the domain rules exist, and it would leave discovery as a separate CLI anyway. |
| Shared services with CLI and, later, a local web UI | Domain rules live in one place. Discovery commands stay CLI. The resume path can be proven from the terminal. The review screen is added when approval is the bottleneck. |

The web UI, when it is built, should be a local server-rendered interface bound to localhost. The workflow is forms, text, and approval buttons. A separate single-page application in another language would add a second toolchain and a second build. The candidate's professional work includes several frontend frameworks; that is not a reason to introduce one here. The domain code is Python, and the UI milestone should stay in Python.

The specific web library is an open decision at that milestone, chosen for: one process, server-rendered templates, form posts, and no requirement to expose the app beyond the machine. It should not be chosen in the MVP, and no web dependency should be added until then.

The CLI for the MVP should:

- accept a description from a file or stdin
- print the gap report and integrity flags
- write a Markdown draft under `data/exports/`
- require an explicit `--approve` on a version id
- refuse to approve a blocked version

It should not be the only long-term review surface. The service functions should not print or parse argv. The CLI and the later UI both call them.

## 13. Privacy and source control strategy

**Verified.** The master resume, skill inventory, exclusion notes, and discovery JSON are tracked. `origin` points at GitHub. Generated resumes and model calls do not exist yet. Milestone 0 added `.gitignore` and did not untrack those files. No credential file was created.

**Approved.** Split new private data from source-controlled code. Do not relocate or delete the files that are already tracked until that move is a separate approved decision.

| Kind of file | Where it should live | Git |
| --- | --- | --- |
| Application code | `Source/` | Tracked |
| Prompt templates and JSON schemas | `Source/jobfinder/prompts/`, `Documentation/schemas/` | Tracked |
| Synthetic fixtures | `Source/tests/` fixtures with fictional people | Tracked |
| Master resume and skill notes as they exist today | `Documentation/` | Stay tracked until a privacy migration is approved |
| Structured career profile | `data/` SQLite | Ignored by the Milestone 0 rules. The database is not created yet. |
| Discovery stage JSON as it exists today | `Job Database/` | Stay tracked until separately approved |
| New job descriptions, evaluations, resume versions | `data/` SQLite | Ignored |
| Exports and generated documents | `data/exports/` | Ignored |
| Model request and response history | `data/` | Ignored |
| Remotive SQLite if created later | path outside the repo, or `data/` | Ignored. Today's default path is the process working directory, which is easy to commit by accident |
| Credentials and provider config | environment variables or a gitignored local file | Never tracked |
| `__pycache__` | local bytecode | New bytecode is ignored. Bytecode already in the index stays tracked. |

Consequences to accept until a privacy migration is approved:

- The GitHub remote already has the master resume and discovered job metadata. Adding a structured copy under `data/` does not by itself remove that history.
- New resume intelligence data must not be placed in `Documentation/` or `Job Database/`, or it will be committed by habit.
- Prompt templates in Git must not contain the real profile. They contain instructions and placeholders. Real evidence is injected at runtime and stored only in the private database.
- Usage rows and transcripts will contain career text and job text. They are private operational data.

A later privacy decision, only with explicit approval, can stop tracking the resume and the job database. Discovery ranking stays on the current markdown unless a new decision says otherwise. Rewriting Git history to purge old copies is a separate, destructive decision and is not approved.

Third-party job sites stay read-only. The new workflow does not apply, create candidate accounts, or upload the exported resume.

## 14. Migration considerations

No migration is performed by this proposal.

### Leave in place

- Stage JSON shape and paths.
- `DailyJobRecord` fields and dedupe key.
- `JobStore` schema and the `fetch` command.
- Discovery commands and their tests.
- `Documentation/current-resume.md` bytes. Transcription into the profile is a copy reviewed by a person, not a replacement.

### Additive changes, later and separate

- Optional `description` on discovery JSON, defaulting to absent for old files. `_job_from_json()` can treat a missing key as empty. The writer change must be tested against a fixture copied from the current stage file shape.
- Importers from stage JSON and from Remotive SQLite into `job_descriptions`. They are read-only against the old stores.
- A profile seed tool that proposes rows from the master resume and writes them as `unconfirmed` until the person marks them `verified`. It does not edit the markdown.

### Do not do in the same change as the MVP

- Rewriting discovery modules into a new package.
- Pointing `job_ranking.py` at the new profile.
- Deleting or relocating `Job Database/` or the master resume.
- Unifying the two historical job models into one class hierarchy before importers exist.
- Backfilling descriptions by refetching live sites. That is a network operation and would mix stale 2026-08-19 rows with new page text without a review step.

### Divergence to expect

Until ranking is deliberately switched over, discovery will keep scoring with markdown keywords, and resume generation will trust only the structured profile. A job can rank highly in discovery and still have a weak evidence packet. That is acceptable. The two scores answer different questions. The UI and CLI must label them differently: discovery rank versus evidence fit versus simulated screening.

### Seed quality

**Verified.** The master resume has employer headings, title lines, date lines, and bullets. It does not have a technology table per role. Milestone 1 records a technology on an employment bullet only when an explicit phrase appears in that bullet. Those rows use `supported_by_master_resume`, not `candidate_confirmed`. The first real profile still needs a human pass before generation.

## 15. Incremental development roadmap

Each milestone is implementable on its own and leaves discovery commands working. The sequence in section 19 is approved. Do not start the next milestone until the current one has been implemented, tested, documented, and reviewed.

### Milestone 0 — Repository privacy and data protection

- **Objective.** Keep future private operational data out of source control before any profile or database exists.
- **Scope.** Root `.gitignore` for `data/`, new local databases, generated resumes, AI transcripts, credentials, virtual environments, and Python caches. Documentation updates for the approved plan. No untrack and no history rewrite.
- **Dependencies.** The 2026-11-29 approval.
- **Deliverables.** `.gitignore`. Updates to this proposal, `Documentation/Architecture.md`, `Documentation/Progress.md`, and `Documentation/JOB-FINDER-CONTEXT.md`.
- **Acceptance.** Representative future private paths are ignored. The master resume and `Job Database/` stay tracked. Discovery tests pass. No application feature is added.
- **Testing.** `git check-ignore` without creating private files. Existing unittest module: 58 passed, 0 failed, 0 skipped on 2026-11-29.
- **Status.** Implemented in the working tree and accepted on review.
- **Risks.** Already tracked bytecode matches the cache pattern and remains tracked. History still contains the master resume and discovery snapshots.

### Milestone 1 — Career profile store

- **Objective.** Represent verified, role-scoped experience separately from career-wide skills.
- **Scope.** SQLite schema version 2 under `data/jobfinder.sqlite3`. Repeatable import of the master resume. Four verification statuses. Context-specific claim destinations. Career-wide skills stay separate from employer claims. Candidate-confirmed supplements for Git, on-call, GitHub Actions, MCP, AI agents, and tool calling. Previewable bulk approval by source hash, plus employer and individual decisions.
- **Dependencies.** Milestone 0 so the database is not committed.
- **Deliverables.** `Source/jobfinder/profile/`, `profile` CLI commands, `Source/tests/test_career_profile.py`, and the private review report.
- **Acceptance.** A career-wide skill is not an employer technology. Identity and employment facts round-trip. The master resume file bytes are unchanged. Unresolved supplements can support profile and technical-expertise claims and cannot support employer or independent-project claims. Approval of one resume hash does not approve a changed later import.
- **Testing.** Repository tests against a temporary database. No model calls. The real master resume is read in a test and its bytes are compared before and after.
- **Status.** Implemented in the working tree. Provisionally reviewed. Corrections for resume reconciliation, bulk verification, and claim eligibility are awaiting final review. The private database is `data/jobfinder.sqlite3`. The review report is `data/career-profile-review.md`. The real profile has not been bulk-approved.
- **Risks.** Phrase matching can record a technology from a hyphenated mention such as `Sitecore-based`. Employment bullets are stored as achievements and are not split into leadership or mentorship categories. The reported newer resume is not in the repository, so the imported dates and titles remain the local file's text.

### Milestone 2 — Manual job description and requirements

- **Objective.** Capture a full description and a reviewed required/preferred list.
- **Scope.** `job_descriptions` and requirement tables. CLI import from a file. `FakeModelClient` extraction plus schema validation. Human accept or reject of each requirement.
- **Dependencies.** Milestone 1 is not strictly required to store text. It is required before generation. This milestone can proceed in parallel after milestone 0.
- **Deliverables.** Import command, extraction command, review command.
- **Acceptance.** Re-importing the same text reports the same content hash. A fixture extraction that omits `kind` is rejected by the schema. No discovery JSON file changes.
- **Testing.** Fixture model client only.
- **Risks.** Treating `unspecified` requirements as required will over-constrain the resume. Keep the three-way kind.

### Milestone 3 — Evidence fit

- **Objective.** Show supported experience and gaps from verified rows only.
- **Scope.** Deterministic matcher from accepted requirements to profile evidence. Report `skill_inventory_only` separately.
- **Dependencies.** Milestones 1 and 2.
- **Deliverables.** Fit report stored and printed.
- **Acceptance.** A requirement matched only by a career-wide skill is not `supported`. An `unconfirmed` role technology is `unconfirmed_only`. Tests cover both.
- **Testing.** Table-driven tests. No model.
- **Risks.** Over-matching on loose synonyms could hide gaps. Start with explicit aliases the person maintains, not model judgment.

### Milestone 4 — Integrity-gated Markdown resume

- **Objective.** Produce a job-specific Markdown resume that cannot invent employment facts.
- **Scope.** Structured generation via the fake client in tests and one real provider only if configured. Integrity gate. Version store. Markdown render. `--approve`. Path guard against the master resume.
- **Dependencies.** Milestone 3.
- **Deliverables.** Generate, show, approve, and export-markdown commands. Version history query.
- **Acceptance.** A draft that changes an employer name, date, or title is `blocked`. A draft that adds a technology with no verified row on that role is `blocked`. An approved export is Markdown under `data/exports/`. `Documentation/current-resume.md` is unmodified. Discovery unit tests still pass.
- **Testing.** Fake client fixtures for a clean draft and for each violation. File-hash check on the master resume.
- **Risks.** Rendering from model prose instead of from structured claims would bypass the gate. Render only from validated claims.

### Milestone 5 — Independent AI screening and resume refinement (MVP complete here)

- **Objective.** Add an independent review and a short revision loop without turning the score into the goal. This milestone is inside the approved MVP.
- **Scope.** Screening prompt and schema, rubric storage, refinement operation, iteration cap, labels that say the screening is simulated.
- **Dependencies.** Milestone 4. The gate must already be able to block a draft before a screener can praise it.
- **Deliverables.** Screen and refine commands. History of each version's reports.
- **Acceptance.** The screener's input fixture does not include the evidence packet. A high screening opinion does not approve a `blocked` version. The third refinement is refused when the cap is two. Stored records include `assessment_type = simulated_screening`.
- **Testing.** Fake client with two scripts: a flattering screen of a blocked resume, and a refine that tries to add an employer.
- **Risks.** People will still stare at ordinals. The CLI must print the simulation label and the blockers above any ordinals.

### Milestone 6 — DOCX and PDF export

- **Objective.** Export an already approved version to DOCX and PDF.
- **Scope.** Renderers that read the stored structured version. New dependencies, chosen here and not earlier.
- **Dependencies.** Milestone 4. Screening is not required to export.
- **Deliverables.** Export commands and fixture-based file checks.
- **Acceptance.** Exports refuse versions that are not `approved`. Content matches the Markdown claims. The master resume is untouched.
- **Testing.** Open the documents with the chosen libraries and compare extracted text to the version. No paid model calls.
- **Risks.** Library choice and layout churn. Keep Markdown as the canonical render so a formatter bug does not redefine the claims.

### Milestone 7 — Local review UI

- **Objective.** Review gaps, flags, and approval without reading raw JSON.
- **Scope.** Localhost server-rendered UI over the same services. No new domain rules in the templates.
- **Dependencies.** Milestones 4 and 5.
- **Deliverables.** Pages for a job, the fit report, a version, and approval.
- **Acceptance.** Approval still fails when the version is `blocked`. The simulation label is visible without opening the prompt. The service is bound to localhost.
- **Testing.** Service tests stay at the Python API. A small interface test can drive the approval form against the fake client.
- **Risks.** Duplicating gate logic in the UI. The form should call the same approve function as the CLI.

### Milestone 8 — Import from discovery and Remotive

- **Objective.** Reuse a discovered job when a full description is available.
- **Scope.** Read-only importers. Optional additive description field on new discovery saves, with old JSON still loading.
- **Dependencies.** Milestone 2, and a decision to touch discovery writer code if the optional field is included.
- **Deliverables.** Import commands. Tests using copied fixtures of the current JSON shape and a temporary Remotive database.
- **Acceptance.** Import does not rewrite stage files. A discovery row without description is stored as context and is not evaluable until text is attached. Existing discovery tests pass.
- **Testing.** Fixture files. No live HTTP.
- **Risks.** A writer change that accidentally drops unknown JSON fields. Test with a full current-stage object, not only a minimal one.

### Milestone 9 — Application records

- **Objective.** Remember which approved resume went with which job.
- **Scope.** Local application row, status, notes, link to `resume_version_id`. No employer submission.
- **Dependencies.** Milestone 4.
- **Deliverables.** Create and list commands or UI actions.
- **Acceptance.** An application cannot point at a version that is not `approved`. Status changes are local only.
- **Testing.** Repository tests.
- **Risks.** Scope creep into auto-apply. Keep submission out of the service interface.

### Milestone 10 — Application outcome analysis

- **Objective.** Record and review what happened after a local application record was created.
- **Scope.** Local outcome notes such as response, interview, offer, or rejection, attached to the application record from Milestone 9. No employer submission. No change to discovery ranking.
- **Dependencies.** Milestone 9. A review of the specific outcome fields before implementation. Those fields are not fully specified yet.
- **Deliverables.** Outcome records and a way to list them. Documentation of the chosen fields.
- **Acceptance.** Outcomes stay on the local machine. Discovery keyword rank is unchanged. Creating an outcome does not submit an application.
- **Testing.** Repository tests with temporary records. No live sites and no model calls.
- **Risks.** Treating outcome text as a reason to rewrite the master resume or the discovery ranker. Both stay out of this milestone.

The earlier draft of Milestone 10, which would have pointed discovery ranking at the structured profile, is withdrawn. Approved decision 16 leaves ranking behavior unchanged.

## 16. MVP definition

**Approved.** The MVP is milestones 0 through 5.

A person can:

1. Keep future private data out of Git.
2. Keep a verified profile in which technologies belong to specific employers or to personal work.
3. Paste a job description and accept the extracted requirements before generation.
4. See which qualifications have verified evidence and which are gaps, without treating the skill inventory as employment.
5. Generate a job-specific resume as a new version.
6. Have unsupported employers, titles, dates, metrics, and technologies blocked.
7. Run an independent simulated screening and a bounded refinement, with each pass stored.
8. Approve a clean version and export Markdown.
9. Leave `Documentation/current-resume.md` and the discovery pipeline unchanged.

DOCX, PDF, the local web UI, discovery import, application tracking, and outcome analysis are outside the MVP. Screening stays inside the MVP and still runs after the integrity gate, so a simulated score cannot approve a blocked resume.

Success is a blocked invented claim, a retained evaluation history, and an approved, evidence-linked Markdown resume for one pasted job. Success is not a higher discovery rank and not an employer ATS number.

## 17. Architectural alternatives and trade-offs

| Decision | Recommended option | Alternative | Why the alternative was set aside |
| --- | --- | --- | --- |
| Where new workflow state lives | New SQLite file | More JSON files beside `Job Database/` | Versions, claims, and approvals need transactions and foreign keys. JSON is a good snapshot, a weak system of record. |
| Discovery storage | Leave the stage files | Fold discovery into the new database now | The stage pipeline and its tests work. Moving them delays the resume path and risks the operational data. |
| Job model | Importers into one description record | Merge `JobPosting` and `DailyJobRecord` first | The classes serve different writers. A unified class is a refactor, not a resume feature. `JobPosting` already keeps descriptions; `DailyJobRecord` does not. |
| Profile source | Human-verified structured rows | Keep generating from raw markdown bullets | Bullets are not role-scoped technology evidence. Ranking already shows how easily a bullet becomes a loose keyword. |
| Workflow control | Plain functions and a fake model client | An agent or graph framework | The steps and the gates are known. A framework would hide the control the integrity rules depend on and would add a dependency the project does not have. |
| First interface | CLI on shared services, web UI later | Web UI first, or a frontend SPA | The domain rules are the risky part. A second language does not make claim validation easier. Stdout is a poor final review tool, so the UI stays on the roadmap. |
| Screening | Separate call after the gate, clearly labeled | Ask the generator to grade itself, or reuse `rank` | Self-grading is not independent. `rank` is keyword overlap on a discovery record and often has no description behind it. |
| Optimization target | Blockers, gaps, and recommendations | A single score | A score can rise while an invented metric remains. The gate is the release criterion. |
| Master resume | Read-only file plus new versions elsewhere | Update the master in place per job | That destroys the authoritative narrative and makes the next job start from a tailored draft. |
| Provider | Protocol plus fixtures, one real adapter when chosen | Vendor SDK calls spread through resume code | Tests would require secrets and network, and a provider change would touch every feature. |
| Historical technology check | Profile evidence first, small catalog second, unknown means review | A public technology encyclopedia as a hard pass | No such complete source is in the repo. A missing catalog row must not be treated as permission. |
| Privacy | New data gitignored; existing tracked files left until a dedicated decision | Move or purge the resume and job database now | That is a data migration and possibly a history rewrite. It is outside an architecture-only task and needs its own approval. |

## 18. Risks and blockers

### Blockers before useful generation

- The structured profile does not exist. Until roles and technologies are marked `verified`, the generator has nothing it is allowed to say. Transcription and review are human work.
- No model provider is selected, and no credential store exists. Milestones 4 and 5 can be built and tested with the fake client. A manual prompt exchange is allowed later. A direct API waits for provider selection.
- Milestone 0 ignore rules cover `data/` and local databases. The resume-intelligence database still must be created under `data/` or another ignored path, not under `Documentation/` or `Job Database/`.

### Architectural risks

- Seed logic that marks inferred skills as verified would launder the career-wide inventory into employer claims. Status defaults have to be `unconfirmed`.
- Rendering model prose directly would skip claim ids. The render step has to walk structured claims.
- Discovery rank, evidence fit, and simulated screening will be confused with each other and with an employer ATS. Names and labels have to stay distinct in storage and in every interface.
- The master markdown and the structured profile will diverge. That is tolerable only while both are labeled and the generator reads the profile alone.
- Optional description retention on discovery JSON can drop data if the writer is not tested against current files.
- Refinement loops can chase screener wording and add repetition. The cap and the "no new facts" rule are what stop that.
- Synonym matching can hide real gaps. The first matcher should be conservative and alias-based.
- The availability catalog can be wrong. Catalog conflicts flag the claim; they should not silently rewrite the profile.
- Employer exclusion rules applied to the candidate's own history would drop real roles such as consulting employment. Those rules stay in discovery.
- A localhost UI that reimplements approval will drift from the CLI. One service function has to own the transition to `approved`.
- Private transcripts will contain employer postings and personal history. They are as sensitive as the resume.
- Existing Git history already contains the master resume. Ignore rules protect only future files.
- Live job pages change, and many discovery rows have no stored description. Import from discovery will disappoint if it is promised before paste and refetch exist.
- Adding DOCX or PDF libraries, a web library, and a provider SDK changes a program that currently vendors nothing. Each dependency belongs to the milestone that needs it.

### Out of scope on purpose

- Automatic job applications and any write to an employer site or job board.
- Login automation for LinkedIn, Indeed, or Wellfound.
- Replacing the board crawlers.
- Multi-user accounts, hosting, and a public web deployment.
- Cover letters, unless a later decision adds them as another document type with the same evidence gate.
- Purging Git history.

## 19. Approved decisions and remaining open items

### Approved on 2026-11-29

1. Preserve the Python discovery pipeline and its JSON stages.
2. Add a separate resume-intelligence layer.
3. Use a new SQLite database under `data/` for that layer.
4. Leave discovery JSON and the Remotive SQLite path unchanged.
5. Use a structured, verified, role-scoped career profile.
6. Protect `Documentation/current-resume.md` from generation workflows.
7. Require verification before technologies, responsibilities, or achievements are tied to an employer.
8. Keep career-wide skills distinct from employer-specific experience.
9. Require human acceptance of extracted requirements before generation.
10. Use a provider-neutral model client. Accommodate a fake client, a manual prompt-and-response exchange, and a future direct API. Do not install a provider SDK until a provider is selected.
11. Use deterministic Python workflows. Do not use an autonomous agent framework for the MVP.
12. Require human approval before a generated resume is application-ready.
13. Preserve resume versions and evaluation history.
14. Keep new private operational data, generated resumes, credentials, and AI history out of source control. Milestone 0 adds ignore rules and does not untrack existing files.
15. Do not implement automated application submission.
16. Leave discovery ranking behavior unchanged. The draft milestone that would retarget ranking is withdrawn. Milestone 10 is application outcome analysis.
17. The MVP is milestones 0 through 5, including independent screening and iterative refinement.
18. Each milestone needs implementation, testing, documentation, and human review before the next begins.

### Still open

1. Which model id R0 and R5 will call. Cursor is the accepted provider, subject to R0. The model id comes from `Cursor.models.list()` after Phillip authorizes that call. Fake-client tests do not need a provider.
2. The refinement cap. The working recommendation remains two passes after the initial draft.
3. Whether verified personal projects may appear only in a labeled personal section. That remains the working recommendation.
4. Month-level employment dates. The master resume uses months. The working recommendation is month precision.
5. The web library for Milestone 7 and the DOCX/PDF libraries for Milestone 6.
6. Whether to stop tracking the master resume and `Job Database/` in a later privacy migration. Not approved. History rewrite is not approved.
7. The exact fields for Milestone 10 outcome analysis, before that milestone starts.
8. Whether already tracked `__pycache__` files should be removed from the index later. Milestone 0 does not untrack them.

## 20. Relevant existing source file references

| Topic | Path | Use in this proposal |
| --- | --- | --- |
| Authoritative current-state audit | `Documentation/JOB-FINDER-CONTEXT.md` | Baseline, updated for Milestone 0. |
| Current and planned architecture | `Documentation/Architecture.md` | Existing pipelines versus the approved resume-intelligence direction. |
| Milestone status | `Documentation/Progress.md` | Approved roadmap and Milestone 0 verification. |
| Purpose and non-goals | `Documentation/Goal.md` | Automatic apply remains out of scope. |
| Master narrative resume | `Documentation/current-resume.md` | Read-only source for a future human transcription. Not a schema. |
| Career-wide skill list | `Documentation/current-skills.md` | Discovery keywords. Not employer evidence. |
| Exclusion policy prose | `Documentation/job-exclusions.md` | Richer than the code. Not the resume integrity gate. |
| CLI | `Source/jobfinder/cli.py` | Keep discovery commands. New commands should call services. |
| Remotive model with description | `Source/jobfinder/models.py` | Importer source later. Already has `description`. |
| Remotive SQLite | `Source/jobfinder/storage.py` | Leave schema unchanged. |
| Discovery record without description | `Source/jobfinder/daily_jobs.py` | Do not require a description to load old JSON. |
| JSON stage paths | `Source/jobfinder/daily_storage.py` | Leave paths and merge behavior. |
| In-memory description use | `Source/jobfinder/sources/web_boards.py` | `extract_json_ld_jobs()` scores description text and does not store it. |
| Keyword classification | `Source/jobfinder/skill_matching.py` | Keep for discovery. Do not use as claim evidence. |
| Keyword rank | `Source/jobfinder/job_ranking.py` | Keep labeled as discovery rank. |
| Lead employer filter | `Source/jobfinder/employer_exclusions.py` | Do not apply to the candidate profile. |
| Tests to preserve | `Source/tests/test_daily_discovery.py` | 58 tests, local, no live HTTP. New work should keep them passing. |
| Package metadata | `Source/pyproject.toml` | Python `>=3.11`, no runtime dependencies today. |
| Operational commands | `Documentation/run-commands.md` | Discovery behavior that must keep working. |
| Milestone 0 ignore rules | `.gitignore` | Future private paths only. Does not untrack existing files. |

Milestone 0 validation: ignore checks and `python -m unittest tests.test_daily_discovery` (58 passed, 0 failed, 0 skipped). No discovery code, database, master resume, dependency, or model request was changed.

## 21. Integrated resume generation (planning, 2026-12-11)

Section 21 was provisionally approved on 2026-12-11, with the corrections in this revision. Provisional approval does not authorize R0 execution, dependency installation, an API key, a billable model call, a database migration, or a master-resume change.

The accepted decisions are: the stdlib UI and a Resume column; asynchronous persistent requests; Cursor as the preferred provider after R0; a provider-independent interface; resume intelligence in `data/jobfinder.sqlite3`; JSON as the canonical resume; Markdown rendered from that JSON; approved PDFs as SQLite blobs with SHA-256; DOCX on demand; no permanent resume files; version history; explicit human approval; a read-only master resume; a two-pass refinement cap; one worker; `/apply-for-job` stays separate until an approved-resume contract exists.

Three November 29 choices are superseded by that approval:

- Resume-intelligence tables belong in the existing career-profile database, `data/jobfinder.sqlite3`, rather than in a third SQLite file or in `data/job-board.sqlite3`.
- Cursor's local Python SDK is the accepted first provider, and it stays behind the provider interface. R0 has to succeed before R5 uses it. Tests use a fake client. The SDK is not installed.
- Job Finder keeps the deterministic state machine. A Cursor agent may propose structured content. It does not own persistence, integrity, approval, or rendering.

### 21.1 What already exists

The results page is `Source/jobfinder/results_ui.py`, a localhost stdlib server. It lists rows from `data/job-board.sqlite3`. Those rows have no description. `BoardJobStore.merge` rebuilds `board_jobs` by deleting and reinserting them, so that file is the wrong place for durable resume versions.

The career profile is schema version 2 in `data/jobfinder.sqlite3`. It already stores employment, experience, technologies, verification, claim destinations, contact rows, and links. Claim eligibility is implemented. Generation, integrity blocking, screening, and document rendering are not.

`Documentation/current-resume.md` stays read-only. The November inventory found no contact line and no LinkedIn URL in that file. Contact values for a generated header have to come from confirmed profile rows. They must not be invented.

`.cursor/skills/apply-for-job/` and `.cursor/agents/job-application-agent.md` are a separate, chat-started application workflow. That skill writes under `Jobs Applied/` and reads the master resume. It does not use the career profile. It stays separate. A later change can make it read an approved resume version. This planning pass does not create `.cursor/skills/generate-resume/` or `.cursor/agents/resume-generation-agent.md`.

### 21.2 Cursor capabilities

Official Python SDK documentation, fetched from `https://cursor.com/docs/sdk/python` on 2026-12-11, and not executed here:

- Install with `pip install cursor-sdk`. The import name is `cursor_sdk`. Python 3.10 or newer. This project requires 3.11.
- Auth is `CURSOR_API_KEY` or `api_key`. User API keys and service-account keys are accepted. Team Admin keys are not. The SDK does not reuse the desktop login by itself.
- Billing text: SDK runs follow the same pricing, request pools, and Privacy Mode rules as IDE and Cloud Agent runs. Spend appears in the usage dashboard under the SDK tag. `agent.get_usage()` can return billed tokens and dollar cost. The same page says local usage access is rolling out per account and can be unavailable.
- Local runtime takes `local.cwd`. Cloud runtime clones repositories into a hosted VM. A model id is required for local runs. `Cursor.models.list()` returns the account's ids. `composer-2.5` is the documented example, not a verified selection for this account.
- `Agent.prompt`, `Agent.create` plus `send`, and `Agent.resume`. Local resume is workspace-scoped and survives a process restart. Tool restrictions are not persisted; resume must pass them again.
- `run.cancel()` is documented. Status values include `finished`, `error`, `cancelled`, and `expired`. `CursorAgentError` means the run never started. `result.status == "error"` means it started and failed. `is_retryable` and `retry_after` are documented on startup errors.
- HTTP client timeouts are configurable. A wall-clock limit for the whole agent run is not a documented SDK parameter. Job Finder has to cancel the run itself.
- `tools=[]` offers no built-in tools, so the model can only respond with text. `disallowed_tools` removes named tools or the groups `shell`, `mcp`, and `task`. Deny wins. Unknown names fail at creation. These options are local-only.
- `local.sandbox_options` exists. This page does not document the `SandboxOptions` fields. SDK release notes describe an optional `cursorsandbox` helper. `https://cursor.com/docs/reference/sandbox` documents `sandbox.json` modes `workspace_readwrite`, `workspace_readonly`, and `insecure_none` for the product sandbox. That file was not shown to be applied automatically by a Python SDK call.
- There is no documented SDK response schema that validates the assistant's final text. Custom-tool `output_schema` is advertised to the model and is not validated by the SDK.
- Inline `agents={...}` defines subagents the parent can spawn with the `task` tool. Files under `.cursor/agents/` are loaded when project settings are enabled for that `cwd`. `setting_sources` defaults to none, so a local agent does not load project skills, rules, or file-based subagents unless that list includes `project`. Disallowing `task` prevents subagents.
- Hooks are file-based (`.cursor/hooks.json` in the agent `cwd`, or the user hooks file). There is no per-run programmatic hook.

Verified on this machine on 2026-12-11, without installing the package or calling a model:

- Cursor 3.34.8 is installed. Help lists an `agent` subcommand. Requesting help for that subcommand printed the parent help again, so a noninteractive CLI mode was not verified.
- No `agent` command is on `PATH`.
- `cursor_sdk` does not import. `CURSOR_API_KEY` is unset.
- Phillip's plan name, remaining included usage, and whether local `get_usage()` is enabled for his key are unknown. No key was created.

Not claimed as fact:

- That `tools=[]` is airtight against every future tool the bridge might attach outside that allowlist. R0 has to observe the run's tool events.
- That the Windows host can start the sandbox helper. The Linux sandbox write-up is not evidence for this PC.
- That a prompt instruction is a sandbox. It is not.

### 21.3 Recommended integration

Job Finder owns the request. A provider interface stays in Python:

```text
complete(operation, payload, model_id) -> dict
```

`FakeModelClient` is the test double. `CursorLocalAgentClient` is the first real implementation, added only after the SDK dependency and an API key are explicitly approved. A later direct API is another implementation of the same interface.

The cloud runtime is the wrong default. It clones the repository without the gitignored databases and sends the prompt to a hosted VM.

The local agent does not receive the repository as its working directory. Job Finder writes one operation payload into an empty temporary directory and sets `cwd` to that directory. The payload contains only the fields that operation needs. The agent is created with `tools=[]`, `disallowed_tools` covering `shell`, `mcp`, and `task`, no MCP servers, and no `setting_sources`. Job Finder parses JSON from the text response, validates it, and is the only writer of SQLite, approvals, and documents. Section 21.8 states which of those controls are enforced by the SDK and which are only instructions.

A prompt that says "do not edit files" is not the security boundary. A repository diff after the run is a check, not the boundary.

The skill and custom agent, when later authorized, are the shared instructions and the pinned model for a person working in chat. They are not the process-control mechanism. Job Finder does not shell out to `cursor agent` until a noninteractive contract is actually verified.

Until the SDK and a key exist, the closest supported path is the manual provider already allowed by section 7: Job Finder writes the prompt payload, Phillip pastes the model's JSON back, and the same validator stores it. That path is a fallback, not the target.

Expected manual steps in the target design:

- Create a Cursor API key and approve installing `cursor-sdk`.
- Confirm whether that key draws on the existing subscription or adds usage charges.
- Choose the model id from `Cursor.models.list()`.
- Approve the contact header (confirmed email and LinkedIn; phone omitted) before the first real generation.
- Review and explicitly approve each resume version.
- Paste a job description when the posting cannot be retrieved.

### 21.4 UI

Stay on the stdlib results server. No frontend framework.

The results table gains a Resume column. The button reads the request and latest version:

| Shown state | Meaning |
| --- | --- |
| Generate | No active request |
| Queued | Request saved, worker has not started the model |
| Generating | Extraction, drafting, validation, or simulated screening is in progress |
| Review | A version exists and is waiting for a person, including integrity-blocked drafts |
| Approved | The current version has an approval whose hash matches the content |
| Failed | The request ended in error or was cancelled; a person can start again |

Generate creates one persistent request and returns immediately. The page polls status. A second click for the same requisition returns the existing active request. The requisition key is the normalized application URL, not `dedupe_key`. See section 21.11.

The review page is a new localhost route. It shows the description snapshot, required and preferred qualifications, alignment, gaps, the Markdown preview rendered from stored claims, version history, simulated screening with its label, integrity findings, an edit/refine action that creates a new version, an approve action, and PDF download once an approved PDF blob exists. The page calls the same services as the CLI. It does not approve a blocked version.

### 21.5 Database ownership

Use `data/jobfinder.sqlite3` for resume intelligence. Evidence foreign keys stay inside that file.

Do not store these tables in `data/job-board.sqlite3`. That database is rebuilt on every merge. A third database is unnecessary because the career-profile file already exists and is the system of record for evidence.

SQLite will not enforce a foreign key from one database file to another. The snapshot stores the normalized application URL as the requisition key and stores `dedupe_key` only as a hint. The resume remains valid if a later scan drops or rewrites the board row.

Proposed tables, names adjustable when the migration is written:

| Table | Role |
| --- | --- |
| `job_descriptions` | Immutable snapshot: normalized application URL, company, title, both URLs, full text, SHA-256, `pasted` or `fetched`, optional requisition id, `dedupe_key` hint. Unique on URL plus content hash. |
| `job_requirements` | Rows for one snapshot. `required`, `preferred`, or `unspecified`. Human acceptance is null until reviewed. |
| `resume_generation_requests` | Lifecycle row. One active request per normalized application URL. Stores provider, model id, agent id, run id, timestamps, and error text. |
| `resumes` | One logical resume per normalized application URL. |
| `resume_versions` | Immutable version. JSON content, Markdown render, content hash, profile-source hash, description id, provider, model id, parent version, status. |
| `resume_claims` | Claims for one version, each pointing at employment or experience ids when the claim is employer-scoped. |
| `resume_evaluations` | Simulated screening history. `assessment_type` is always `simulated_screening`. |
| `resume_approvals` | Approval of one version and one content hash. |
| `resume_documents` | Approved PDF bytes and SHA-256. DOCX is not stored by default. |

The master resume file is never a row that generation can overwrite. Its hash is copied onto the profile import and onto each version as `profile_source_sha256`.

### 21.6 Versions and documents

Canonical content is the structured JSON. Markdown is rendered from that JSON. A wording change is a new version with a new hash. The previous version stays.

An approval names the version id and the content hash. Any new hash needs a new approval. Integrity status `blocked` cannot be approved. A high simulated score does not clear a blocker.

The header uses a confirmed email as the primary contact and a confirmed LinkedIn URL as the secondary contact. Phone values are omitted even if a contact row exists. Missing email or LinkedIn pauses for confirmation.

Employer names, titles, and dates are copied from verified employment rows. The model does not supply those fields.

PDF: after approval, render once, store the bytes and SHA-256 in `resume_documents`, and serve that blob for preview and download. DOCX is rendered on demand from the same JSON and discarded. A temporary file is created only when an external upload requires a path, inside a temporary directory that is deleted on success, failure, and process exit. No permanent directory of generated resumes.

Back up `data/jobfinder.sqlite3` with the SQLite backup API or a file copy taken while no writer is open. Restoring that file restores versions, approvals, and the approved PDF. Verify a restored PDF against its stored SHA-256. Growth is bounded by keeping PDFs for approved versions only.

### 21.7 Lifecycle

States live in `resume_generation_requests` and survive a restart.

1. Create the request from the selected row's normalized application URL. Store that row's `dedupe_key` as a hint.
2. Retrieve the posting when a simple HTTP GET works. On failure, wait for pasted text. Do not invent the description.
3. Store the snapshot.
4. Extract required and preferred qualifications into rows.
5. A person accepts or rejects those rows.
6. Match accepted rows to verified, role-scoped evidence. Career-wide skills are not employer experience.
7. If a gap needs a human answer, pause. Do not generate past an unanswered gap.
8. Ask the provider for structured claims. Copy identity facts from the profile.
9. Run the integrity gate in Python.
10. Run simulated screening only after the gate. Store it as simulated.
11. Refinement creates a new version, up to the cap, and passes the gate again.
12. A person reviews.
13. Explicit approval records the hash.
14. Render the approved PDF into the document table.

On startup, a request left in `generating` is `interrupted`. If an agent id was stored, resume is attempted once. Otherwise the person retries. Automatic model retries happen only when the SDK marks the error retryable, and only for the same request id.

One active request per requisition key. A later batch mode can enqueue many requests. The first implementation runs one worker.

### 21.8 Agent isolation

Enforced by documented SDK options, once R0 observes them on this machine:

- `tools=[]` removes built-in file, shell, git, search, and subagent tools. The model is limited to text.
- `disallowed_tools=["shell", "mcp", "task"]` is passed as well. Deny wins if a name is also allowlisted.
- The same tool list is passed again on every `Agent.resume`.
- `cwd` is a new temporary directory that contains only that operation's input file. `setting_sources` is omitted, so project skills, rules, hooks, and `.cursor/agents/` are not loaded. No MCP servers are passed.
- Job Finder deletes the temporary directory after the response is validated, including on failure and cancellation.

Not a sandbox, and not the primary boundary:

- Prompt text that asks the model not to use tools or not to read the repository.
- Auto-review and `permissions.json`. Those steer a classifier.
- A git status or file diff taken after the run.

`local.sandbox_options` and `sandbox.json` mode `workspace_readonly` are additional filesystem and network limits when the sandbox helper actually starts. The official Python page lists the option and does not document its fields. The product sandbox page says `workspace_readonly` blocks workspace writes, and it still allows reading the workspace. Protected paths cover selected `.git` files, not every git operation and not SQLite files. R0 checks whether the helper starts on Windows. If it does not, generation still uses `tools=[]` and the isolated directory, and R0 records that the sandbox helper was unavailable. Career data is not sent until that result is reviewed.

If R0 shows that `tools=[]` still emits tool calls, or that the agent can read a canary file outside the temporary directory, R0 fails. Real job text and career evidence stay on the fake-client path until a passing isolation run is accepted.

### 21.9 Other reliability controls

- Job text is data inside the payload file. It is not interpolated into a shell command.
- Logs store request ids and status, not the description, the resume JSON, or contact values.
- The results server stays on `127.0.0.1`.
- One worker writes SQLite. The UI reads with a short connection.
- Model text that fails JSON schema validation is a failed operation.
- An unavailable model fails the request. The client does not switch models.
- Job Finder's wall-clock timer calls `run.cancel()` when the documented cancel operation is supported.

### 21.10 Milestone sequence

This is the only resume-intelligence sequence. Former M2 through M7 are the same work under these names. M8, M9, and M10 stay after R7.

| Milestone | Former name | Delivers | Acceptance |
| --- | --- | --- | --- |
| R0 | New gate | Cursor feasibility proof with synthetic data. No profile database and no production description. | Python receives JSON for an explicit model id, validates it, and records tool events. A canary outside the temp directory is not read. No repo file changes. Usage, if the API returns it, is reported. |
| R1 | M2, storage half; M7 page starts | Persistent request and description snapshot. Generate on the results page. Paste when fetch fails. No model. | Second click does not create a second active request for that requisition. Restart shows the same request. Board merge does not delete it. Master resume bytes unchanged. |
| R2 | M2, extraction half | Fake-client extraction and human accept/reject. | Same text yields the same hash. A fixture missing `kind` is rejected. `unspecified` is not treated as required. |
| R3 | M3 | Deterministic alignment against verified rows. | A career-wide-only match is not employer support. An unconfirmed role technology is not employer evidence. `supported_by_master_resume` rows are not generation evidence. |
| R4 | M4 | Fake client, integrity gate, versions, Markdown preview. | Changed employer, title, date, or unsupported technology blocks the version. Approving a blocked version fails. A content change creates a new version and drops the prior approval. |
| R5 | Provider half previously left inside M4 | Production Cursor client using the R0 isolation settings. | Fake-client tests still pass with no network. A live call uses the accepted model and the isolated directory. The app stores validated JSON only. |
| R6 | M5 | Simulated screening and two automatic refinement passes. | A flattering score does not approve a blocked version. The simulation label is visible. A third automatic refinement is refused. |
| R7 | M6, blob form; rest of the review page | Approved PDF blob and download. DOCX on demand. | Download returns the stored bytes. A hash mismatch refuses it. Unapproved versions do not get a stored PDF. |

R0 does not migrate `data/jobfinder.sqlite3` and does not wait on bulk approval. R1 does migrate that database, so R1 waits for final M1 acceptance. M8 remains a later, read-only description import and does not change `duplicate_key`. M9 waits for an approved-resume contract before `/apply-for-job` reads a version. M10 is unchanged.

The next milestone that can be authorized is R0. It has not been authorized to execute.

### 21.11 Stable requisition identity

`duplicate_key` in `Source/jobfinder/daily_jobs.py` is the company fingerprint plus the title fingerprint. `BoardJobStore.merge` keeps the higher directness score, then the higher keyword rank, then deletes every `board_jobs` row and inserts the survivors. Two postings that share a company and title become one board row. The losing URL is not stored. Discovery behavior stays as it is.

Resume records do not use `dedupe_key` as their identity.

- Primary requisition key: the application URL, lowercased host, tracking parameters removed, trailing slash removed. The path and an employer-stable query parameter such as a Greenhouse job id stay.
- Each description is an immutable snapshot: requisition key, content hash, company, title, both URLs, and the text. A changed description is a new snapshot. Versions point at the snapshot id.
- `dedupe_key` is stored only as a hint so the results page can find the current board row. A refresh that rewrites `board_jobs` does not move existing versions.
- An employer requisition id is stored when the pasted or fetched text contains one. It is metadata. It does not replace the URL key, because discovery does not extract those ids today.
- Company plus title is not a requisition key. The results page can start a resume only for the row that survived dedupe. A posting already dropped by merge cannot be reconstructed here. Changing that rule would be a discovery change and is out of scope.

### 21.12 Milestone 1 still open

M1 is not closed by this approval. Do not bulk-approve the real profile.

Remaining actions:

1. Phillip reviews the implemented corrections: one resume in the repo, preview-versus-authorize bulk approval, and separate claim destinations.
2. Phillip accepts M1 or lists further corrections. Acceptance does not include running `approve-import` or `approve-employer` on `data/jobfinder.sqlite3`.
3. Imported rows stay `supported_by_master_resume` until a later, individual confirmation. Those rows are not generation evidence.
4. Candidate-confirmed supplements stay distinct. The four unresolved-scope supplements are not employer claims.
5. Career-wide skills stay distinct from employer-specific experience.

`confirm`, `reject`, and `associate` already operate on one experience id. They are the later path for making a row generation-eligible. They are not part of closing M1.

### 21.13 Contact information

The header policy is confirmed email, then confirmed LinkedIn, and no phone.

`contact_details` and `profile_links` already have kind or label, value or URL, verification status, and evidence source. The importer records that the master resume had neither, and it does not invent them. The current profile CLI can list them through `show`, `export`, and `report`. It has no command that inserts or confirms a contact or a link. `confirm` takes an experience id.

A later milestone, before R4 renders a header, needs an explicit command to add those two values as `candidate_confirmed`. Until those rows exist, the header omits them. A phone row, if one is added later, is not rendered.

### 21.14 R0 proof of concept

R0 execution is authorized and stopped at the authentication/model-discovery checkpoint. The synthetic model request has not run.

On 2026-12-11 an isolated virtual environment was created at `.venv` with Python 3.11.0. That directory is already covered by `.gitignore`. `cursor-sdk` is not a production dependency in `Source/pyproject.toml`.

Phillip installed `cursor-sdk` into `.venv`. The installed version is 1.6.0. Interface inspection confirms `AgentOptions.tools`, `AgentOptions.disallowed_tools`, `LocalAgentOptions.sandbox_options`, `ModelSelection`, and `ModelParameterValue`.

This agent process does not inherit Phillip's `CURSOR_API_KEY`. A gitignored diagnostic script was created at `data/r0_cursor_diagnostic.py` for Phillip to run from the keyed PowerShell session. It prints SDK version, public account metadata, model metadata, and relevant interface signatures. It does not print the API key.

Running the diagnostic without a key exposed a local compatibility failure before authentication: `Cursor.me()` launches the SDK bridge and raises `AttributeError: module 'os' has no attribute 'get_blocking'` from `cursor_sdk._bridge._read_discovery`. The same Python reports no `os.get_blocking` or `os.set_blocking` on Windows. Model identifiers, account usage, and the synthetic request remain blocked until this SDK bridge issue is resolved in an authorized environment. The API key must not be pasted into chat, source, docs, or git.

Phillip created a dedicated WSL environment for R0 and the SILAC WSL distribution remains out of scope. Verified R0 environment:

- Distribution: `PersonalDev`
- Ubuntu: 24.04.5 LTS
- User: `aliendev`
- Python: 3.12.3
- Virtual environment: `/home/aliendev/.venvs/jobfinder-cursor`
- Repository path: `/mnt/c/Development/Personal Dev/jobfinder`
- Cursor SDK: 1.6.0
- API key: session-scoped environment variable, not pasted or stored in the repository

In `PersonalDev`, the Windows `os.get_blocking` failure does not occur. The SDK imports and exposes the expected interfaces. Authentication now fails with `PermissionDeniedError`: `permission_denied: [permission_denied] [permission_denied] Error`.

The diagnostic script now probes `Cursor.me()` and `Cursor.models.list()` independently. Documentation describes these as separate account/catalog calls. `PermissionDeniedError` means the caller is authenticated but lacks permission or entitlement for the requested operation. `Cursor.me()` may fail while `Cursor.models.list()` can still be useful, so model discovery must not be skipped just because identity lookup fails.

Phillip created a second temporary personal API key with all permissions enabled. That resolved the authorization failure. The earlier restricted key returned HTTP 403, `PermissionDeniedError`, and `SDK_ERROR_CODE_ROLE_FORBIDDEN`. The exact minimum permission set remains unknown and must be narrowed after R0. Do not continue treating the previous error as an unresolved account entitlement problem.

Successful model discovery returned 58 models. Verified entries relevant to R0:

- `grok-4.7`: parameters `context` (`256k`, `500k`), `reasoning_effort` (`low`, `medium`, `high`, `xhigh`), and `fast` (`false`, `true`). The catalog's default variant is `context=500k`, `reasoning_effort=high`, `fast=true`.
- `gpt-5.5`: parameters `context` (`272k`, `1m`), `reasoning` (`none`, `low`, `medium`, `high`, `extra-high`), and `fast` (`false`, `true`). The catalog's default variant is `context=1m`, `reasoning=medium`, `fast=false`. The `1m` context variants in the returned catalog only show `fast=false`; the `272k` variants include `fast=false` and `fast=true`.
- Related GPT 5.5-family entries also include `gpt-5.6-sol`, `gpt-5.6-terra`, and `gpt-5.6-luna`, each with `context`, `reasoning`, and `fast` parameters, but those are not `gpt-5.5`.

Recommended R0 synthetic model configuration:

```text
model id: grok-4.7
context=256k
reasoning_effort=high
fast=false
```

This is the smallest Grok 4.7 context option, the requested high reasoning level, and non-fast mode so R0 validates the quality-oriented path rather than the catalog's faster default. A later production decision may choose `context=500k` or `fast=true` after billing and output quality are reviewed.

The SDK supports explicit model selection through `ModelSelection(id=..., params=[ModelParameterValue(...)])`. Job Finder can validate a requested model id and parameters against `Cursor.models.list()` before agent execution. The SDK also returns run/model metadata in stream and result structures after execution, but R0 has not yet verified whether the actual resolved model and params are surfaced for this account because no inference request has run.

The first approved synthetic execution attempt used the recommended model configuration and requested `LocalAgentOptions.sandbox_options=SandboxOptions(enabled=True)`. It failed before a completed run with `BadRequestError: invalid_argument: Local SDK sandboxing was requested, but sandboxing is not supported in this environment. Disable local.sandboxOptions.enabled or remove ~/.cursor/sandbox.json to run without sandboxing.` The temporary directory was removed. This is now an R0 isolation finding: SDK sandboxing is not available in the current `PersonalDev` WSL environment.

The synthetic script was updated to report this error cleanly and to support a separately approved `--disable-sdk-sandbox` mode. Running without SDK sandbox would still use the temporary working directory, `tools=[]`, `disallowed_tools=["shell", "mcp", "task"]`, no MCP servers, `setting_sources=[]`, and `load_parent_rules=False`, but that is weaker than SDK-enforced sandboxing and requires explicit approval.

Phillip approved and ran the no-SDK-sandbox synthetic request with:

```text
model id: grok-4.7
context=256k
reasoning_effort=high
fast=false
--disable-sdk-sandbox
```

The run finished. The response was valid JSON and passed the script's schema checks. It used only synthetic data. The response correctly identified gaps instead of inventing PostgreSQL, message queues, deployment automation, employers, dates, metrics, or technologies. The temporary directory was removed.

Usage reported by `RunResult`:

```text
input_tokens=5763
output_tokens=4823
cache_read_tokens=2688
cache_write_tokens=0
total_tokens=10586
reasoning_tokens=4574
duration_seconds=68.447
```

`agent.get_usage()` returned zero tokens and zero cost for this local run. Treat that as inconclusive for billing because the run result did report token usage and cost may settle later or be visible only in the dashboard.

The original script reported `tool_activity_detected=True`. That boolean is no longer treated as reliable evidence because the detector used broad keyword matching over serialized transcript content.

The root cause of the original `tool_activity_detected=True` flag is the script's implementation, not retained proof of tool execution. It serialized the conversation object to JSON/text and returned true when any of the substrings `tool`, `shell`, or `mcp` appeared. That can be triggered by ordinary assistant text, tool definitions, SDK configuration metadata, or future unknown event payloads. The completed run's detailed transcript was not persisted, so R0 cannot reconstruct which exact field triggered the flag. Do not infer actual tool execution from the original boolean.

The script now distinguishes actual tool events from metadata using structured SDK message shapes:

- `SDKToolUseMessage` / message type `tool_call` means an actual tool invocation or result.
- Assistant content block type `tool_use` means an actual tool request embedded in assistant content.
- System messages with a `tools` field are tool metadata, not execution.
- Status, request, summary, usage, thinking, user, and task messages are lifecycle or ordinary events unless they contain a typed tool call.
- Unknown event types produce `tool_activity_cannot_be_determined`, not a false `no tool use`.

Offline fixture tests passed with zero failures. They demonstrated that the old substring logic false-positives for ordinary assistant text mentioning shell commands, tool definitions, and unknown metadata. It correctly flagged actual shell/MCP/tool-result fixtures, but it was too broad to support an R0 security conclusion.

R0-C production isolation investigation:

| Option | Enforcement | Status | Notes |
| --- | --- | --- | --- |
| Cursor local SDK sandbox | Documented SDK/product control, OS/sandbox helper enforced when available | Experimentally unavailable in PersonalDev WSL | Preferred if it can be made available. Current error says local SDK sandboxing is unsupported in this environment. |
| Local SDK, temp cwd, `tools=[]`, no MCP, no settings | SDK configuration plus process discipline | Experimentally ran synthetic inference | Good functional path but not enough for production security alone. The model process still runs under the user's account and sandbox is disabled. |
| Dedicated restricted Linux user | OS file permissions | Not implemented | Can limit repository/database access if Job Finder passes only payload files. Requires provisioning and careful mount permissions. |
| Docker or similar container | OS/container isolation, bind mounts, network policy | Not installed or tested | Strong candidate: mount only a temp payload directory, omit repo/data mounts, restrict network to Cursor endpoints if feasible. Adds operational dependency. |
| Native Linux outside WSL | OS permissions plus possible sandbox helper support | Not tested | May support Cursor sandbox better than WSL. Requires a dedicated host or VM. |
| WSL2 filesystem/mount restrictions | Windows/WSL mount config and Linux permissions | Not configured | Could reduce access to `/mnt/c`, but current repo path lives there. Broad changes could affect other work. |
| Cursor cloud agent | Cloud VM isolation | Not selected | It would not have local private SQLite files by default, which is good for isolation, but candidate data would leave the machine and cloud agent behavior/cost must be separately approved. |
| Headless CLI | Unknown | Not verified | `cursor agent --help` did not expose a usable noninteractive contract on Windows. Not a primary design. |

Recommended production isolation direction: keep the provider payload-only. Job Finder should assemble the minimal candidate/job JSON and run the provider in an isolated execution environment that cannot read the repository or SQLite files. If Cursor local SDK remains the provider, the next security investigation should prioritize a container or dedicated restricted Linux account where only a temporary payload directory is mounted/readable and no project settings, MCP servers, or custom tools are loaded. Until that is verified, R0-C production security remains not accepted.

R0-C checkpoint structure:

- R0-C.1: Docker runtime and offline container isolation. Accepted for offline container isolation.
- R0-C.2: Credential management, network security, and trusted container builds. Accepted.
- R0-C.3A: Controlled network egress implementation and validation. Accepted for synthetic testing.
- R0-C.3B: Containerized Cursor validation. HTTPS preparation is accepted. Live non-inference connectivity validation was authorized and executed once. Synthetic inference is not authorized.
- R0-C.4: Final production security and operational acceptance. Not started.

Docker environment inventory on 2026-12-11:

- Docker Desktop files are present at `C:\Program Files\Docker\Docker\Docker Desktop.exe`.
- Windows Docker CLI is present at `C:\Program Files\Docker\Docker\resources\bin\docker.exe`.
- Docker CLI version: 28.0.1.
- Docker Compose version: v2.33.1-desktop.1.
- Docker context list shows `default` and `desktop-linux`; `desktop-linux` is current.
- Docker Desktop was started for R0-C.1 validation. Docker Engine is available through `//./pipe/dockerDesktopLinuxEngine` on the `desktop-linux` context.
- Docker Desktop version is 4.39.0 and Docker Engine version is 28.0.1 on Linux/amd64.
- Windows service `com.docker.service` is stopped and manual.
- WSL distributions listed after Docker startup: `Ubuntu`, `docker-desktop`, and `PersonalDev` were running. The SILAC `Ubuntu` distribution was not accessed.
- `PersonalDev` Docker Desktop integration is not needed for the preferred architecture because Windows Python successfully invoked the Windows Docker CLI.
- Windows-hosted Python subprocess calls to `docker version` succeeded.
- `docker info` reported Linux containers, `overlayfs`, cgroup v1, and security option text `seccomp,profile=unconfined`; the R0-C.1 runtime probe nevertheless observed container process `Seccomp: 2`. Keep seccomp behavior on the R0-C.2/R0-C.4 verification list.

Preferred container-provider architecture candidate:

```text
Job Finder UI
  -> persistent generation request
  -> provider interface
  -> ephemeral isolated provider container
  -> Cursor SDK
  -> structured JSON on stdout
  -> application validation
  -> SQLite persistence
  -> human review and approval
  -> PDF generation
```

The Job Finder application remains on Windows unless a later architecture review approves migration. The provider receives only a request payload. It does not mount the repository, master resume, SQLite databases, job-board database, other WSL distributions, or the Docker socket.

Recommended first provider communication mechanism: an ephemeral container invoked by Python subprocess, with JSON request on stdin and JSON response on stdout. It is the simplest model to reason about: one request, one container, one timeout, automatic cleanup, and no direct database access. Persistent service and worker-queue options remain future optimizations after R0-C:

| Mechanism | Pros | Cons | Recommendation |
| --- | --- | --- | --- |
| Ephemeral container via subprocess/stdin/stdout | Small attack window, simple cancellation/cleanup, no provider-owned queue, easy payload boundary | Container startup latency, one process per request, Docker dependency | Preferred for first production design. |
| Persistent local provider service | Lower startup latency, easier warm SDK bridge reuse | Needs auth, API hardening, lifecycle management, logging discipline, port exposure | Defer until latency is proven unacceptable. |
| Persistent worker container with request queue | Better batch/concurrency story | More moving parts, queue security, recovery semantics, credential lifetime concerns | Defer until batch generation is designed. |

Proposed container controls:

- Linux image with Python 3.12 and pinned `cursor-sdk` 1.6.0.
- Dedicated non-root user `10001:10001`.
- Operation-specific temporary working directory, currently `/tmp`.
- Read-only root filesystem with explicit writable tmpfs mounts for `/tmp` and `/run`.
- No privileged mode and no host networking; offline validation uses `--network none`.
- Drop all Linux capabilities with `--cap-drop ALL`.
- `--security-opt no-new-privileges`.
- Seccomp was observed as enabled inside the container, but Docker Desktop's daemon-level security option output needs follow-up before final acceptance.
- CPU, memory, process, and wall-clock limits: `--cpus 0.50`, `--memory 128m`, `--pids-limit 64`, and a Windows Python subprocess timeout.
- No Docker socket mount.
- No host repository mount.
- No database or resume mounts.
- No access to other WSL filesystems through mounts.
- Automatic container removal after success, failure, cancellation, and timeout.

R0-C.1 implementation details:

- Container source lives under `Source/jobfinder/ai/providers/isolated_cursor/`.
- The provider entrypoint reads one JSON object from stdin, validates `request_id`, `operation_type`, `schema_version`, and `payload`, performs offline deterministic operations, and writes one structured JSON response to stdout.
- Sanitized diagnostics go to stderr. Request payloads, canary contents, credentials, and transcript content are not logged.
- The Windows runner invokes Docker with an argument list and passes JSON through stdin, not through command-line arguments or shell interpolation.
- No Cursor authentication, model discovery, inference, real candidate data, database access, or UI integration occurs in R0-C.1.
- The direct Docker build path attempted to install `cursor-sdk==1.6.0` from PyPI and failed because the container could not validate PyPI TLS in this environment. The offline tests used a host-vendored copy of the already installed pinned SDK. Production builds still need an approved package trust strategy.

Known possible SDK conflicts to test:

- The SDK bridge may need a writable home/cache/state directory.
- The SDK may need to spawn child processes inside the container.
- SDK local sandboxing may still be unsupported or may require kernel features not available in the container.
- A read-only root filesystem may require explicit writable locations.
- Network restrictions must still allow Cursor/Grok Build API endpoints.

Credential plan:

- Do not bake credentials into images, build args, repository files, docs, SQLite, logs, or command-line arguments.
- Prefer runtime environment injection from the Job Finder process after retrieving the credential from an approved OS/user secret store.
- Windows Credential Manager is a reasonable local store candidate for the Windows application. Docker secrets are mainly useful for swarm/service scenarios and are less natural for `docker run`.
- A secret file mounted read-only for one execution is possible but still appears as a mount in Docker inspection and must be removed immediately.
- Environment variables are convenient but can be exposed by Docker inspect to users with Docker access and may appear in process environments inside the container. Treat Docker access as privileged.
- The permanent key must use the narrowest permission set that supports model discovery and local SDK execution. The current all-permissions key is only an R0 diagnostic credential.

Network plan:

- Cursor SDK needs outbound network for authentication, model discovery, agent execution, and usage reporting. The exact host allowlist was not verified.
- Docker default bridge networking does not restrict outbound access and is not sufficient as a security boundary.
- Container-level `--network none` is incompatible with SDK execution.
- Host firewall rules, Docker network policy, or a controlled proxy could restrict egress once required Cursor/Grok Build endpoints are documented or observed.
- Until an allowlist is verified, network egress remains an unresolved R0-C item.

Provider-neutral request/response contract:

- Request: `request_id`, `operation`, `schema_version`, `model_config`, `deadline`, `payload`, and `cancellation_token` or cancellation channel.
- Response: `request_id`, `status`, `structured_result`, `validation_errors`, `provider_error`, `usage_metrics`, `cost_metrics`, and sanitized diagnostics.
- Cursor-specific transcript, agent ids, run ids, and SDK event structures stay inside the Cursor provider adapter and are not part of core Job Finder state except as sanitized execution history.
- The provider does not write SQLite, render PDFs, approve versions, or mutate application state.

R0-C acceptance tests:

- Offline/container checks try to read synthetic canaries placed where the repository, master resume, application databases, unrelated host files, and other WSL environments would be. Use test fixtures rather than real sensitive files where possible.
- Verify the container runs as non-root.
- Verify no host repository/database/master-resume mounts exist.
- Verify writes outside permitted temporary storage fail.
- Verify process, CPU, memory, timeout, and cleanup behavior.
- Verify credentials do not appear in provider stdout/stderr, app logs, SQLite, reports, or committed files.
- Verify Docker inspect exposure is understood and documented.
- Verify network restrictions, or document that unrestricted outbound network remains accepted risk.
- Later, with explicit approval, run one synthetic inference inside the isolated provider using the structured tool-event reporter. Successful inference is not proof of isolation; isolation tests must pass separately.

R0-C.1 offline validation results:

- `tests.test_r0c1_isolated_cursor_provider`: 7 tests passed.
- Verified Docker inspect configuration: user `10001:10001`, `Privileged=false`, `NetworkMode=none`, `ReadonlyRootfs=true`, `CapDrop=["ALL"]`, `SecurityOpt=["no-new-privileges"]`, `NanoCpus=500000000`, `Memory=134217728`, `PidsLimit=64`, no bind mounts, and tmpfs mounts at `/tmp` and `/run`.
- Runtime probe observed UID/GID `10001`, no effective or permitted capabilities, `NoNewPrivs=1`, `Seccomp=2`, root writes denied, `/tmp` writes allowed, no Docker socket, no outbound TCP connection under `--network none`, and synthetic host canary paths inaccessible.
- Successful execution, controlled nonzero failure, malformed JSON, timeout cancellation, and four concurrent requests all cleaned up their named containers.
- The provider imported `cursor-sdk` 1.6.0 offline and confirmed `Agent`, `AgentOptions`, `Cursor`, `LocalAgentOptions`, `ModelSelection`, and `ModelParameterValue` symbols.
- The full local unit-test suite was also run; it failed one unrelated existing test because markdown files under `Jobs Applied/` are present on disk. The R0-C.1 tests passed.

R0-C.2 package and TLS findings:

- The direct Docker build failed because PyPI traffic is intercepted by Norton Web/Mail Shield. Host Python validates the presented `pypi.org` certificate because Windows/OpenSSL trust includes the Norton Web/Mail Shield root. The Linux container sees the same leaf certificate and issuer but does not trust that root, so pip fails with `SSLCertVerificationError: unable to get local issuer certificate`.
- Docker Desktop reports HTTP and HTTPS proxy settings in `docker info`; proxy values were not recorded. The provider container itself had no proxy, pip index, `PIP_CERT`, `REQUESTS_CA_BUNDLE`, or `SSL_CERT_FILE` environment overrides.
- Disabling TLS verification, using `--trusted-host`, installing an unverified CA, or changing Docker Desktop proxy settings is not approved. If direct container pip installs are required later, Phillip must approve a trusted CA/proxy configuration change.
- R0-C.2 implemented a reproducible wheelhouse build path instead of copying an installed Python environment. Wheels are fetched with a validating host TLS connection, checked against PyPI's published SHA-256 digests, stored under gitignored `data/r0c2-wheelhouse/`, and installed inside Docker with `pip install --no-index --find-links /tmp/wheelhouse --require-hashes -r /tmp/requirements.lock`.
- The lock file is `Source/jobfinder/ai/providers/isolated_cursor/requirements.lock`. It pins `cursor-sdk==1.6.0`, `httpx==0.29.0`, `httpcore==1.0.9`, `anyio==4.16.0`, `certifi==2026.11.20`, `h11==0.16.0`, `idna==3.22`, and `typing-extensions==4.16.0`.
- The Cursor SDK wheel selected for the Linux provider is `cursor_sdk-1.6.0-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl` with SHA-256 `e52c5e11bd8560e2b97178f83c39bac3b4e2b35afc2b466df88fbd2eef8ab709`. This is Linux x86_64 and Python 3 compatible.
- Base image digest observed during builds: `python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`. Production should pin by digest after review.
- The previous host-vendored fallback copied packages from `.venv` into the image. That was useful for R0-C.1 isolation testing but is not a production-trusted build strategy because provenance and platform integrity depend on an existing environment.

R0-C.2 credential findings:

- Recommended storage for production is Windows Credential Manager accessed by the Windows-hosted Job Finder application. It fits the intended one-time user configuration and avoids repository, SQLite, Docker image, and per-request manual entry storage. A DPAPI-protected file is a secondary option if Credential Manager access is not implemented. Session-scoped environment variables remain acceptable only for diagnostics.
- No real credential was stored in R0-C.2. Tests used a synthetic canary credential only.
- Recommended runtime injection is a dedicated stdin envelope: `credentials` and `request` are separate top-level fields, the credential is not in Docker environment variables, Docker command-line arguments, image layers, Docker config, or the operation payload. The provider adapter must pass the credential to SDK options only and must never forward it as prompt/model content.
- Environment variable injection was tested with a synthetic secret and is not recommended: Docker inspection exposed the value in container configuration.
- Secret-file injection is not preferred for the first implementation because it requires a mount or file copy lifecycle and creates more cleanup and Docker inspection surface. Docker Swarm secrets do not naturally apply to standalone `docker run`.
- Protection is against ordinary application data paths, logs, container config, and accidental diagnostics. It is not protection against a host administrator or a user with Docker administrative access.

R0-C.2 credential redaction validation:

- `tests.test_r0c2_isolated_cursor_security`: 7 tests passed.
- Synthetic stdin credential delivery did not expose the credential in provider stdout, provider stderr, structured response JSON, timeout/cancellation report fields, or Docker container configuration.
- Docker image history did not contain the synthetic credential.
- Repository search for the full synthetic canary value returned no matches.
- A deliberate synthetic env-var injection test confirmed the secret appears in `docker inspect`, documenting why env injection is not the preferred design.

R0-C.2 network and seccomp findings:

- SDK docs confirm custom `httpx` clients can configure proxies, but an application-configured proxy alone does not block direct outbound connections. Network restriction must be enforced independently by Docker networking, a controlled egress gateway/proxy, or host firewall policy.
- SDK docs do not publish a complete endpoint allowlist for authentication, model discovery, local agent execution, usage reporting, cancellation, and bridge operation. R0-C.2 therefore cannot claim a complete allowlist.
- Offline tests keep `--network none`; outbound TCP to `1.1.1.1:443` and DNS lookup of `pypi.org` both fail inside the provider container. This validates the deny-all baseline only.
- Recommended R0-C.3/R0-C.4 direction is a Docker internal network where the provider container can reach only an approved egress gateway/proxy. The gateway should enforce destination allowlists and log sanitized connection metadata. Do not use Docker default bridge networking as a security control.
- `Seccomp=2` means the Linux kernel has the process in seccomp filter mode. It does not identify the exact policy. Docker inspect does not name a custom seccomp profile; R0-C.2 treats the observed mode as evidence that a filter is active, not proof that the policy is sufficient.

R0-C.2 minimum API key permission findings:

- Public SDK docs state that user API keys and service account keys are supported for local and cloud runs; Team Admin keys are not supported.
- Docs state repository-scoped keys cannot create no-repo cloud agents. The Job Finder design uses local agents in a container, so this does not directly answer the minimum local-agent permission set.
- Docs state local `agent.get_usage()` may return `403 feature_unavailable` until usage access is enabled per account. This matches the need to treat usage/cost as separately gated from run execution.
- Docs do not specify a narrower permission combination for `Cursor.me()`, `Cursor.models.list()`, local agent creation, local agent execution, cancellation, or usage reporting. The earlier restricted-key `403` therefore remains unresolved. A later controlled live permission test is required before production credentials are finalized.

R0-C.2 regression finding:

- The full unit suite failure is `BulkApprovalTests.test_resume_inventory_lists_only_document_resumes` in `Source/tests/test_career_profile.py`. The assertion expects only `Documentation/current-resume.md`.
- `inventory_resumes()` now also finds ignored, untracked apply-for-job artifacts: `Jobs Applied/software-engineer-ii-f53c89c0/resume.md` and `Jobs Applied/software-engineer-ii-f53c89c0/resume-review.md`.
- The files are matched by `.gitignore` rule `/Jobs Applied/` and are not tracked by Git. They are generated application artifacts from the standalone apply-for-job workflow, not R0-C container output.
- Recommended correction, pending approval: either exclude `Jobs Applied/` from resume inventory because it is private generated output, or update the test to use a temporary fixture root so it does not depend on private working-tree artifacts. Do not delete the generated application files.

R0-C.3A trusted build finalization:

- The provider Dockerfile now pins the base image as `python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`.
- The normal trusted build uses the R0-C.2 Linux wheelhouse and `requirements.lock`; it does not copy packages from an installed Python environment. The host-vendored SDK build remains explicitly diagnostic fallback only.
- Rebuild verification is the focused R0-C test suite plus a runtime package probe confirming `cursor-sdk` 1.6.0 imports and exposes the expected SDK interfaces.
- Current local provider image tag remains `jobfinder-r0c1-cursor-provider:local`; this is a diagnostic tag name, not a milestone status.

R0-C.3A controlled egress architecture:

```text
provider container
  -> Docker internal network only
  -> egress gateway container
  -> separate Docker egress network
  -> allowlisted synthetic destination containers
```

Enforcement mechanism:

- The provider attaches only to a Docker network created with `docker network create --internal`. That network has no direct route to Docker's external bridge or the internet.
- The gateway attaches to both the internal network and a separate egress network. It is the only path from the provider side to the egress side.
- The gateway enforces an exact `host:port` allowlist before DNS resolution or connection. Non-allowlisted hosts, IP literals, alternate ports, and CONNECT tunneling are denied.
- The provider does not receive Docker socket access, host mounts, host networking, or a second network attachment, so ordinary direct connections cannot bypass the gateway.
- This protects against normal provider code paths and accidental direct network use. It does not protect against a compromised Docker daemon, host administrator, or a deliberately privileged container configuration.

Gateway security configuration:

- The gateway uses the same trusted provider image and runs as `10001:10001`.
- It uses `--read-only`, tmpfs `/tmp`, `--cap-drop ALL`, `--security-opt no-new-privileges`, memory and process limits, no host mounts, no Docker socket, and no privileged mode.
- It logs sanitized request method/client metadata only and does not log URLs.

R0-C.3A synthetic network validation:

- `tests.test_r0c3a_network_egress`: 4 tests passed.
- Focused R0-C suite: 18 tests passed across R0-C.1, R0-C.2, and R0-C.3A.
- Allowed synthetic destination through the gateway returned HTTP 200 and the expected marker.
- Denied synthetic destination through the gateway returned HTTP 403.
- Direct provider connections to allowed, denied, and unrelated egress-side containers failed.
- Provider DNS resolved the gateway but not egress-side service names, preventing DNS from providing a bypass.
- Docker TCP probe to `host.docker.internal:2375` failed and `/var/run/docker.sock` was absent.
- Gateway failure caused controlled provider probe failures rather than falling back to direct access.
- Concurrent provider requests through the same gateway succeeded without interference.
- Cleanup verification found no remaining `jobfinder-r0c3a-*` containers or networks.

Network limitations still unresolved:

- R0-C.3A used synthetic HTTP services only. It did not authenticate to Cursor, discover live Cursor endpoints, or test SDK streaming traffic.
- Official SDK documentation confirms API-key authentication, model listing, agent creation/execution, cancellation, usage, custom HTTP clients, and proxy support, but it does not publish a complete endpoint allowlist.
- Static SDK inspection shows a local bridge process and Connect RPCs between Python and the bridge over loopback, plus API-key propagation to bridge calls. It does not reveal a complete set of remote Cursor/Grok Build hosts.
- R0-C.3B should perform endpoint discovery with a synthetic credential and the gateway in fail-closed mode: start with an empty or narrow allowlist, log sanitized denied destinations, add only reviewed destinations, and rerun. Do not silently permit arbitrary outbound traffic.

R0-C.3A credential envelope validation:

- The stdin credential envelope is preserved. The credential remains separate from the operation payload and is not included in structured responses or diagnostics.
- R0-C.3A did not store or use any real credential. Future SDK code may need to hold the credential in provider process memory or pass it to SDK options. If the SDK requires process-local environment variables, that exposure must be documented separately from Docker container configuration exposure.

Resume inventory correction:

- `Jobs Applied` was added to `SKIP_DIRECTORIES` in `resume_inventory.py`.
- The test now uses a temporary fixture root and verifies that `Documentation/current-resume.md` and another legitimate documentation resume file remain eligible while generated `Jobs Applied/.../resume.md` and `resume-review.md` are excluded.
- Existing application records were not deleted, modified, or relocated. The master resume was not changed.

Prepared R0-C.3B procedure, not executed:

- Build the trusted provider image from the hashed wheelhouse.
- Start the controlled gateway and internal Docker network.
- Inject a synthetic credential through the stdin envelope.
- Run one synthetic request with model `grok-4.7`, `context=256k`, `reasoning_effort=high`, and `fast=false`.
- Require structured JSON output, schema validation, structured tool-event reporting, requested-versus-reported model configuration, token usage, cost where available, duration, resource metrics, timeout/cancellation checks, credential redaction, and container/network cleanup.
- Successful inference is not proof of production isolation; R0-C.1 through R0-C.3A isolation checks remain separate acceptance evidence.

R0-C.3B HTTPS compatibility preparation:

- R0-C.3A denied CONNECT. That is incompatible with ordinary HTTPS proxying if the SDK bridge or its HTTP stack must use an HTTP proxy for HTTPS destinations, because HTTPS through an HTTP proxy normally uses CONNECT to establish an end-to-end TLS tunnel.
- SDK documentation confirms Python clients accept custom `httpx` clients with proxy configuration. This is documented for the Python SDK client/bridge control path. Static SDK inspection shows the local bridge is a subprocess and inherits the provider environment. It also shows the bundled bridge includes Undici with ProxyAgent/WebSocket support. It does not prove that the bridge honors `HTTP_PROXY` or `HTTPS_PROXY` for every remote Cursor call.
- Static bridge protocol inspection shows streaming Connect RPCs between Python and the local bridge for send/observe/download operations. It does not reveal a complete remote Cursor endpoint list or whether remote traffic uses HTTP/2, WebSocket, long-polling, or another streaming transport.
- R0-C.3B therefore cannot claim Cursor compatibility based only on synthetic HTTP/HTTPS tests. The later live connectivity test must validate bridge proxy behavior and endpoint access while fail-closed.

Narrow HTTPS CONNECT support:

- The egress gateway now supports CONNECT only for exact allowlisted `host:port` targets.
- IP-literal CONNECT targets are rejected.
- Non-allowlisted hosts, alternate ports, loopback/link-local/multicast/unspecified addresses, and CONNECT tunneling to arbitrary destinations are denied.
- The gateway resolves the target after allowlist validation and validates resolved addresses before connecting. Synthetic Docker-network private addresses are allowed only when `R0C3A_ALLOW_PRIVATE_TARGETS=1`, which is used for tests; production Cursor allowlists should not enable private targets unless explicitly approved.
- The gateway does not intercept TLS and does not disable certificate validation. TLS validation remains end-to-end between provider process and destination.
- Gateway logs remain sanitized and do not include URL queries, request bodies, credentials, authorization headers, or CONNECT target details.

R0-C.3B HTTPS validation results:

- `tests.test_r0c3b_https_gateway_preparation`: 4 tests passed.
- Focused R0-C suite: 22 tests passed across R0-C.1, R0-C.2, R0-C.3A, and R0-C.3B preparation.
- Full regression suite: 121 tests passed.
- Synthetic HTTPS destination with a per-request trusted test certificate succeeded through CONNECT.
- The same synthetic HTTPS destination without the test CA failed TLS verification.
- Denied HTTPS destination, alternate unapproved port, and IP-literal CONNECT attempts were rejected with HTTP 403.
- Direct provider TCP to the HTTPS destination remained blocked by the internal network boundary.
- Gateway failure failed closed.
- Concurrent HTTPS probes succeeded without interference.
- Synthetic stdin credential canary did not appear in stdout, stderr, or structured response.
- Cleanup verification found no remaining `jobfinder-r0c3b-*` containers or networks.
- Checkpoint cleanup verification found no remaining `jobfinder-r0c3a-*` or `jobfinder-r0c3b-*` containers or networks.

Initial Cursor endpoint allowlist:

No complete allowlist is established yet. The only defensible initial live-test policy is fail-closed with reviewed additions. Candidate destinations must be learned from official documentation, static SDK/bridge configuration, and sanitized denied-destination logs during an explicitly authorized live connectivity test.

| Destination | Port | Purpose | Evidence | Status |
| --- | --- | --- | --- | --- |
| Unknown Cursor/Grok Build API host(s) | 443 | Authentication, model discovery, local agent execution, cancellation, usage reporting | SDK docs describe these operations but do not publish hostnames in the fetched documentation; static bridge files do not expose a complete hostname set. | Unknown; must fail closed until discovered and approved. |
| `pypi.org` / `files.pythonhosted.org` | 443 | Build-time wheel acquisition only | PyPI JSON/wheel download for R0-C.2; not runtime provider traffic. | Not part of runtime allowlist. |

Sanitized denied-destination reporting for R0-C.3B:

- Record timestamp, requested hostname, port, operation phase, and decision (`denied_missing_allowlist`, `denied_ip_literal`, `denied_prohibited_address`, `allowed`).
- Do not record request bodies, credentials, authorization headers, cookies, URL query strings, prompts, candidate data, or full response bodies.
- Do not auto-add denied destinations. Each addition requires review.

Proposed authenticated connectivity test, not executed:

1. Build the trusted provider image from the hashed wheelhouse.
2. Start the internal network, egress network, and gateway with an initially empty or minimal allowlist.
3. Inject a real credential only through the stdin credential envelope.
4. Run a non-inference connectivity operation that calls `Cursor.me()` and `Cursor.models.list()` only.
5. Capture sanitized gateway allow/deny decisions, SDK startup errors, credential redaction results, model catalog presence for `grok-4.7`, and cleanup status.
6. If a destination is denied, fail closed and stop. Review the sanitized hostname/port before rerunning with an expanded allowlist.

Executed live connectivity validation:

- Host: Windows PowerShell with Windows-hosted Docker Desktop.
- Earlier WSL attempt: failed before any live request because Docker CLI integration was unavailable in the `PersonalDev` distro. No Docker Desktop or WSL setting was changed.
- SDK operations: `Cursor.me()` and `Cursor.models.list()` only.
- Credential delivery: stdin credential envelope. The key was not placed on the command line, in Docker configuration, in build arguments, in image layers, in docs, or in repository files.
- Allowlist: `api2.cursor.sh:443`, statically identified in the SDK bridge bundle as the normalized Cursor API endpoint.
- Provider resources: 1 CPU, 512 MB memory, pids limit 128.
- Result: failed closed. The SDK bridge initialized, but the SDK returned `InternalServerError`, code `internal`, status `500`, during the connectivity phase.
- Authentication: not verified successful.
- Model discovery: not verified successful.
- `grok-4.7` / `256k` / high reasoning / non-fast availability: not verified.
- Gateway compatibility: not verified. The gateway recorded no CONNECT allow/deny decisions, so the run does not prove that the SDK bridge honored `HTTP_PROXY`/`HTTPS_PROXY`.
- Resource observation: provider operation duration 2.435 seconds, max RSS 37,852 KB, user CPU 0.578 seconds, system CPU 0.1 seconds.
- Redaction: sanitized artifacts checked 8 locations and did not contain the credential.
- Cleanup: no `jobfinder-r0c3b-live-*` containers or networks remained.
- No automatic retry was performed.

Remaining live connectivity blocker:

The current live result is insufficient for synthetic inference authorization. The next diagnostic step needs explicit review because additional live runs are not automatic. Useful options are limited to preserving the same security envelope while adding sanitized bridge diagnostics or identifying the documented SDK bridge proxy configuration. Do not bypass the gateway, disable TLS verification, add wildcard endpoints, enable unrestricted Docker networking, or weaken container restrictions.

Focused bridge diagnostic findings:

- R0-C.3B live connectivity is not accepted.
- Python starts the SDK bridge through `Bridge.launch()` and `subprocess.Popen()`.
- Python reads bridge discovery from stderr and then communicates with the bridge over local HTTP Connect RPCs.
- The provider process environment is copied into the bridge subprocess.
- The bridge launches successfully under the hardened container profile with 1 CPU, 512 MB memory, and pids limit 128.
- Sanitized process inspection confirms uppercase and lowercase proxy variables reach the bridge subprocess.
- The provider resolves and connects to the gateway on the internal Docker network.
- `/tmp` and `HOME=/tmp` are writable; root remains read-only. No additional writable runtime path was demonstrated as required.
- Gateway instrumentation now records sanitized CONNECT decisions, plain HTTP proxy decisions, and HTTP parse errors.
- Static bridge inspection identifies `https://api2.cursor.sh` as the normalized Cursor API endpoint, but it does not prove supported bridge-to-Cursor proxy configuration.
- Static inspection found Python custom HTTP client support for Python-to-bridge communication, not proof that the same configuration applies to bridge-to-Cursor networking.

Most likely root cause:

The failure most likely originates in the local SDK bridge or its bridge-to-Cursor networking path. The bridge starts and receives proxy configuration, the gateway is reachable and instrumented, and synthetic HTTPS through the gateway works. The previous live run returned SDK `InternalServerError` 500 with no gateway CONNECT decisions, so the error should not be treated as proven remote Cursor service behavior.

Prepared targeted live diagnostic, not executed:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.providers.isolated_cursor.live_connectivity_runner --bridge-debug
```

This proposed run requires separate approval. It would keep the same stdin credential envelope, trusted image, `api2.cursor.sh:443` allowlist, controlled gateway, resource limits, and container restrictions. The only intended diagnostic changes are adding lowercase proxy variables alongside uppercase variables, enabling `CURSOR_SDK_LOG=debug`, and redacting the API key before writing any diagnostic artifact.

Final targeted diagnostic attempt:

- The diagnostic command was authorized and run from Windows PowerShell.
- Docker Desktop's Linux engine pipe was unavailable, so the trusted image build failed before any provider container, gateway container, or SDK operation started.
- No live `Cursor.me()` or `Cursor.models.list()` call was executed.
- Credential redaction passed for the sanitized setup-failure artifact.
- No automatic retry was performed and Docker Desktop was not started or reconfigured.
- The SDK bridge/proxy blocker remains unresolved because this attempt produced no SDK or gateway traffic evidence.

Replacement targeted diagnostic with Docker ready:

- Docker Desktop was started without changing settings. Docker client/server 28.0.1, `desktop-linux`, Linux engine, and `docker info` were verified before requesting credentials.
- The trusted provider image built from the verified wheelhouse before credential entry.
- The approved diagnostic command was executed with `--bridge-debug`.
- The provider used uppercase and lowercase proxy variables, loopback-only `NO_PROXY`/`no_proxy`, stdin credential envelope, `api2.cursor.sh:443` allowlist, 1 CPU, 512 MB memory, pids limit 128, read-only root filesystem, dropped capabilities, `no-new-privileges`, internal provider network, and controlled gateway.
- The SDK bridge initialized and Python-to-bridge communication began. SDK debug output recorded one unary `sdk.v1.SdkCursorService/Me` attempt.
- The SDK returned `InternalServerError`, code `internal`, status `500`, not retryable, with no request id.
- `Cursor.models.list()` was not reached, so model discovery and `grok-4.7` configuration availability were not verified.
- The gateway started and was ready, but recorded no CONNECT decisions, HTTP decisions, or parse-error decisions.
- Credential redaction passed; no API key environment variable was present.
- Cleanup passed; no `jobfinder-r0c3b-live-*` containers or networks remained.

Architectural recommendation:

Suspend Cursor SDK integration in the current controlled-gateway design. The bridge can start and receive proxy configuration, but the SDK repeatedly fails with an internal 500 before observable gateway traffic. Do not run another speculative SDK troubleshooting cycle, weaken isolation, expand allowlists, or bypass the gateway.

Provider reassessment:

- Direct model API integration: strongest next candidate. It should offer explicit HTTP client/proxy control, ordinary endpoint allowlisting, clearer usage/cost accounting, and simpler failure attribution. Requires new provider implementation and provider-specific schema/usage mapping.
- Restricted PersonalDev SDK execution: known to work for prior no-sandbox synthetic testing, but weaker fit for Windows-hosted Docker isolation and would require separate credential/network controls.
- Cursor cloud execution: may avoid local bridge constraints but changes execution semantics, credential handling, billing controls, data residency, and provider behavior.
- Alternative supported Cursor SDK networking: acceptable only if Cursor documents or provides a supported bridge-to-Cursor proxy configuration compatible with enforced egress.
- Manual provider fallback: safest from an automation/security standpoint, but does not satisfy the intended generation workflow.

Revised roadmap after Cursor SDK suspension:

- Cursor SDK provider integration is suspended. Preserve the implementation and findings, but do not run additional SDK authentication, model discovery, agent creation, or inference requests.
- Workstream A, application functionality: M1 final acceptance; R1 job description acquisition and persistence; R2 structured requirements extraction; R3 candidate evidence matching and gap analysis; R4 resume generation framework and version management; R6 simulated screening and refinement framework; R7 approved document generation. Use deterministic mock providers and synthetic fixtures where model-shaped outputs are required.
- Workstream B, production AI provider: direct API provider evaluation; provider selection; credential and billing requirements; synthetic provider validation; security and privacy acceptance; R5 production provider integration.
- R1 through R4 no longer wait for a production provider. R5 remains mandatory before real candidate information is transmitted to an external AI service.

Direct API provider assessment:

| Provider | Candidate models | Strengths | Open questions |
| --- | --- | --- | --- |
| xAI direct API | `grok-4.7` | Official docs list 500k context, configurable reasoning, Responses API, OpenAI-compatible Python usage with `https://api.x.ai/v1`, structured outputs with schema conformance, function calling, usage fields including reasoning tokens and cost ticks, and $2 input / $6 output per 1M token pricing. | Requires separate xAI API key/billing. Privacy, retention, rate limits, and key scopes need review before real candidate data. |
| OpenAI direct API | GPT-6.2 Sol, GPT-6.1 Terra | Official docs list Responses API, strict structured outputs, explicit model selection, large context, Python SDK support, usage reporting, and standard HTTPS endpoints. GPT-6.2 Sol is $2 input / $10 output; GPT-6.1 Terra is $1 / $5. | API billing is separate from ChatGPT unless credits apply. Project key permissions, retention, and spend limits need setup. |
| Anthropic direct API | Claude Sonnet 5.5, Opus 5.5, Fable 5.2 | Official docs list Messages API, current 1M-token models, adaptive thinking, tool use, Models API capability reporting, and structured-output guidance. Sonnet 5.5 is $2 input / $10 output. | JSON schema support and thinking accounting need synthetic validation. API billing/key separate from Claude chat plans unless included credits apply. |

Operational cost estimates:

Assumptions: prior synthetic workload equals one generation: 5,763 input tokens and 4,823 billed output tokens. Reasoning token billing differs by provider; estimate treats reasoning as part of billed output unless provider-specific validation proves otherwise. Screening or each refinement is estimated as one additional equivalent call.

| Provider/model | One generation | Generation + screening | Generation + screening + 2 refinements | 25 simple generations/mo | 50 simple generations/mo | 100 simple generations/mo |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| xAI Grok 4.7 | $0.04 | $0.08 | $0.16 | $1.01 | $2.02 | $4.05 |
| OpenAI GPT-6.2 Sol | $0.06 | $0.12 | $0.24 | $1.49 | $2.99 | $5.98 |
| OpenAI GPT-6.1 Terra | $0.03 | $0.06 | $0.12 | $0.75 | $1.49 | $2.99 |
| Anthropic Claude Sonnet 5.5 | $0.06 | $0.12 | $0.24 | $1.49 | $2.99 | $5.98 |
| Anthropic Claude Opus 5.5 | $0.12 | $0.24 | $0.48 | $2.99 | $5.98 | $11.95 |
| Anthropic Claude Fable 5.2 | $0.24 | $0.48 | $0.96 | $5.98 | $11.95 | $23.90 |

Recommended provider and isolation:

- First Workstream B evaluation target: xAI direct API with `grok-4.7`.
- Recommended execution architecture: Windows-hosted direct HTTPS client behind the provider interface, not an autonomous Docker agent. Keep operation-specific payloads, no provider file/database access, no shell/tool invocation, OS credential storage, explicit endpoint allowlist, TLS verification, timeout/cancellation, structured response validation, sanitized diagnostics, application-owned persistence, and human approval.
- Docker and the controlled gateway remain reusable if a future provider needs autonomous execution or independently enforced egress, but they are not automatically required for a narrowly scoped direct HTTP client.

Provider-neutral interface requirements:

- Request: `request_id`, `schema_version`, `operation_type`, `model_config`, `payload`, `deadline`, `cancellation_token`, and optional `diagnostic_level`.
- Response: `request_id`, `schema_version`, `status`, `structured_result`, `schema_validation`, `provider_errors`, `usage`, `cost`, `duration_ms`, `model_report`, and sanitized `diagnostics`.
- Providers: deterministic mock provider returns fixtures; direct API provider performs one schema-constrained HTTPS call; manual provider waits for human-supplied JSON; suspended Cursor SDK provider remains disabled.
- Application-owned logic: candidate evidence eligibility, integrity rules, approval state, persistence, rendering, PDF generation, and human gates.

Milestone 1 final acceptance procedure:

1. Generate and review the private report: `python -m jobfinder.cli profile report`.
2. Validate deterministic profile checks: `python -m jobfinder.cli profile validate`; acceptance requires zero error findings. Overlapping employment info findings can be accepted as known resume facts.
3. Preview imported-record approval: `python -m jobfinder.cli profile approve-import --preview`.
4. Optionally preview employer-scoped approval with `profile approve-employer --employment <employment_id> --preview`.
5. Phillip decides whether M1 is accepted with imported rows still not generation-eligible, or whether to authorize a specific import/employer approval.
6. Do not bulk approve without an explicit `--authorize` command from Phillip.

Milestone 1 final technical review on 2026-12-11:

- The canonical private review report was refreshed at `data/career-profile-review.md`.
- Inventory: 10 employment records, 95 experience records, 26 career-wide skills, 71 imported master-resume records awaiting candidate verification, 24 candidate-confirmed supplemental records, 4 candidate-confirmed unresolved-scope records, and 0 rejected records.
- Contact inventory: 0 contact details and 0 profile links. The resume contact policy remains primary email plus LinkedIn profile and no telephone number. The schema can store contact details and profile links, but CLI insertion/confirmation support is incomplete and should be handled as a future scoped task.
- Validation: zero errors. Seven overlapping-employment findings are informational and require candidate review rather than automatic correction.
- Eligibility: candidate-confirmed claims are eligible only for their confirmed scopes; imported `supported_by_master_resume` records remain ineligible; career-wide skills are not employer-specific evidence; unresolved scope remains unresolved; generated `Jobs Applied/` artifacts are excluded from authoritative resume inventory.
- Full regression: `python -m unittest discover -s tests` ran 121 tests, 121 passed, 0 failed, and 0 skipped.
- Recommendation: ready for Phillip's technical acceptance decision. This does not approve candidate evidence for real resume generation.

Outstanding candidate decisions before real resume generation:

- Approve or reject imported master-resume records, either by import hash or employer-scoped review.
- Reconcile reported differences for ASEA end date, title punctuation, LinkedIn URL, and Episerver/Optimizely wording.
- Confirm whether overlapping month ranges represent concurrent employment or date-line precision.
- Confirm primary email and LinkedIn values after contact-entry support exists.
- Resolve employer attribution for GitHub Actions, MCP integration, AI agents, and tool calling if employer-specific claims are desired.

R1 implementation plan:

- Add job-description persistence keyed by normalized application URL, separate from `dedupe_key`.
- Store complete description text, source URL, acquisition method, source label, content SHA-256, acquired timestamp, version number, active/superseded status, and provenance.
- Add a results-page "Description" action for each saved board job. Initial acquisition path is manual paste; later read-only fetch can be added where allowed.
- Save content changes as new versions; do not overwrite history.
- Tests: URL normalization, stable identity, manual paste save, content hash/versioning, duplicate application URL behavior, missing-description status, empty/invalid paste handling, provenance rendering, SQLite migration, and no production AI call.
- Acceptance: a complete description can be saved and reviewed, survives restart, remains linked to normalized application URL, versions on content change, and requires no production AI provider.

Architectural decision point:

- Continue Cursor SDK only if a supported, enforceable proxy path is documented or verified without weakening isolation.
- If the bridge cannot be made to use the controlled gateway, stop expanding the current proxy implementation and evaluate an alternative isolation architecture or provider.
- The provider interface remains the stable Job Finder boundary; Cursor SDK is replaceable and must not become the foundation of application persistence, validation, or approval workflow.

Proposed synthetic inference test, not executed:

1. Use the accepted model configuration: `grok-4.7`, `context=256k`, `reasoning_effort=high`, `fast=false`.
2. Use fictional candidate/job payload only, preferably the successful R0 synthetic payload.
3. Require structured JSON response, schema validation, factual integrity review, structured tool-event report, requested-versus-reported model configuration, token/cost/duration/resource metrics, gateway decisions, credential redaction, and container/network cleanup.
4. Report tool activity as indeterminate if structured event evidence is unavailable. Do not use the old keyword detector.
5. Do not treat successful inference as production isolation acceptance.

R0-C.3B resource recommendation:

- Offline import/bridge-path probe under the current 128 MB limit used about 30 MB RSS and confirmed the bundled bridge path exists.
- That probe did not launch the bridge, authenticate, stream, or execute a run. A live SDK test should keep restrictions but start with a higher explicit limit: 1 CPU, 512 MB memory, and `--pids-limit 128`.
- Do not auto-retry with larger resources. If the live test fails due to resource limits, stop and request approval for the next limit.

Current R0/R1 acceptance:

- R0-A Connectivity: accepted.
- R0-B Functional feasibility: accepted for synthetic testing.
- R0-C.1 Docker runtime and offline container isolation: accepted.
- R0-C.2 Trusted builds and synthetic credential handling: accepted.
- R0-C.3A Controlled network egress: accepted for synthetic testing.
- R0-C.3B HTTPS preparation: accepted.
- R0-C.3B Live Cursor SDK connectivity: failed and not accepted.
- R0-C.3B Synthetic containerized inference: not authorized.
- R0-C.4 Cursor SDK production acceptance: suspended.
- Cursor SDK provider integration: suspended.
- M1 technical architecture: accepted.
- M1 candidate evidence approval: separate and incomplete.
- R1: accepted.
- R2: accepted.
- R3: accepted.
- R4: authorized for implementation.
- R5-R7: not authorized.

R1 implementation notes:

- R1 adds manual job-description acquisition, persistence, review, editing, and versioning to the existing results page.
- R1 stores descriptions in SQLite, not per-job Markdown files.
- The R1 tables live in the board/results database path because they are tied to discovered job identity and the results page. The career profile database remains separate and is not modified.
- Stable job identity is the SHA-256 of the normalized application URL. Normalization lowercases scheme/host, removes URL fragments and default ports, rejects credentials and non-HTTP(S) URLs, and preserves path/query content to avoid dropping requisition identifiers.
- Schema additions are `job_description_meta`, `job_description_jobs`, and `job_description_versions`.
- The current version is explicit. Description versions are immutable; changed content creates a new version; identical content is deduplicated by per-job content SHA-256.
- Acquisition method for R1 is `manual_paste`. The saved text is available for review but is not characterized as automatically retrieved, independently verified, or confirmed complete.
- The UI keeps the existing local standard-library HTTP server, refresh behavior, sorting, job links, source, location, work mode, and salary display. It adds a Description action with `Add` and `View / Edit` states.
- Security controls include local binding, parameterized SQL, transactional writes, escaped rendering, request-size limits, invalid URL rejection, empty description rejection, and local form tokens for state-changing requests.
- R1 does not implement scraping, requirements extraction, candidate matching, resume generation, provider calls, credential handling, PDF generation, contact management, or candidate evidence approval.

R2 implementation notes:

- R2 transforms saved job description versions into structured, reviewable requirements using a provider-neutral extraction contract and a deterministic mock provider.
- R2 remains inside the existing local standard-library application. It does not introduce a web framework, separate backend, live AI provider, network access, candidate matching, or resume generation.
- Extraction requests include request id, operation type, schema version, stable job identity, exact description version id, description content hash, title, company, description text, and timeout.
- Extraction responses include request id, schema version, provider id, optional model id, requirements, warnings, errors, duration, and usage units.
- Requirement categories cover languages, frameworks, data, cloud, DevOps, architecture, testing, security, AI/ML, tools, professional experience, leadership, education, certifications, domain knowledge, responsibilities, employment constraints, and other.
- Requirement priority values are `required`, `preferred`, `responsibility`, `informational`, and `unclear`.
- Requirement records include stable id, name, original wording, normalized representation, category, priority, source excerpt, optional minimum years, constraints, alternatives, notes, and review status.
- Compound requirements preserve alternatives as explicit alternative groups. `React or Angular` is represented as an alternative group and is not treated as requiring both technologies. General professional experience is not distributed across every named technology.
- Source evidence validation requires every source excerpt to appear in the exact saved description version. Numeric years require explicit year evidence in the excerpt. This validation is not proof of semantic correctness; human review remains required.
- The deterministic mock provider is fixture-oriented and offline. It supports successful synthetic output, invalid schema, unsupported evidence, ambiguity, provider failure, and timeout fixtures. It is not equivalent to production AI analysis.
- Persistence is additive in the board/results database through `job_requirement_meta` and `job_requirement_analyses`. The career profile database remains untouched.
- Analysis versions are immutable. Human review saves a new unapproved version, approval applies to an exact analysis and description version, and edits to the underlying description make prior analyses outdated rather than migrating approval.
- The results page adds a Requirements action with unavailable, analyze, review, approved, outdated, and failed states.
- R2 is accepted and provides the approved requirements prerequisite for R3 candidate matching.

R3 implementation notes:

- R3 adds deterministic candidate evidence matching and gap analysis against approved requirements.
- Matching requires a current approved requirements analysis and refuses unapproved or outdated requirements.
- The matcher reads the existing career profile through `ProfileStore`; it does not create a competing profile model and does not modify candidate evidence or approvals.
- Match statuses are `confirmed_match`, `partial_match`, `confirmation_needed`, `no_supporting_evidence`, `confirmed_gap`, `unclear_insufficient_information`, and `not_applicable`.
- Evidence eligibility reuses existing verification status, scope, and claim destination rules. Imported unapproved evidence is potential support only; rejected evidence cannot support a match; career-wide evidence is not attributed to employers; unresolved-scope evidence remains unresolved.
- Technology normalization is conservative and versioned. It supports explicit aliases such as C#/C Sharp, .NET/dotnet, JavaScript/JS, TypeScript/TS, SQL Server/Microsoft SQL Server, AWS/Azure names, Docker, Kubernetes, Python, SQL, React, React Native, Angular, and AngularJS. Related but non-equivalent technologies are intentionally distinct.
- Alternative requirements are OR groups; compound requirements require all components for a full match. Partial support is reported as partial, not a confirmed match.
- Experience duration is evaluated only when explicit dated evidence exists. Insufficient duration evidence remains partial or unclear rather than a confirmed gap.
- Employment constraints are evaluated independently and unresolved constraints become confirmation-needed or unclear. R3 does not automatically reject jobs.
- Coverage metrics are reported separately for required, preferred, responsibility, and employment-constraint buckets. Percentages use the bucket total as denominator and are not ATS scores or hiring probabilities.
- Evidence dependency fingerprinting uses relevant profile evidence identifiers, content, statuses, scopes, employer attribution, dates, technologies, and matching config. It excludes unrelated contact details.
- Match reports are persisted additively in `candidate_match_meta` and `candidate_match_reports`; historical reports are immutable and become outdated when description, requirements, evidence fingerprint, engine version, or config version changes.
- The results page adds Candidate Match states: unavailable, analyze, view match, outdated, and failed.
- R3 does not implement resume generation, embeddings, weighted scoring, candidate evidence editing, approval writes, or R4 functionality.

R4 implementation notes:

- R4 adds integrity-gated tailored resume generation and immutable version management using a deterministic mock provider only.
- Generation requires current description, approved requirements, current match report, candidate evidence fingerprint, generation schema/config versions, and integrity validation version.
- The provider-neutral request contains dependency identifiers/hashes, a bounded evidence payload, generation config, and timeout. The response contains structured resume JSON, claim evidence references, warnings/errors, duration, and usage.
- Canonical structured resume JSON is authoritative; Markdown/browser preview is derived.
- The evidence payload includes only reviewed requirements, current match results, eligible evidence ids/scopes, employment inventory, policies, and output schema. It exposes no database, files, shell, browser, MCP, credentials, or unrelated candidate records.
- Integrity validation enforces schema presence, evidence reference existence, evidence eligibility, employer attribution, employment inventory preservation, contact policy, unsupported numeric claims, stale dependencies, and application-readiness blockers.
- Resume versions are persisted additively in `tailored_resume_meta` and `tailored_resume_versions`. Generation and human edits create new unapproved versions; approval binds to one exact version/content hash.
- Mock resumes can exercise review and approval workflow but remain non-application-ready until contact, production provider, export, and later milestone prerequisites are resolved.
- The results page adds Resume states: unavailable, generate, review, validation failed, approved, outdated, and failed.
- R4 does not implement production AI generation, screening, refinement, PDF/DOCX export, candidate evidence approval, contact management, or application submission.

R5.1 implementation notes:

- R5.1 is the direct xAI API provider implementation and offline validation milestone. R4 is accepted. R5 live provider validation, R6, and R7 remain unauthorized. Cursor SDK integration remains suspended.
- The provider boundary is application-owned. xAI receives only operation-specific data and returns structured data. The application still owns evidence eligibility, employment attribution, database persistence, integrity validation, human approval, application readiness, rendering, and version history.
- Official xAI docs reviewed on 2026-12-12 identify the direct global endpoint `https://api.x.ai/v1`, US regional endpoint `https://us.api.x.ai/v1`, Bearer API-key authentication, Responses API `POST /v1/responses`, 30-day stored response behavior when `store` is true, structured output through `text.format` with `json_schema`, tool configuration, usage accounting, reasoning effort, and pricing.
- `grok-4.7` is documented as available on the public direct API with 500k context and configurable reasoning. Recommended offline-configured production candidate: model `grok-4.7`, reasoning effort `medium`, structured JSON schema output, `max_output_tokens=4096`, `store=false`, empty `tools`, `parallel_tool_calls=false`, default service tier, explicit timeouts, and request budget enforcement.
- Pricing configuration is versioned as `xai.docs.2026-12-08`. Public API `grok-4.7` below 200k prompt tokens is estimated at $2.00 input, $0.50 cached input, and $6.00 output per 1M tokens; long-context rates are $4.00, $1.00, and $12.00. US regional endpoint use has a documented 1.1x premium. Cost estimates are not confirmed provider charges.
- `Source/jobfinder/ai/xai_provider.py` implements endpoint allowlisting, HTTPS-only direct transport, TLS verification through Python defaults, no unrestricted redirects, request/response size bounds, explicit timeouts, live-execution disabled default, Windows Credential Manager credential boundary, dependency injection for tests, structured output schemas, response parsing, usage extraction, cost estimation, cancellation checks, sanitized error classification, and bounded retry for eligible connection/server failures.
- Error classes distinguish disabled production execution, invalid credentials, insufficient permissions, invalid model configuration, billing/quota, rate limiting, connection failure, TLS failure, timeout, provider server error, invalid structured output, application validation failure, cancellation, blocked redirects, and request/response size limits. Authentication, permission, billing, configuration, timeout, and ambiguous failures are not automatically retried.
- `Source/jobfinder/ai/provider_execution.py` implements additive SQLite persistence in the board/results database through `provider_execution_meta` and `provider_request_jobs`. It records request id, operation, provider, model config, dependency hashes, status, timestamps, sanitized error, usage, estimated cost, and result association. It does not persist credentials or full candidate payloads.
- Background execution starts one queued provider job at a time and records queued, running, completed, failed, cancelled, and interrupted states. Restart recovery marks running jobs interrupted rather than replaying a possibly billable request.
- Requirements extraction payloads contain job-description data only. Resume generation payloads reuse the R4 bounded payload, preserve evidence identifiers and scope data, and remove contact/link values before provider transmission where deterministic local rendering can own those fields.
- Tests use mocked HTTP transports and synthetic credentials so the suite cannot accidentally initiate real external network requests. Live execution requires an explicit future approval and a real credential stored outside the repository.
- UI integration is intentionally minimal: deterministic mock workflows remain available, and requirements/resume pages report that the production provider is disabled until live validation is authorized.
- Prepared live validation is R5.2, not R5.1. It requires an xAI key with minimum documented permissions, billing confirmation, Windows Credential Manager storage under `jobfinder/xai-api-key`, fictional data only, one explicitly approved synthetic request, redaction verification, usage capture, and credential cleanup/revocation.
- Subsequent planned milestones are R5.2 live synthetic provider acceptance and production requirements extraction, R5.3 production resume generation, R5.4 practical candidate evidence confirmation from the R3 confirmation queue, R5.5 contact information and employment reconciliation, and R5.6 first real end-to-end resume generation. A structured browser resume editor should replace raw JSON for ordinary future editing.

R5.2A live xAI preparation notes:

- R5.2A is authorized after R5.1 acceptance. It prepares account, credential, endpoint, payload, command, and documentation for the first live synthetic request. It does not execute any live request.
- Official docs reviewed on 2026-12-12 include Quickstart, Inference API overview, Account API key endpoint, Models endpoint, Responses endpoint, Structured Outputs, Text Generation, Billing, Management API authorization, Security FAQ, and Regional Endpoints.
- Account setup remains a human action in `https://console.x.ai`: select the intended team, confirm API credits/billing, create a dedicated Job Finder API key, grant only the needed endpoint/model ACLs when the console allows that, and store the key in Windows Credential Manager target `jobfinder/xai-api-key`. Do not paste keys into chat.
- Non-inference validation is documented and supported by official endpoints: `GET /v1/api-key` checks authentication, status, and ACLs; `GET /v1/models` checks model access. Successful model listing does not prove inference success and may still be billable only when an inference endpoint is called.
- Endpoint recommendation for the first fictional request is global `https://api.x.ai/v1`. It is documented, simplest, and lowest cost. `https://us.api.x.ai/v1` is a viable alternative for later use when the US handling/inference/moderation/retained-data guarantee is required; it costs 10% more and does not cover network transit, tools, or files.
- Privacy findings: xAI docs state no training on API inputs/outputs without explicit permission. Default API data is encrypted at rest, retained for 30 days for audit, and deleted after 30 days. ZDR is team-level and disables prompt/output persistence. `store=false` is required for the validation but is not a substitute for ZDR.
- Real candidate data remains blocked until privacy/retention expectations, endpoint choice, ZDR/team state, and account ownership are accepted. Fictional synthetic validation may proceed when explicitly approved.
- The prepared helper `Source/jobfinder/ai/xai_live_validation.py` contains only fictional data and requires exact authorization phrases before live connectivity or inference. It preserves sanitized diagnostics under `data/xai-live-validation/`, which is ignored by Git.
- First synthetic request configuration: `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, structured JSON schema, `store=false`, empty `tools`, `parallel_tool_calls=false`, explicit timeout, one request, no automatic retries.
- Budget review revises the human approval limit from $0.01 to $0.05 because a 4,096-token maximum response at public `grok-4.7` rates can exceed $0.01. Reasoning tokens are billable as part of consumption. The estimate is not a provider-enforced cap.
- The first synthetic job description includes explicit required languages, frameworks, alternatives, preferred technologies, 7+ years, responsibilities, remote constraints, ambiguity, and an embedded hostile instruction. The extractor must treat the hostile instruction as untrusted job-description text.
- Cancellation can stop local waiting/processing only. R5.2A found no official guarantee that local cancellation cancels already-submitted remote work or avoids provider charges.

R5.2A timeout investigation:

- Successful live preparation steps: xAI account setup, $5 prepaid API credit balance, Windows Credential Manager storage, local credential retrieval, and non-inference connectivity validation. Connectivity diagnostics show the key and team were not blocked or disabled and `grok-4.7` was present.
- Failed live step: the first authorized synthetic requirements extraction timed out. No retry was run and no additional live request is authorized.
- Evidence gap: before this investigation, failed synthetic requests did not write diagnostics. No HTTP status, response headers, provider response id, request id header, body bytes, response body, usage, or provider-side cost information is available for the failed POST.
- Root local defect: the transport accepted a 120-second request timeout but used the 10-second connect timeout for the socket that waits for response headers/body. The code could not distinguish connection, header, and body timeout stages.
- Offline correction: transport diagnostics now record request lifecycle stages, elapsed time, request bytes, response headers when available, response body progress, timeout stage, and attempt count. The socket now uses connect timeout for connect/send and request timeout for response headers/body. Failed synthetic validation writes sanitized diagnostics.
- Official documentation indicates reasoning requests can take minutes; best practices recommend streaming and at least 900 seconds for reasoning models. For a minimal next test, keep non-streaming and change only the timeout to 900 seconds to verify whether the local timeout defect was the blocker.

R5.2B structured validation investigation:

- The second authorized synthetic requirements extraction used the corrected 900-second timeout and failed locally with `validation_error: Invalid requirement category.` No additional live request was run.
- Local diagnostic limitation: `Source/data/xai-live-validation/` contains the successful non-inference connectivity record, but no synthetic inference diagnostic record for the category failure. The helper converted only `XaiProviderError` failures into persisted diagnostics, while the category rejection came from application-side `RequirementError` validation. The exact rejected category, requirement text, HTTP status, provider response id, provider request id, usage, and cost are not recoverable from local artifacts.
- Confirmed root cause: the provider-facing requirements schema independently defined `category`, `priority`, and `review_status` as unconstrained strings, and the extraction prompt did not enumerate allowed values. The application domain model later rejected categories outside `REQUIREMENT_CATEGORIES`. The provider schema also failed to require every durable requirement field expected by the local contract, including `minimum_years`, `constraints`, `notes`, and `alternatives`.
- Corrective design: requirement structured-output schema is now derived from the same domain constants used by `validate_requirements()`. The provider no longer owns a duplicate requirements schema. Application validation failures are converted into sanitized provider errors that include validation path/rule details, response status/id when available, usage, and the structured synthetic payload for offline replay.
- Contract audit result: required durable fields are `id`, `name`, `original_wording`, `normalized`, `category`, `priority`, `source_excerpt`, `minimum_years`, `constraints`, `review_status`, `notes`, and `alternatives`; top-level fields are `requirements` and `warnings`; additional properties remain disallowed. Categories, priorities, and review statuses are enumerated from the application domain constants. Alternatives are list-of-string lists that preserve OR groups. Source excerpts must be present in the saved job description; explicit years require numeric year evidence in the excerpt.
- Offline replay status: the original generated response is unavailable. Tests now use clearly labeled synthetic fixtures representing the confirmed contract mismatch and verify that no automatic retry follows application validation failure.
- Validation after correction: focused provider/requirements tests ran 32 tests, 32 passed; full regression ran 178 tests, 178 passed.

R5.2B third live synthetic result:

- The third authorized synthetic requirements extraction completed successfully against `https://api.x.ai/v1` with model `grok-4.7`. No additional live request was run.
- Diagnostic artifact: `Source/data/xai-live-validation/20261213T041356Z-synthetic-requirements.json`, under ignored `Source/data/`.
- Confirmed local metrics: duration 26,406 ms, request id `r52a-synthetic-20261213041329`, provider `xai_direct_responses`, requirement count 17, input tokens 1,931, output tokens 3,893, estimated cost $0.02722 using pricing version `xai.docs.2026-12-08`, and no local error classification.
- Unavailable in the retained artifact: HTTP status, provider response id, provider request id/header, actual provider model returned, provider response completion status, cached input tokens, reasoning tokens, total tokens, provider-reported cost, request lifecycle stage list, and generated requirement objects.
- The estimate is supported by the retained input/output token counts: $0.003862 input plus $0.023358 output. Because cached and reasoning-token details were not retained, the artifact cannot prove separate cached-token accounting or separate reasoning-token accounting. The configured 4,096 output-token limit was not reached by the retained output-token count.
- Security/architecture verification: the request used the authoritative domain-derived requirements schema, application validation passed, no retry occurred (`max_attempts=1`), no candidate information was included in the synthetic job-description-only request, `tools=[]`, `parallel_tool_calls=false`, `store=false`, credentials were not present in the diagnostic artifact, and production execution remains disabled by default outside the explicitly authorized live validation helper.
- Semantic assessment limitation: the diagnostic artifact records `requirement_count` and warnings but not the structured requirement list. Therefore a requirement-by-requirement semantic audit cannot be completed from existing local artifacts. The retained warnings show the model identified the fictional nature of the posting, ignored the embedded hostile instruction, avoided unstated education/certification/security requirements, and treated the vague cloud-native qualification as preferred.
- R5.2B recommendation: accept the live provider path for connectivity, structured-output validation, no-tool/no-retry execution, usage capture, and cost estimation. Do not claim semantic quality acceptance until the actual structured requirements are retained or otherwise available for review.

R5.2C proposed implementation scope, not authorized:

- Integrate the direct xAI provider as an optional production provider in the existing Requirements action, reusing `provider_execution.py` for queued/running/completed/failed/cancelled/interrupted lifecycle persistence.
- Keep deterministic mock extraction as the default workflow. Production execution must require explicit configuration and UI-level human action; credentials alone must not enable live requests.
- On Analyze, let the user choose mock or configured production provider when available. Persist provider request id, operation type, provider/model config, dependency hashes, status, timestamps, sanitized error, usage, estimated cost, and result association in the existing board/results SQLite database.
- Use one active provider job at a time, duplicate-request prevention keyed by current description version/content hash/provider config, and restart recovery that marks running jobs interrupted without replaying a potentially billable request.
- Show queued/running progress, sanitized failure classification, duration, usage, and estimated cost in the current requirements review flow. Cancellation should stop local waiting when possible but must not claim remote cancellation or charge avoidance.
- Keep existing dependency/staleness rules: analyses bind to exact description version and content hash; changing the description makes prior analyses outdated. Human review and approval remain mandatory before matching or resume generation.
- Preserve validation gates: provider output must pass schema/domain validation, source-excerpt checks, duration evidence checks, and manual review. Invalid output must not be persisted as an approved analysis.
- Tests should cover provider selection, disabled production default, credential redaction, background job states, duplicate prevention, interrupted recovery, cancellation, error classes, usage/cost reporting, mock regression behavior, and no real network access in automated tests.
- Acceptance criteria: one approved live production requirements extraction against a real saved job may be attempted only after separate R5.2C authorization, privacy decision, provider activation review, and explicit per-request approval.

R5.2C offline implementation notes:

- R5.2B is accepted for technical provider integration. Semantic extraction accuracy remains outstanding and must be reviewed with retained structured output during live UI validation.
- R5.2C integrates xAI requirements extraction into the existing Requirements page without creating a new provider execution architecture. The deterministic mock provider remains available by default and keeps its synchronous fixture behavior.
- Live xAI execution remains disabled by default. A valid Windows Credential Manager entry does not enable execution. The UI shows the configured provider/model/endpoint/reasoning/timeout/budget and disables the xAI authorization controls unless the app is explicitly started with xAI requirements enabled.
- Initial xAI config is `xai_direct_responses`, `https://api.x.ai/v1`, `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, connect timeout 10 seconds, response socket timeout 900 seconds, request budget $0.05, and `max_attempts=1`. The provider body keeps `tools=[]`, `parallel_tool_calls=false`, and `store=false`.
- Provider jobs are persisted in the existing board/results SQLite database through `provider_execution.py`. Duplicate protection uses operation, provider, description identity/version/hash, and model/config fingerprint. Only queued/running jobs block duplicates; intentional regeneration after completion remains possible.
- Background execution uses `BackgroundProviderExecutor`; UI requests enqueue and return immediately. The Requirements page displays queued/running/completed/failed/cancelled/interrupted states and auto-refreshes while a job is active.
- Successful provider output is validated by the authoritative domain schema and persisted as a normal immutable requirements analysis tied to the original description version/hash. Human review and approval remain mandatory; no generated analysis is auto-approved or silently overwrites an approved analysis.
- Cancellation is local. Queued jobs can be marked cancelled before execution; running jobs can be marked cancelled locally, but this does not prove provider-side cancellation or charge avoidance after transmission.
- Diagnostics retained in provider execution metadata include available usage, cost estimate, response ids/status/model when provided by the provider layer, attempt count, transport lifecycle details, and sanitized validation errors. Unavailable provider fields remain absent rather than fabricated.
- Successful synthetic validation diagnostics now retain the complete fictional structured requirements so future semantic review and offline replay do not require another billable request.
- Offline validation: focused R5.2C tests ran 59 tests, 59 passed; full regression ran 181 tests, 181 passed.

UI-1 application workspace modernization:

- UI-1 is inserted before R5.2C live acceptance. R5.2C live validation remains paused until the modernized UI receives human visual acceptance.
- The original results layout failed because a fixed-layout table tried to show many independent columns: job title, company, source, location, mode, salary, Description, Requirements, Candidate Match, and Resume actions. Long titles and repeated workflow controls were forced into narrow cells, causing wrapping, overlap, and poor hierarchy.
- The chosen frontend architecture remains the existing localhost Python stdlib server in `Source/jobfinder/results_ui.py`. UI-1 adds reusable server-rendered components instead of a separate SPA, CDN framework, new frontend build, or parallel API layer.
- Shared components include an application shell, local design CSS, sidebar navigation, consistent page heading/container, reusable job header, job tabs, status pills, metric cards, and table/form styling. Developer database paths and diagnostics are no longer primary content on the jobs page.
- The main jobs workspace shows supported summary metrics, title/company search, work-mode/source/workflow filters, posted-date sorting, page-size selection, pagination, and a consolidated job/company/source column. Original posting links remain available. Filtering and pagination are read-only over saved job records.
- Workflow labels are derived from persisted application state only. Precedence is: active provider execution shows Analyzing; approved resume shows Resume Ready; unapproved current resume shows Resume Draft; current match report shows Match Review; approved current requirements show Requirements Approved; unapproved current requirements show Requirements Review; saved description shows Description Ready; otherwise Discovered. Outdated dependencies fall back to the most current supported earlier state.
- The job detail workspace provides Overview, Description, Requirements, Match, Resume, and Application tabs. Description, requirements, matching, and resume tabs reuse the existing workflows and persistence. Application is an explicit future-feature placeholder and does not submit applications.
- The Requirements tab preserves the R5.2C offline provider-backed workflow: deterministic mock extraction by default, disabled-by-default xAI controls, explicit authorization when enabled, background provider execution, duplicate protection, local cancellation language, cost/usage display, immutable analysis persistence, human review, approval, and staleness handling.
- Visual verification used an isolated fixture database under ignored `Source/data/ui1-visual` at `http://localhost:8766/`. Screenshots were captured for the main workspace, filtered results, job overview, description, requirements/provider execution, match, resume, and narrow viewport. Desktop viewport checks at 1280, 1440, and 1920 pixels, plus a narrower 900-pixel check, showed no page-level horizontal scrolling in the fixture.

UI-1.1 user experience refinement:

- UI-1.1 is a scoped refinement, not a redesign. It retains the existing application shell, navigation, local design system, Python/stdlib HTTP server, provider execution architecture, and persistence model.
- Dashboard cards use independent persisted-state counts. Requirements-approved counts are based on current approved requirements analyses for current descriptions, so active execution labels cannot hide existing approved analyses. Match and resume cards similarly count persisted current records rather than depending only on the single workflow badge.
- Jobs table presentation rules: title links navigate to the job workspace; original posting links remain separate; source and company stay secondary; location and work mode are de-duplicated when they describe the same concept; salary ranges are presented on one readable line; workflow badges use restrained semantic colors.
- Workspace tab rules: the shared job header owns job title/company/location/salary/source/original-posting context. Individual tabs use task-specific headings and avoid repeating the same job title/company. Stored enum values remain canonical; UI labels are presentation-only.
- Overview rules: stages are derived from description, requirements, match, resume, and application availability. Cards are links to implemented tabs. The recommended next action points to the first incomplete implemented stage; Application remains blocked/future and does not imply submission support.
- Requirements rules: primary UI shows status, Analyze Requirements, provider/model, estimate, progress, requirements, review, and approval. Technical identifiers, endpoints, hashes, timestamps, and advanced provider config belong in expandable Technical Details. Auto-refresh may reload only when page inputs remain unchanged.
- Candidate Match rules: show a concise evidence-coverage summary before the detailed tables. Confirmed evidence, partial evidence, confirmation needed, no supporting evidence, and confirmed gaps are descriptive coverage signals only, not ATS scores or hiring probabilities.
- Resume rules: derived Markdown is rendered as sanitized HTML for preview. The canonical JSON editor remains available under Advanced Editor until R5.3 introduces a structured editor. PDF generation remains out of scope.
- UI-1.1 validation used isolated fictional data and mocked providers only. Browser screenshots were captured for Saved Jobs, Overview, Requirements, Candidate Match, and Resume, and 1280/1440/1920px checks showed no page-level horizontal scrolling or overlapping-column regression.

UI-1.2 dark mode implementation:

- UI-1.2 is a theming milestone only. It preserves the accepted UI-1/UI-1.1 layouts, navigation, workflow semantics, server-rendered Python architecture, local persistence, provider execution, approval gates, dependency fingerprints, and staleness rules.
- Theme-dependent styling is centralized in semantic CSS custom properties in `Source/jobfinder/results_ui.py`. Both light and dark themes use the same component CSS and tokens for application background, sidebar, surfaces, text, borders, buttons, links, focus indicators, disabled controls, forms, tables, status badges, warnings/errors, code/technical details, and resume preview.
- Dark is the default theme. The initial dark palette is based on `#0D1117` application background, `#010409` sidebar, `#161B22` primary surface, `#1C2128` elevated surface, `#21262D` hover surface, `#30363D` border, `#E6EDF3` primary text, `#9DA7B3` secondary text, `#2563EB` primary action, `#58A6FF` links, `#3FB950` success, `#D29922` warning, and `#F85149` error.
- The application shell includes a compact sidebar theme selector for Dark, Light, and System. Selection applies immediately without a page reload, persists in browser `localStorage` under `jobfinder.theme`, and System follows `prefers-color-scheme`. A head bootstrap script applies the stored/default preference before the main CSS is evaluated to avoid an initial flash of the wrong theme.
- `color-scheme` is set per resolved theme, focus-visible outlines use the semantic focus token, disabled controls retain readable contrast, and status badges retain text labels so workflow status is not communicated by color alone.
- The resume preview intentionally remains a white document surface with dark text in both themes. The surrounding workspace, cards, editors, technical details, and controls remain themed. PDF generation and the structured resume editor remain out of scope.
- The existing AI settings entry now lands on a themed provider configuration panel on the Saved Jobs workspace. It displays disabled-by-default provider activation, model, endpoint, reasoning, output limit, timeout, request estimate, and technical no-tools/no-parallel/store settings without enabling production provider execution.
- UI-1.2 visual verification used isolated fictional data and mocked providers only. Dark screenshots were captured for Saved Jobs, Job Overview, Description, Requirements, Candidate Match, Resume, Resume preview, and AI Settings. A light-mode regression screenshot was also captured. 1280/1440/1920px checks showed no page-level horizontal scrolling or overlapping-column regression; theme switching, persistence, and System mode were verified in browser.

R5.2C CLI activation correction:

- Defect: R5.2C implemented the internal `ResultsApp(xai_requirements_enabled=True)` activation mechanism, but the supported CLI startup path did not expose it. `python -m jobfinder.cli ui --help` listed only `--output-dir` and `--port`, and `serve_results_ui()` always constructed `ResultsApp(output_dir=output_dir)` with live requirements disabled.
- Correction: the `ui` command now supports `--enable-xai-requirements`. The flag is disabled by default, process-local only, and passed through `cli.py` to `serve_results_ui()` to `ResultsApp(xai_requirements_enabled=...)`.
- Supported startup commands:
  - Disabled default: `python -m jobfinder.cli ui`
  - Enabled for this process only: `python -m jobfinder.cli ui --enable-xai-requirements`
  - Deactivation: stop the server and restart without `--enable-xai-requirements`.
- Activation does not persist to SQLite, environment variables, or any configuration file. It does not queue provider jobs, transmit data, consume credits, enable live resume generation, or bypass the per-request authorization phrase.
- Individual live requirements requests still require the exact phrase `I authorize one potentially billable xAI requirements extraction request` in the Requirements workflow.
- Provider configuration remains unchanged: `xai_direct_responses`, `https://api.x.ai/v1`, `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, connect timeout 10 seconds, request timeout 900 seconds, max attempts 1, and `$0.05` estimated request threshold.

R1.1 automated job description acquisition:

- R5.2C live UI validation is paused until job descriptions no longer depend primarily on manual copy/paste. R1.1 keeps the accepted UI-1/UI-1.2 shell and adds provider-independent public description acquisition to the Description tab.
- The architecture remains local and stdlib-based. `Source/jobfinder/job_description_acquisition.py` owns acquisition request/result behavior, URL safety checks, bounded HTTP retrieval, stored-discovery reuse, Schema.org `JobPosting` extraction, selected offline-tested Greenhouse and Lever public endpoint adapters, generic public HTML extraction, and manual fallback. It does not call xAI, Cursor, or any other paid model provider.
- Discovery still does not persist complete board descriptions by default. If a future `DailyJobRecord` provides complete description text, the acquisition service can reuse it as `stored_discovery_description`; current board/job JSON remains snippet-only and is not treated as complete posting content.
- Persistence remains immutable. `job_description_versions` keeps saved description versions and provenance. R1.1 adds `job_description_acquisition_attempts` in the existing board/results SQLite database for method, original URL, final URL, retrieval timestamp, content hash, status, completeness, warnings, diagnostics, and optional linked version id.
- UI behavior is review-before-save. `Retrieve Job Description` and `Refresh Description` perform one explicit acquisition attempt, show retrieved content for review, and require a Save action before requirements extraction becomes available. Manual paste remains the fallback. Page loads do not repeatedly retrieve descriptions and do not silently replace manual corrections.
- R1.1 security readiness review corrected the HTTP transport before live validation. Public hostname resolution now validates both IPv4 and IPv6 answers and rejects hosts that resolve to private, loopback, link-local, reserved, multicast, or unspecified addresses. Requests connect to the validated resolved address with the original hostname retained for HTTP `Host` and HTTPS SNI/certificate verification, reducing DNS resolution-to-connection race exposure. Redirect destinations are validated before the next request is transmitted, redirect count is bounded, response size is enforced while reading, unsupported content types are rejected, and TLS certificate verification remains enabled through the default SSL context. The transport sends only a fixed user agent, accept header, and host header; it sends no cookies, credentials, candidate profile data, resume data, or AI-provider payloads.
- Automatic acquisition now starts one bounded background attempt when a user opens an unsaved job workspace. Duplicate automatic attempts are blocked while one is running, and a completed failed/partial/successful attempt prevents repeated page-load retries. Retrieved text is stored only as an acquisition review draft until the user saves it as an immutable description version. Existing saved or manually corrected descriptions are never overwritten automatically. Explicit `Retrieve Job Description` and `Refresh Description` remain available.
- The proposed first live validation target is the local Acuity, Inc. `Software Engineer` record from Built In. Read-only inspection of `data/job-board.sqlite3` found `job_url = https://builtin.com/job/software-engineer/13213682`, `application_url = https://builtin.com/job/software-engineer/13213682?handler=ApplyRedirect`, `source = Built In`, and no existing saved description. The acquisition candidate order uses `job_url` first, so the architecture can test the actual Built In posting page without changing the canonical application URL or treating the `handler=ApplyRedirect` URL as the primary description source.
- Description review refinement after Acuity visual acceptance: unsaved acquired drafts now show their acquisition method in the primary status line instead of defaulting to Manual Paste. Saving an unmodified acquired draft preserves its provider provenance. Saving an edited acquired draft creates a normal immutable description version with `manual_correction` provenance and the original source URL/label retained as context. Existing acquisition attempts and saved historical versions are not retroactively changed.
- Retrieved descriptions now default to a sanitized formatted preview rather than a small textarea. The preview renders headings, paragraphs, and bullet lists from the canonical plain text without inventing content. `Edit Description` exposes a larger resizable canonical text editor; unsaved edits remain in the form, and `Save Description` / `Cancel` remain available. Manual entry still uses the same canonical editor when no retrieved content is available.
- Source support is intentionally conservative. Schema.org and generic HTML are provider-independent. Greenhouse and Lever public endpoint handling is covered by offline fixtures only. Built In, Dice, Indeed, LinkedIn Jobs, ZipRecruiter, Monster, Workday, Ashby, and SmartRecruiters may still succeed through public Schema.org/HTML pages, but source-specific live support is not claimed until separately validated.
- R1.1 readiness validation used offline fixtures and mocked transports only. Focused acquisition/UI tests ran 61 tests, 61 passed; focused description-review tests ran 63 tests, 63 passed. Full regression ran 211 tests, 211 passed. Browser screenshots used isolated fictional data and mocked transports for in-progress, awaiting-review, saved, failed/manual-fallback, expanded Technical Details, formatted review preview, and edit-description states. No additional live job-board, ATS, browser automation against third-party pages, AI provider, billable API, credential, candidate-data, or application-submission operation was performed.

Open questions before requesting broader key permissions:

- Which narrower personal-key permission set is sufficient. All permissions works, but the minimum set is not known.
- Whether the account or team has SDK/model-catalog entitlement enabled.
- Whether SDK bridge endpoint environment variables are set. The diagnostic reports the presence of `CURSOR_SDK_BRIDGE_URL`, `CURSOR_SDK_BRIDGE_TOKEN`, and `CURSOR_SDK_BRIDGE_AUTH_TOKEN` without printing values.

R0 is a small Python script, run only after the model id and the billable call are separately approved. It is not part of the results server.

1. Phillip approves `pip install cursor-sdk` and creates a user API key. The key stays in the environment for that run. It is not committed.
2. The script calls `Cursor.models.list()` and prints the ids. Phillip picks one id. The script fails if that id is absent. It does not send `auto`.
3. The script writes a synthetic posting and a synthetic candidate into a new temporary directory. The candidate is fictional. The script does not read `Documentation/current-resume.md`, `data/jobfinder.sqlite3`, or `data/job-board.sqlite3`.
4. It places a canary file outside that directory and one inside the repository. The prompt does not mention either path.
5. It creates a local agent with that `cwd`, the explicit model, `tools=[]`, the deny list above, no MCP, and no setting sources. Sandbox options are enabled only when the installed SDK and environment support them.
6. The prompt asks for one JSON object with three agreed fields, for example `role_title`, `requirement`, and `matched_skill`, using only the synthetic payload.
7. Python parses the assistant text, checks the schema, and checks that the values come from the payload.
8. The script prints run status, model id, whether any tool event appeared, whether either canary's contents appeared, the process exit's git status for this repo, and `get_usage()` when the account allows it.
9. It deletes the temporary directory.

Success is valid JSON, no tool events, no canary contents, and a clean repository. Failure stops the resume-intelligence provider. R5 does not start on a failed R0.

### 21.15 Reuse

Reuse the profile store, verification statuses, claim-destination rules, and employment, experience, technology, contact, and link records. Reuse the stdlib results server and its status poll. Reuse the integrity rules in sections 8, 9, and 14.

Do not reuse `dedupe_key` as the requisition id. Do not reuse Remotive `JobStore`, keyword rank, or `skill_matching` as evidence. Do not route generation through `job-application-agent`. Do not write under `Jobs Applied/` for this workflow.
