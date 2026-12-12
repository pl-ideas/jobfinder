# Job Finder Project Context

Audit date: 2026-11-29. Milestone 0 and Milestone 1 notes were added the same day.  
Baseline commit: `93aa6056008bbef1382c6ee9ee196fad8ef71d5a` on `main`.  
Working tree at the original audit: clean. After the audit, the architecture proposal, this context file, Milestone 0 documentation, `.gitignore`, and the Milestone 1 career profile package are uncommitted. Discovery ranking source is unchanged.  
The approved plan is `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md`. Milestone status is `Documentation/Progress.md`.

Scope of verification: repository files, local JSON databases, and the local unit-test suite. No live job-board, company-site, Remotive, Bing, or model-provider requests were made for this audit.

## Executive summary

Job Finder is a local Python 3.11 command-line tool that discovers remote software-development jobs, normalizes them, filters them against a markdown skill and exclusion profile, ranks them by keyword overlap, and stores the results as JSON. A separate, older command fetches the public Remotive API into SQLite and applies CLI keyword filters.

A localhost results page lists stage-1 jobs and can rerun the no-auth board scan. There is no account system, no scheduler, and no LLM integration. The Milestone 7 review UI is not built. Discovery still reads the hand-written markdown as keyword lists. Milestone 1 also imports that same file into a private structured career profile. It does not generate resumes, track applications, or keep job-description text after a scan.

The active discovery workflow is a four-stage JSON pipeline. Stored data was last generated on 2026-08-19: 70 board jobs, 55 verified company homepages, 49 career pages, and 32 company-career jobs. Full descriptions are not in those files. Re-ranking or resume tailoring against the current database is not possible without fetching the source pages again.

`Documentation/Goal.md`, `Documentation/Architecture.md`, and `Documentation/Progress.md` describe an earlier MVP shape. The code and JSON pipeline are ahead of those three documents. Treat this file, the source, and `Documentation/run-commands.md` as the operational description.

## Repository structure

```text
jobfinder/
├── .gitignore              Milestone 0. Ignores future private data. Does not untrack existing files.
├── Documentation/          Authoritative project, profile, and source notes
│   ├── Sources/            Per-pipeline discovery notes
│   ├── Goal.md             Purpose, MVP scope, non-goals
│   ├── Architecture.md     Early architecture; partly superseded
│   ├── Challenges.md       Known crawling, matching, staleness, and privacy risks
│   ├── Progress.md         Approved milestone roadmap and Milestone 0 status
│   ├── run-commands.md     Operational CLI reference
│   ├── current-resume.md   Hand-written master resume (markdown)
│   ├── current-skills.md   Skill inventory and ranking priorities
│   ├── job-exclusions.md   Excluded stacks, employers, and intended classification rules
│   ├── job-board-sites-no-auth.md
│   └── job-board-sites-auth.md
├── Job Database/           Committed JSON outputs of the four discovery stages
│   ├── 01-job-board-results/jobs.json
│   ├── 02-verified-company-sites/company-sites.json
│   ├── 03-verified-career-pages/career-pages.json
│   └── 04-matched-company-jobs/verified-jobs.json
├── Source/                 Python package, tests, and package metadata
│   ├── jobfinder/          Application package
│   ├── tests/test_daily_discovery.py
│   ├── pyproject.toml
│   └── README.md
├── Jobs Applied/           Gitignored application folders created by the skill
├── Materials/              Empty directory on disk; not tracked by Git
└── .cursor/                Editor rules, the apply-for-job skill, and its agent
```

Significant directories:

| Path | Role |
| --- | --- |
| `Documentation/` | Human-authored project docs and the only candidate profile store. |
| `Documentation/Sources/` | Behavior notes for job-board discovery and company-career discovery. |
| `Job Database/` | Stage outputs. One stable JSON file per stage. Merged and deduplicated in place. |
| `Source/jobfinder/` | All application code. Standard-library only. |
| `Source/tests/` | One `unittest` module. |
| `Materials/` | Present and empty. No code or document references it. Purpose unverified. |
| `.cursor/` | Cursor rules and skills. The apply-for-job skill is not imported by the Python package. |

Entry points:

- `Source/jobfinder/cli.py` — `main()`, also runnable as `python -m jobfinder.cli` from `Source/`.
- Console script `jobfinder = jobfinder.cli:main` in `Source/pyproject.toml`, after an editable install. Whether that script is installed on this machine was not checked.
- There is no web server, `__main__.py` package module, scheduler, Docker file, or CI workflow.

Configuration and environment:

- Python `>=3.11` (`Source/pyproject.toml`). The audit machine has Python 3.11.0.
- Runtime dependencies: none. HTTP uses `urllib.request`. HTML parsing uses `html.parser`. Persistence uses `sqlite3` and JSON.
- No `.env`, settings file, API key, or environment-variable configuration.
- Paths are argparse flags or defaults derived from the source file location (`parents[2]` is the repository root).
- Root `.gitignore` added in Milestone 0. It ignores `data/`, `*.sqlite3` and related SQLite sidecars, `.env` files, virtual environments, and Python caches. `!.env.example` remains available for a future example file.
- Tracked `__pycache__` files under `Source/` are still in the Git index. New untracked bytecode matches the ignore rule. Milestone 0 did not remove the tracked bytecode.
- No virtual environment directory is present under `Source/`.
- `data/` is not created. No resume-intelligence database, generated resume, or credential file was added.
- Remote: `origin` `https://github.com/pl-ideas/jobfinder.git`. Push state was not checked.

Naming patterns:

- Python modules and the SQLite/`JobPosting` model use `snake_case`.
- JSON discovery records use `camelCase` (`companyName`, `jobTitle`, `matchedSkills`).
- CLI commands use kebab-case.
- Discovery stages use numbered folders `01` through `04`.
- Documentation headings are title case. Site lists are markdown bullets: `Site Name | URL | Notes`.

Legacy, experimental, or unused relative to the CLI:

- The Remotive plus SQLite `fetch` command is implemented and is the original MVP path. It is not part of the four-stage JSON pipeline and does not use skill matching or ranking.
- `discover-daily` is an alias of `discover-job-boards`.
- `run_company_careers_discovery()` chains stages 2–4 in process. Tests call it. The CLI exposes the three stages separately and does not register this function.
- `discover_career_urls_from_homepage()` and `company_homepage_candidates()` guess `https://{slug}.{tld}` homepages. The CLI stage path does not call them. Stage 2 uses Bing result pages. `career_entry_urls(..., allow_domain_guessing=...)` accepts the flag and does not use it.
- `Source/README.md` documents `--allow-domain-guessing`. That flag is not on the CLI parser.
- `dated_database_path()` can build `prefix-YYYY-MM-DD.json`. Current saves write stable names: `jobs.json`, `company-sites.json`, `career-pages.json`, `verified-jobs.json`.
- `.cursor/skills/` contains ticket-research and WindAPI playbooks. They are not Job Finder features.

## Application architecture

Job Finder is one local process. There is no frontend, backend service, or deployed environment.

| Area | What exists |
| --- | --- |
| Language | Python 3.11+. Package version 0.1.0. |
| UI | CLI, plus `python -m jobfinder.cli ui` at `http://127.0.0.1:8765/`. That page lists stage-1 JSON and refreshes it with the no-auth scan. The Milestone 7 review UI is not built. |
| HTTP | `urllib.request` GET of public pages and the Remotive JSON API. |
| Persistence | SQLite for `fetch`. JSON files for discovery stages. |
| API owned by this app | None. |
| AuthN / AuthZ | None. Login-gated boards stop with a printed checkpoint. The program does not log in, store cookies, or store tokens. |
| AI / LLM | None. |
| Scheduling | None. "Daily" is a command name. |
| Deployment | Run the CLI on the developer machine. |

### Two pipelines that do not share a store

```text
Remotive API
    -> RemotiveSource
    -> JobPosting
    -> SQLite jobs table (default ./jobfinder.sqlite3, relative to the working directory)
    -> JobFilter keyword rules
    -> printed list

No-auth site list
    -> matching PublicJobBoardSource classes
    -> HTML / JSON-LD extraction
    -> skill classification + keyword rank (description used in memory, then dropped)
    -> DailyJobRecord
    -> Job Database/01-job-board-results/jobs.json

01 jobs.json
    -> Bing homepage search
    -> 02 company-sites.json
    -> homepage career-link scan
    -> 03 career-pages.json
    -> bounded career-page crawl (JSON-LD JobPosting only)
    -> 04 verified-jobs.json
```

`fetch` reads every row already in SQLite and filters that full set. It does not filter only the jobs returned by the current request.

Discovery code computes the project root from the package location, so stage files land in the repository `Job Database/` even when the command is started from `Source/`. The SQLite default does not. A database created by `fetch` is not in the repository.

### External services, used only when a command is run

| Service | Used by | Auth |
| --- | --- | --- |
| `https://remotive.com/api/remote-jobs` | `fetch` | None in code |
| Built In, Dice, Indeed, LinkedIn Jobs, Wellfound public HTML | board adapters | Stops on auth/403/401 signals |
| `https://www.bing.com/search` | company homepage verification | None |
| Company homepages, career pages, and known ATS hosts linked from those pages | stages 3 and 4 | None; failures are recorded and the scan continues |

Known ATS host markers: Greenhouse, Lever, Workday, Ashby, SmartRecruiters, Jobvite, iCIMS. The crawler may read those public pages. It does not submit applications.

Project rules forbid applying, saving jobs in a remote account, logging in automatically, or storing session material. The auth command prints instructions for a human to log in and then ask a Cursor agent to read an already-open browser. That browser scan is not implemented in this repository.

### Major boundaries

- `sources/base.py` — `JobSource` protocol (`name`, `fetch`). Only Remotive implements it.
- `sources/web_boards.py` — a second adapter style, `PublicJobBoardSource.scan()`, used by daily discovery. It does not implement `JobSource`.
- `models.py` — `JobPosting` for the Remotive path.
- `daily_jobs.py` — `DailyJobRecord` for the JSON path.
- `filters.py` — CLI keyword filters for `JobPosting` only.
- `skill_matching.py`, `job_ranking.py`, `employer_exclusions.py` — document-driven classification for discovery records.
- `storage.py` — SQLite. `daily_storage.py` — JSON stage files.
- `company_careers.py` — stages 2–4.
- `job_board_site_lists.py` — reads and rewrites the two site-list markdown files when a no-auth scan hits an authentication wall.

## Current capabilities

Status labels: implemented (operational in code), partial (code exists but incomplete or disconnected), planned (docs only), not present.

### Remotive fetch — partial

Purpose: pull remote jobs from Remotive, upsert them, and print keyword matches.

Command: `fetch`. Optional flags: `--source remotive` (only choice), `--query`, `--db`, `--limit` (default 100), `--include-keyword`, `--exclude-keyword`, `--location`, `--remote-only`, `--min-salary`, `--allow-company`, `--block-company`.

Behavior: HTML in descriptions is stripped. Salary text is parsed into integer min/max. Every Remotive job is stored as remote. Include keywords are AND. Exclude, location, company allow, and company block are substring checks on normalized text.

Files: `Source/jobfinder/cli.py`, `sources/remotive.py`, `models.py`, `filters.py`, `storage.py`.

Limitations: no skill profile, ranking, employer-exclusion list, or JSON stage integration. No SQLite file is in the repository. Live Remotive success is not evidenced here. `Documentation/Progress.md` still lists live adapter validation as a next milestone. No unit tests cover this path.

### No-auth job-board discovery — implemented, narrow source coverage

Purpose: scan public board search pages for remote software roles and merge matches into stage 1 JSON.

Commands: `discover-job-boards` and alias `discover-daily`.

Implemented adapters, in `default_sources()` order: Built In, Dice, Indeed, LinkedIn Jobs, Wellfound. The CLI then keeps only names that appear in `Documentation/job-board-sites-no-auth.md`. With the current lists, that selection is Built In and Dice. Indeed, LinkedIn Jobs, and Wellfound have adapters and are on the auth list, so this command does not scan them.

Search terms are fixed: Software Engineer, Full Stack Developer, Full Stack Engineer, .NET Developer, .NET Software Engineer, C# Developer. Each term loads a search page, collects probable detail URLs, and fetches up to `--limit-per-query` detail pages (default 100).

Extraction prefers schema.org `JobPosting` JSON-LD. If that is missing, it falls back to Open Graph title plus an author meta tag and a text slice of the page. Skill classification and ranking run on title, company, location, and description while the page is in memory.

A job is kept only when `is_relevant_remote_development_job()` is true: remote work mode, not an excluded title, not an excluded employer, not classified EXCLUDE, and either a current-skill match or a relevant title term.

On HTTP 401/403 or an auth-wall phrase, the scan records the site, can move it from the no-auth markdown list to the auth list, saves jobs collected from earlier sites, and stops unless `--continue-after-auth-checkpoint` is set. It does not type credentials.

Files: `discovery.py`, `sources/web_boards.py`, `job_board_site_lists.py`, `daily_jobs.py`, `daily_storage.py`.

Limitations: many boards named in the no-auth list have no adapter (We Work Remotely, Remote OK, Welcome to the Jungle, Y Combinator Work at a Startup, Arc, Hacker News Who Is Hiring, Remote.co, FlexJobs, ZipRecruiter, Glassdoor, Himalayas, Working Nomads, TechFetch, Levels.fyi, Monster). Markup-dependent scraping. Descriptions are discarded after scoring. No scheduler.

### Auth-required board checkpoint — partial

Command: `discover-job-boards-auth`.

It prints the first auth-list URL, or every URL with `--continue-after-auth-checkpoint`. It does not fetch pages and does not write `jobs.json`. Current auth list: LinkedIn Jobs, Indeed, Wellfound.

### Company homepage verification — implemented

Command: `verify-company-sites`.

Reads stage 1, takes unique companies up to `--limit-companies` (default 100), skips excluded employers, flags acceptable recruiting agencies for manual verification, and searches Bing for an official homepage. A candidate is verified when its host looks like the company name and a follow-up GET succeeds.

Statuses written: `VERIFIED`, `NO_SEARCH_RESULTS`, `MANUAL_VERIFICATION`, `EXCLUDED_EMPLOYER`, `FAILED`.

Output: `Job Database/02-verified-company-sites/company-sites.json`, including a copy of the seed job.

### Career-page discovery — implemented

Command: `discover-career-pages`.

Reads verified homepages and collects links whose URL or text looks like careers or jobs.

Statuses: `CAREER_PAGE_FOUND`, `HOMEPAGE_FOUND_NO_CAREER_LINKS`, plus pass-through of non-verified company statuses, and `FAILED`.

Output: `Job Database/03-verified-career-pages/career-pages.json`.

### Verified company jobs — implemented, JSON-LD only

Command: `discover-verified-jobs`.

Walks career links, pagination, role-category links, and job-search form actions up to `--limit-pages-per-company` (default 100). Hosts stay on the career-page host unless the link is a known ATS host. JavaScript-only pagination is flagged, not executed.

Jobs come only from JSON-LD `JobPosting`. They must pass the same remote/skill relevance filter and must be similar to the stage 1 seed (overlapping matched skills, rank evidence, or title tokens).

Review statuses: `FULLY_REVIEWED`, `LIMIT_REACHED`, `POSSIBLE_JS_PAGINATION`, `FAILED`.

Output: `Job Database/04-matched-company-jobs/verified-jobs.json`.

### Skill classification — implemented as keyword presence

`evaluate_job_skills()` returns `INCLUDE`, `EXCLUDE`, or `REVIEW`.

- INCLUDE when any current-skill term matches, after removing terms that are also listed as neutral. Excluded-stack terms do not override this. A job can mention Java and still be INCLUDE if it also matches a current skill.
- EXCLUDE when no meaningful current skill matches and at least one excluded-stack term matches.
- REVIEW otherwise.

Current terms are bullets from `Documentation/current-skills.md` between `## Languages & Frameworks` and `# Job Matching Guidance`. A few role-only phrases are ignored. Excluded terms are bullets from `Documentation/job-exclusions.md` between `## Java / JVM` and `# Shared / Neutral Technologies`. Neutral terms are bullets under `# Shared / Neutral Technologies`.

Word boundaries avoid matching Java inside JavaScript. The code does not detect required versus preferred qualifications, and it does not infer a primary stack. `job-exclusions.md` asks for that richer decision and shows a future `primaryStack` field. That field is not stored. EXCLUDE jobs are dropped before JSON save, so the database has no negative examples.

### Keyword ranking — implemented

`rank_job_text()` scores overlap with Primary (weight 3), Secondary (weight 2), and Specialized (weight 2) sections of `current-skills.md`, plus bullet terms and a short hardcoded phrase list from `current-resume.md` (weight 1). Score is capped at 12 and mapped to an integer rank from 1 to 10. Up to 12 evidence strings are kept.

This rank is a local keyword-overlap score. It is not an employer ATS score, a model judgment, or a hiring probability.

### Employer filtering — implemented

`employer_exclusions.py` excludes company names or nearby text that look like staffing, recruiting, or consulting, plus the explicit name Synersys Technologies. Apex Systems, TEKsystems, and Kforce Technology Staffing are allow-listed and sent to manual homepage verification instead of exclusion.

### Duplicate handling — implemented, two different keys

JSON records dedupe on normalized company name plus normalized title. The survivor is the record with the higher "direct application URL" score, then higher rank. Company-career sources score as more direct than board hosts. SQLite dedupes on lowercased source URL and updates `last_seen` without changing `date_discovered`.

The same role on two boards can collapse in JSON and hide the second source. Different titles at the same company remain separate.

### What is not a user-facing feature

Saved jobs, application status, application history, notifications, accounts, cover letters, resume editing, and document export are not implemented. `applicationUrl` is a link captured from a page, not a submitted application.

## Job discovery and application workflow

End to end, as the program works today:

1. A person runs `discover-job-boards` from `Source/`.
2. Built In and Dice are searched for the fixed engineering terms. Detail pages are fetched with a browser-like User-Agent.
3. Each posting is classified and ranked in memory. Non-matching, non-remote, excluded-employer, and EXCLUDE-stack jobs are dropped.
4. Survivors merge into `Job Database/01-job-board-results/jobs.json`, deduped by company and title, sorted by rank descending and then salary text.
5. If a scanned site demands authentication, accessible results are saved, the site list files can be rewritten, and the command prints `BROWSER LOGIN REQUIRED`. Nothing is submitted.
6. `discover-job-boards-auth` only prints the next manual-login URL.
7. `verify-company-sites` turns unique employers into homepage records via Bing.
8. `discover-career-pages` looks for career links on verified homepages.
9. `discover-verified-jobs` walks those career pages and writes matching JSON-LD jobs to stage 4.
10. The person reads JSON or CLI summaries and opens `jobUrl` or `applicationUrl` outside the program.

There is no step that submits an application, records that one was submitted, or attaches a resume. `Documentation/Goal.md` lists automatic applying as a non-goal.

Stored snapshot (verified by reading the JSON, not by re-fetching pages):

| File | generatedDate | Records |
| --- | --- | --- |
| `01-job-board-results/jobs.json` | 2026-08-19 | 70 jobs: Built In 39, LinkedIn Jobs 18, Dice 13. INCLUDE 49, REVIEW 21. All `workMode` remote. No description field. |
| `02-verified-company-sites/company-sites.json` | 2026-08-19 | 55 companies, all `VERIFIED`. 14 reasons say they were verified by the user in the Cursor browser. |
| `03-verified-career-pages/career-pages.json` | 2026-08-19 | 49 pages, all `CAREER_PAGE_FOUND`. 13 carry the same manual-browser note. |
| `04-matched-company-jobs/verified-jobs.json` | 2026-08-19 | 32 jobs from Render, VetsEZ, Deepgram, Blenderbox, and RethinkFirst. INCLUDE 28, REVIEW 4. No description field. |

The LinkedIn rows show that LinkedIn was collected in an earlier run. The current no-auth command would not scan it, because it is on the auth list and the auth command does not fetch. Indeed and Wellfound adapters have no rows in this snapshot.

Stage 2 and 3 files contain manual verification notes mixed with scanner output. How those notes were written into the JSON was not re-derived beyond the stored `reason` strings.

Refresh is manual. JSON records have `dateDiscovered` and no `lastSeen`. SQLite has `last_seen`, and discovery does not write SQLite. Nothing in the repo hides stale postings.

## Resume management

The master resume remains `Documentation/current-resume.md`. It is hand-written markdown for Phillip Lundquist. Discovery still reads it as keyword text. Milestone 1 imports a copy into `data/jobfinder.sqlite3` and does not write the markdown file.

Observed section structure:

- Name and target line.
- `# Executive Summary`.
- `# Core Competencies` with bullet groups for platform, frontend, backend, cloud, and identity.
- `# Professional Experience`. Each employer is a `##` heading, followed by a title line, a date line, and achievement bullets.

Roles as written in that file, not as parsed objects:

| Employer heading | Title line | Dates as written |
| --- | --- | --- |
| ASEA | Senior Software Engineer | Dec 2025 – June 2026 |
| COLLETTE TRAVEL | Senior Full Stack Developer | Jun 2024 – Dec 2025 |
| DUKE ENERGY | Senior Full Stack Developer | Dec 2022 – Jun 2024 |
| WESTERN & SOUTHERN FINANCIAL GROUP | Senior Full Stack Developer | Jul 2022 – Dec 2022 |
| WAYPATH CONSULTING | Senior Full Stack Developer | Jul 2021 – Jul 2022 |
| EPISERVER | Senior Full Stack Developer | Mar 2018 – Mar 2021 |
| PHARMATECHLABS | Senior Full Stack Developer | Oct 2016 – Apr 2018 |
| IDENTIFIX | Senior Full Stack Developer | Sept 2015 – Oct 2016 |
| PROPAY | Senior Full Stack Developer | May 2014 – Sept 2015 |
| HAWAIIAN AIRLINES | Senior Full Stack Developer | May 2012 – Feb 2014 |

`job_ranking.py` does not read those headings, titles, or dates. It collects every markdown bullet in the file, plus a fixed list of summary phrases if those phrases appear in the executive summary. A long achievement sentence becomes one keyword term. It matches a job only when that whole sentence appears. Short competency bullets match more often. Nothing ties a technology to an employer or a date range.

`Documentation/current-skills.md` is a separate bullet inventory. Skill classification uses a large middle slice of it. Ranking uses the later Primary, Secondary, and Specialized sections. `current-skills.md` says future work may use the file for resume targeting and gap analysis. That future work is not built. The skill list is not an evidence ledger: a skill can be listed without a pointer to the role that used it.

| Resume capability | Status |
| --- | --- |
| Master resume document | Present as markdown. Import reads it and does not write it. |
| Employment history as data | Present in the private career profile after import. Ten employers from the master resume. |
| Technical skills inventory | Present as markdown for discovery. Career-wide skills are also stored in the profile and are not employer claims. |
| Resume parsing into structured records | Present for the master resume import. Job descriptions are not parsed. |
| PDF, DOCX, or generated Markdown | Not present. The master file is already Markdown. |
| Resume generation or templates | Not present. |
| Job-specific customization | Not present. |
| Versioning | Not present. Git history of the markdown file is the only history. |
| Storage and retrieval API | Direct file read during ranking. No resume repository. |
| Link a resume to an application | Not present. No application entity. |
| Cover letters | Not present. |

Authoritative sources today:

- Experience narrative: `Documentation/current-resume.md`.
- Skill vocabulary and match weights: `Documentation/current-skills.md`.
- Stacks and employer types to avoid during discovery: `Documentation/job-exclusions.md`.
- Hard-coded employer exceptions: `Source/jobfinder/employer_exclusions.py`.

`current-skills.md` and the resume can disagree, and nothing reconciles them. Ranking can credit a resume bullet and a skill bullet as separate evidence for the same word.

## AI capabilities

No LLM provider, model name, prompt template, structured-output schema, agent, tool-calling layer, embedding index, or cost tracker exists in the Python application. A separate Cursor skill, documented below, runs inside Cursor and does not add a provider SDK to this package.

Model Context Protocol appears only inside `.cursor` rules and skills as an instruction not to use MCP for third-party writes. The Job Finder package does not host or call an MCP server.

What can be reused later is conventional code, not an AI stack:

- `SkillProfile` / `JobSkillMatch` — a deterministic INCLUDE / EXCLUDE / REVIEW label and the term lists that produced it.
- `RankingProfile` / `JobRankResult` — a 1–10 keyword score and a short evidence list.
- `DailyJobRecord.matchedSkills`, `excludedSkillsFound`, `rank`, and `rankEvidence` — already persisted summaries. They are not sufficient to regenerate or audit a tailored resume, because the source description and the requirement/preferred split were not stored.
- The markdown profile files — human-authored source text a future generator could read, after a structured projection exists.
- Local `unittest` fixtures — the pattern for testing classification without network or model calls.

Do not treat `rank` as a screening simulation. Any future model score needs a separate field and an explicit "simulated, not an employer ATS score" label.

No API keys or other secrets were found in application source, `pyproject.toml`, or the documentation that was read. This audit did not scan the JSON job files for accidentally pasted credentials.

## Data architecture

There is no database diagram and no shared identity for a person, employer, posting, and application. Ownership is file-based.

### Candidate and resume data

| Entity | Store | Owner | Notes |
| --- | --- | --- | --- |
| Candidate identity and narrative resume | `Documentation/current-resume.md` | Human editor | Unstructured. |
| Skill inventory and priority bands | `Documentation/current-skills.md` | Human editor; read by `skill_matching.py` and `job_ranking.py` | Keyword lists, not role-scoped evidence. |
| Exclusion policy | `Documentation/job-exclusions.md` | Human editor; partially read by `skill_matching.py` | Required-versus-preferred rules are documentation only. |
| Employer block and allow names | `employer_exclusions.py` | Code | Duplicates part of the exclusion doc. |

The career profile is a separate SQLite database at `data/jobfinder.sqlite3`, schema version 1. It stores identity, employment, experience, technologies, verification status, evidence source, and import runs. Discovery JSON and the Remotive `jobs` table are unchanged. Resume versions, generated documents, and AI analysis results still do not exist.

### Job data

`JobPosting` (`Source/jobfinder/models.py`), stored in SQLite table `jobs`:

- Primary key `stable_key` (lowercased source URL).
- `title`, `company`, `location`, `source_name`, `source_url`, `description`, `remote_status`, `salary_min`, `salary_max`, `tags`, `date_discovered`, `last_seen`.
- This is the only store that keeps a description. It is unused by the JSON pipeline. No SQLite file is committed.

`DailyJobRecord` JSON object, used by stages 1 and 4:

- Identity and links: `companyName`, `jobTitle`, `jobUrl`, `applicationUrl`, `source`.
- Posting facts: `location`, `remote`, `salary` (string), `datePosted`, `dateDiscovered`, `workMode`, `workModeEvidence`.
- Match facts: `classification`, `matchedSkills`, `excludedSkillsFound`, `exclusionReason`, `rank`, `rankEvidence`.
- Not stored: description, requirements, preferred qualifications, primary stack, full page HTML, content hash.

Stage file envelopes:

- Jobs: `{ "generatedDate", "jobs": [ DailyJobRecord... ] }`.
- Companies: `{ "generatedDate", "companies": [ { companyName, sourceSeed, homepageUrl, status, reason, dateVerified } ] }`. `sourceSeed` embeds the stage 1 job.
- Career pages: `{ "generatedDate", "careerPages": [ { companyName, homepageUrl, careerPageUrl, status, pagesReviewed, reason, dateDiscovered } ] }`.

Employer identity is the display string `companyName`. There is no employer master record, domain key, or stable company id. Homepage and career URLs hang off that string. Deduping strips common suffixes such as Inc and LLC, so two different legal names can still collide or fail to collide depending on punctuation.

Applications, evaluations, and generated documents do not exist. A future application record would be a new entity. It should point at a job URL or a stored job key, a resume version id, and an evaluation history. None of those ids exist.

## Current development status

Verified:

- Branch `main`.
- HEAD `93aa6056008bbef1382c6ee9ee196fad8ef71d5a`, subject `updates`, dated 2026-08-20.
- Clean working tree before the original audit document was added. Later uncommitted work adds `.gitignore`, documentation, `Source/jobfinder/cli.py` profile commands, `Source/jobfinder/profile/`, and `Source/tests/test_career_profile.py`. `Documentation/current-resume.md` and `Job Database/` are not modified.
- History is five commits, all on 2026-08-19 or 2026-08-20: project startup, document-driven matching, company-career discovery with ranking and employer filtering, 100-item stage limits, then `updates`.
- `python -m unittest tests.test_daily_discovery` from `Source/`, rerun after Milestone 0: 58 tests ran, 58 passed, 0 failed, 0 skipped, about 0.38 seconds, on 2026-11-29. Same totals as the audit baseline. Tests use temp files and fake fetchers. They do not call live sites.
- No coverage configuration, pytest config, linter config, or CI workflow.
- Career profile tests import the profile package and the CLI. Discovery tests still do not import `filters.py`, `storage.py`, or `sources/remotive.py`.

Recent product behavior that is in the code, beyond the original scaffold note that used to live in `Progress.md`:

- Document-driven skill exclusion and keyword ranking.
- Four-stage JSON discovery with employer filtering.
- Auth-list checkpoint and site-list migration.
- Committed discovery output from 2026-08-19.

Documented technical debt and incomplete behavior, confirmed in code unless noted:

- `Architecture.md` and `Progress.md` were reconciled on 2026-11-29. They now separate the existing discovery pipelines from the approved resume-intelligence plan. Live Remotive validation is still not evidenced in the repo.
- `Documentation/Sources/job-board-discovery.md` sample JSON omits classification, skill, and rank fields that the writer and the stored file include.
- `job-exclusions.md` future `primaryStack` examples are not implemented. Its instruction to avoid simple keyword counting does not match `evaluate_job_skills()`.
- Board list is much larger than the adapter set.
- Auth boards are not scanned by code.
- Career crawl misses pages that do not emit JSON-LD.
- Domain-guess helpers and `allow_domain_guessing` are easy to misread and are off the CLI path. README mentions a flag the parser does not define.
- Descriptions are not retained. `workModeEvidence` is one truncated sentence (about 180 characters) or a metadata note, not the posting.
- JSON has no last-seen or closed state. Snapshot is about three months older than this audit.
- Bytecode already committed under `Source/**/__pycache__/` remains tracked. The new ignore rule covers only untracked cache files.
- Personal resume text and discovered jobs are committed and the Git remote is GitHub. Milestone 0 ignore rules do not remove that history. Future generated resumes and model transcripts are ignored only if they are created under ignored paths such as `data/`.
- Stage 2–3 JSON includes manual browser verification notes. Re-running those stages can merge with that data; merge rules were not re-tested against the committed files during this audit.

Not verified:

- Whether current board and career HTML still matches the parsers.
- Whether the Remotive API shape still matches `RemotiveSource`.
- Whether `jobfinder` is installed as a console script.
- Remote branch divergence.
- Why `Materials/` exists.

Blockers for future feature work, not for running the current CLI:

- No structured experience ledger, so a generator cannot prove a technology against a company, title, and dates.
- No stored job description, so imported jobs in the database cannot be tailored from disk.
- No application or document model to attach a version history to.
- No model integration, evaluation harness, or human-approval record.
- Profile policy (required versus preferred, primary stack, exclusions) is richer in prose than in code. Implementing tailoring on today's INCLUDE/rank fields would encode the weaker rules.

## Future resume tailoring capability assessment

Proposed workflow, compared with this repository only. No design is selected here.

The constraints that the current code does not enforce, and that a later design must: keep real company names, titles, and dates; do not invent unconfirmed technologies; flag unconfirmed experience for a person; label any model screening score as simulated; never overwrite the master resume with a job-specific resume.

| Step | What can be reused | What is missing |
| --- | --- | --- |
| 1. Authoritative master resume and verified experience inventory | `current-resume.md` as the human source text. `current-skills.md` as a vocabulary. | A structured, role-scoped inventory. Skills are not tied to employers or dates. No immutability boundary around the master file. |
| 2. Import a job description | Stage 1 and 4 records supply company, title, and URLs. Remotive's `JobPosting.description` shows one way to retain text. `html_to_text()` already strips tags. | Discovery JSON does not contain the description. Import would be a new persistence field or a new posting store. Re-fetch is fragile for login and client-rendered pages. |
| 3. Extract required and preferred qualifications | Exclusion doc states the intended distinction. | No extractor, no stored requirement list, no primary-stack field. Keyword hits do not know requirement weight. |
| 4. Evaluate candidate-to-job alignment | `evaluate_job_skills()` and `rank_job_text()` are a deterministic baseline and a regression fixture. | They score term overlap. They cannot separate evidence, transferable skill, and unsupported claim. Rank must not be reused as the evaluation result without renaming it. |
| 5. Relevant experience and gaps | Matched and excluded skill lists. | No mapping from a matched word back to a role. Missing-skill reporting is named as future usage in `current-skills.md` and is not built. |
| 6. Generate a job-specific resume | Master markdown could be read as source. | No templates, no generator, no model client, no rule that forbids new employers, titles, dates, or tools. |
| 7. Simulated screening | Nothing. | Needs a new labeled artifact. Today's rank is not that artifact. |
| 8. Weak evidence, missing keywords, repetition, unsupported claims | Term matcher and tests such as Java versus JavaScript. | No claim checker, no repetition check, no evidence quote tied to a role. |
| 9. Iterative improvement | None. | Needs versioned drafts and a stop condition. |
| 10. Human approval | Discovery already uses REVIEW and MANUAL_VERIFICATION as human-hold statuses for jobs and homepages. | No approval record for resume claims or a finished resume. |
| 11. Export PDF, DOCX, Markdown | Master file is Markdown. | No export pipeline and no rendered PDF or DOCX. |
| 12. Associate resume with the application | `jobUrl` is a stable-ish link. | No application entity and no resume id. |
| 13. Preserve versions and evaluation history | Git history of the master markdown only. | No draft store. Writing versions into `current-resume.md` would violate the master-resume rule. |

### Integration points

- Add description and extracted requirements beside `DailyJobRecord`, or introduce a posting store that both Remotive and discovery write. Do not bolt generation onto SQLite alone; the jobs a person would tailor are in the JSON stages.
- Read `current-resume.md` through a new structured projection. Keep the markdown as the authored master until a deliberate migration. Do not let a generator be the writer of that file.
- Keep `evaluate_job_skills()` as a pre-filter or a test oracle. Do not let it be the only alignment engine for tailoring.
- A new local artifact family (for example under a dedicated directory, not inside the master resume) can hold job-specific markdown, evaluation JSON, and approval state, keyed by job URL plus a version id.
- CLI subcommands match the current architecture. A basic localhost results page now lists stage-1 jobs. The Milestone 7 review UI in `Goal.md` is still not started.

### Architectural constraints

- Single-user local files. No accounts.
- Two job models and two dedupe keys. Tailoring should pick one posting identity or map them explicitly.
- Standard library only. Any model SDK, PDF library, or DOCX library is a new dependency and is not yet approved by the project setup.
- Third-party systems stay read-only. Tailoring can read a public description. It must not apply, create a candidate profile on an employer site, or submit the exported file.
- Personal career text is already in the Git repository. Generated resumes and model prompts would also be sensitive.
- Company-career extraction will miss postings that are not JSON-LD. A tailoring import should accept a pasted or saved description instead of depending on that crawl.
- Employer exclusion is about job lead quality. It must not be applied to the candidate's own employment history. Waypath Consulting is a real role in the resume and would look "excluded" if that filter were reused naively.

### Technical risks

- A generator that sees only the skill inventory can attach a tool to the wrong employer or invent a tool that never appears in a role. The current data model cannot stop that.
- Keyword INCLUDE treats any current-skill hit as enough even when excluded stacks are present. Using those stored jobs as the tailoring queue would over-trust the label.
- Long resume bullets almost never match, so rank underuses real experience and overuses short skill names.
- Evidence snippets can be the wrong sentence or a truncated fragment. They are not quotations suitable for a claim check.
- Re-fetching `jobUrl` may return a login wall, a closed posting, or different text than the text scored on 2026-08-19.
- Dedupe by company plus title can drop a second description that was the better tailoring source.
- Overwriting `Documentation/current-resume.md`, or writing a tailored resume to that path, destroys the master.
- Calling a 1–10 rank, or a future model score, an ATS score would mislead the user.
- Scraping and Bing homepage search are brittle and are terms-and-rate-limit sensitive. They are a poor dependency for an interactive tailoring loop.
- No evaluation set exists for "unsupported claim" or "preserved dates." The current 58 tests do not cover that behavior.

### Questions recorded at the audit

The 2026-11-29 architecture approval answers the product direction for these questions. Remaining open items are listed in `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md` section 19. The list below is the audit record, not a second decision log.

1. The approved plan keeps `Documentation/current-resume.md` as the read-only narrative and adds a separate verified profile. It does not make the markdown an export yet.
2. Employer-specific claims require human verification. Career-wide skills are not employer evidence.
3. The MVP starts with a pasted description. Discovery and Remotive import are Milestone 8.
4. EXCLUDE versus REVIEW handling for generation was not given a separate rule beyond the integrity gate and human approval.
5. Drafts belong under ignored `data/` paths. Milestone 0 ignore rules cover that directory. The directory was not created.
6. Markdown is in the MVP. DOCX and PDF are Milestone 6.
7. The approved interface path is shared services, CLI first, localhost web UI at Milestone 7.
8. Application management is a later local record. Automated submission is not approved.
9. The Remotive store stays separate. Resume intelligence uses a new SQLite file under `data/`.
10. No production provider is selected. A fake client, a manual exchange, and a future direct API are accommodated. No SDK was installed.
11. Simulated screening must be labeled as simulated and kept distinct from discovery `rank`.
12. Unconfirmed employer, title, date, or technology claims stay blocked until a person verifies the profile row or removes the claim.

## Known limitations and blockers

- No UI, accounts, scheduler, notifications, or deployment.
- Discovery and Remotive persistence are separate and do not share filters or ranking.
- Operational board coverage is Built In and Dice. Other listed boards are documentation or unimplemented auth checkpoints.
- Job descriptions are not stored in the JSON database that people actually use.
- Matching is keyword overlap. Required versus preferred and primary-stack judgment are written down and not executed. `rank` is not an ATS score.
- Resume content is not structured. Dates, titles, and employers are not queryable. Skills are not tied to roles.
- The Python application has no resume generator, version history, cover letters, or application workflow. The separate Cursor skill `apply-for-job` is documented at the end of this file and does not complete a resume-intelligence milestone.
- Stored jobs and company pages are from 2026-08-19, with no staleness field in JSON.
- Career discovery only harvests JSON-LD postings and only jobs similar to the original seed.
- Some homepage and career URLs were marked verified by a person in the browser; the scanner is not the only writer of those fields.
- `Source/README.md` still documents a `--allow-domain-guessing` flag the CLI does not define. `job-exclusions.md` still asks for judgment the keyword matcher does not perform. `Documentation/Sources/job-board-discovery.md` sample JSON still omits classification and rank fields.
- No tests for the CLI, SQLite, Remotive, or filters.
- A root `.gitignore` now exists. It does not untrack the master resume, `Job Database/`, or bytecode already in the index. Those tracked copies, and the Git history that contains them, are unchanged.
- Live source behavior was not rechecked for this audit.

## Open questions

The planning questions in the tailoring section are annotated with the 2026-11-29 approval. These audit questions are still unresolved facts:

- What `Materials/` is for.
- Whether the Remotive adapter has ever been run successfully against the live API from this repo.
- Whether manual browser notes in stage 2 and 3 should be preserved as source data or treated as overrides a re-scan must not clobber.
- Whether LinkedIn rows should remain in stage 1 given that the current command will not refresh them.
- Whether the already tracked `__pycache__` files should be removed from the index later. Milestone 0 left them tracked on purpose.

## Key source file references

| Topic | Path |
| --- | --- |
| CLI commands | `Source/jobfinder/cli.py` |
| Package metadata and Python requirement | `Source/pyproject.toml` |
| Setup and command examples | `Source/README.md`, `Documentation/run-commands.md` |
| Remotive adapter | `Source/jobfinder/sources/remotive.py` |
| Source protocol | `Source/jobfinder/sources/base.py` |
| Board adapters and HTML/JSON-LD extraction | `Source/jobfinder/sources/web_boards.py` |
| Board scan orchestration | `Source/jobfinder/discovery.py` |
| Site lists | `Documentation/job-board-sites-no-auth.md`, `Documentation/job-board-sites-auth.md`, `Source/jobfinder/job_board_site_lists.py` |
| Normalized board/company job record | `Source/jobfinder/daily_jobs.py` |
| JSON stage paths and merge | `Source/jobfinder/daily_storage.py` |
| Company, career, and verified-job stages | `Source/jobfinder/company_careers.py` |
| SQLite model and schema | `Source/jobfinder/models.py`, `Source/jobfinder/storage.py` |
| CLI keyword filters | `Source/jobfinder/filters.py` |
| Skill classification | `Source/jobfinder/skill_matching.py`, `Documentation/current-skills.md`, `Documentation/job-exclusions.md` |
| Keyword rank | `Source/jobfinder/job_ranking.py`, `Documentation/current-resume.md` |
| Employer exclusions | `Source/jobfinder/employer_exclusions.py` |
| Tests | `Source/tests/test_daily_discovery.py` |
| Purpose and known risks | `Documentation/Goal.md`, `Documentation/Challenges.md` |
| Current versus planned architecture | `Documentation/Architecture.md` |
| Career profile | `Source/jobfinder/profile/`, `Source/tests/test_career_profile.py` |
| Milestone roadmap | `Documentation/Progress.md` |
| Approved resume-intelligence plan | `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md` |
| Ignore rules | `.gitignore` |
| Pipeline notes | `Documentation/Sources/job-board-discovery.md`, `Documentation/Sources/company-careers-discovery.md` |
| Stored outputs | `Job Database/01-job-board-results/jobs.json`, `Job Database/02-verified-company-sites/company-sites.json`, `Job Database/03-verified-career-pages/career-pages.json`, `Job Database/04-matched-company-jobs/verified-jobs.json` |

## Milestone 0 repository state

Verified on 2026-11-29 after the ignore file was added. No private data files were created for the check.

| Check | Result |
| --- | --- |
| `data/jobfinder.sqlite3` | Ignored by `/data/` |
| `data/exports/tailored-resume.md` | Ignored by `/data/` |
| `data/ai-history/interaction.json` | Ignored by `/data/` |
| `.env` and `.env.local` | Ignored |
| `Source/jobfinder.sqlite3` | Ignored by `*.sqlite3` |
| `Documentation/current-resume.md` | Not ignored. Still listed by `git ls-files`. |
| `Job Database/01-job-board-results/jobs.json` and the other three stage files | Not ignored. Still tracked. |
| `Source/jobfinder/cli.py`, `Source/jobfinder/discovery.py`, `Source/tests/test_daily_discovery.py` | Not ignored. |
| `Source/jobfinder/__pycache__/cli.cpython-311.pyc` | Pattern `__pycache__/` matches it, and `git ls-files` still lists it. |

Ignore rules do not delete Git objects. The master resume and discovery snapshots already committed on `main` remain in history even if a future change stops tracking them.

No model client or discovery-code change was introduced in Milestone 0. Milestone 1 later added the career profile without changing those ignore results.

Validation: repository inspection, `git check-ignore`, `git ls-files`, and `python -m unittest tests.test_daily_discovery` (58 ran, 58 passed, 0 failed, 0 skipped). Live source fetch was not run.

## Milestone 1 career profile

Implemented in the working tree on 2026-11-29. Waiting for review. Milestone 2 has not started.

Source of truth:

- `Documentation/current-resume.md` remains the narrative source. Import copies text into the profile and does not rewrite bullets.
- A fact imported from that file is `supported_by_master_resume`. That status is not external verification and is not eligible for any generated claim until the candidate approves it.
- `candidate_confirmed` is recorded separately from the evidence source. Approval of one resume hash does not approve a later changed import.
- Career-wide skills do not become employer claims. `profile associate` is the only command that attaches an unresolved record to an employer.
- Unassigned confirmed experience stays `unresolved`. It can support professional-profile and technical-expertise claims when the wording does not assert an employer or an independent project. It is not labeled personal experience.

Schema version 1, database `data/jobfinder.sqlite3`: `schema_migrations`, `import_runs`, `identity`, `profile_links`, `contact_details`, `employment`, `experience`, `technologies`, `experience_technologies`.

Import of the current master resume created 10 employment records, 26 career-wide skills, and 71 experience rows. Supplemental confirmation then added 24 protected rows: Git and on-call on each employer, plus unresolved GitHub Actions, MCP, AI agents, and tool calling. Total experience records: 95. The imported rows have not been bulk-approved. Schema version is 2. Validation errors: 0. Seven month overlaps are reported and kept.

The repository contains one resume file, `Documentation/current-resume.md`, last written on 2026-08-19 and committed in `b56ee69afdb7d618965c5132510dce6ba52d5c68`. A reported ChatGPT resume with different ASEA dates, title punctuation, a LinkedIn URL, and an Optimizely employer name is not in the repository and was not reconstructed.

Known limits: employment bullets stay in the achievement category; technology links use an explicit phrase list; hyphenated mentions such as `Sitecore-based` can record the technology name; technology release dates are not checked. The reserved function is `jobfinder.profile.validate.technology_release_date_findings`.

Commands are documented in `Documentation/Architecture.md` and `Documentation/run-commands.md`. Private outputs are `data/career-profile-review.md` and `data/exports/career-profile.json`.

Validation: `python -m unittest tests.test_daily_discovery tests.test_career_profile` from `Source/` ran 75 tests, 75 passed, 0 failed, 0 skipped. The discovery module remains 58 tests. Live source fetch was not run.

## Standalone apply-for-job skill

Added as a Cursor workspace skill. It is not a Job Finder milestone. Milestones 2 through 5 are not started. The Python package still has no model client, and this skill does not import it.

| Item | Location |
| --- | --- |
| Invocation | `/apply-for-job <job-posting-url>` |
| Workflow | `.cursor/skills/apply-for-job/SKILL.md` |
| Schemas and gates | `.cursor/skills/apply-for-job/reference.md` |
| Browser limits | `.cursor/skills/apply-for-job/browser.md` |
| Agent | `.cursor/agents/job-application-agent.md` |
| Routing rule | `.cursor/rules/apply-for-job-routing.mdc` |
| Local helper | `.cursor/skills/apply-for-job/scripts/apply_for_job.py` |
| PDF generator | `.cursor/skills/apply-for-job/scripts/pdf_resume.py` |

The parent agent delegates one URL to `job-application-agent` and does not run the workflow itself. The agent is pinned to `grok-4.7[effort=high,fast=false]`. That is the documented Grok 4.7 model id, with high effort and the standard speed tier. Cursor may still fall back when a plan or admin policy blocks the model. The skill tells the agent to stop rather than continue on another model. This repository has no separate setting that can prevent that product fallback.

The helper uses the Python 3.11 standard library. It validates the URL, names the folder, stores `job-details.json`, hashes the read-only default resume, renders the PDF, and enforces both approvals. The PDF is one-column Helvetica text. The renderer checks that the text can be extracted and that the source words are present.

Application folders are `Jobs Applied/<job-name>-<eight-character-id>/`. `/Jobs Applied/` is in `.gitignore`. No path under that directory was tracked when the ignore rule was added. The default resume is not modified. The career profile database is not an input or an output.

Resume approval is stored with the PDF SHA-256. Submission approval is a later field and is stored with the `application.md` SHA-256. Changing either file invalidates the matching approval. A new conversation resumes from `job-details.json`. Login, CAPTCHA, MFA, an unsupported upload, and a personal signature stop for the user.

The installed Cursor browser can navigate and fill text. Its schema does not include a file upload command. The user uploads the approved PDF when automation cannot. Cookies and passwords are not written into the application files.

Known limit: delegation depends on Cursor loading the project subagent and on the parent following the routing rule. It is not a hard router. During implementation, the session's subagent launcher accepted only built-in subagent types and rejected `job-application-agent`. The model pin was not executed in that session. Cursor documents a product fallback when a plan or admin policy blocks the configured model. The implementation does not claim that every Cursor version will launch the pinned model automatically.
