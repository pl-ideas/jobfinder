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

1. Which production provider and model, if any, will be used. Not needed for Milestone 0 or for fake-client tests.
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
