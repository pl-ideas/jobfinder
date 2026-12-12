# JobFinder Architecture

This document describes the application that exists today and the direction approved on 2026-11-29. The implementation record is the source tree. The approved plan, including data models and milestones, is `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md`. Current repository facts are in `Documentation/JOB-FINDER-CONTEXT.md`.

## Existing functionality

Job Finder is a local Python 3.11 command-line tool. Runtime dependencies are empty. HTTP uses the standard library. There is no account system, scheduler, or model client.

`python -m jobfinder.cli ui` serves a localhost page at `http://127.0.0.1:8765/`. The page lists board jobs from `data/job-board.sqlite3`. That database is separate from the career profile in `data/jobfinder.sqlite3`. The first time the page or Refresh opens an empty job database, it copies `Job Database/01-job-board-results/jobs.json` into it. Refresh runs the same no-auth board scan as `discover-job-boards` and merges the matches into the SQLite file. The scan still updates the JSON file because the company-career commands read it. This is not the Milestone 7 review UI.

Two discovery pipelines run side by side. They do not share a database.

```text
Remotive API
    -> JobPosting
    -> SQLite table jobs (created only when fetch runs; not stored in Git)
    -> keyword filters
    -> printed list

Public job-board pages
    -> DailyJobRecord
    -> skill classification and keyword rank
    -> Job Database/01-job-board-results/jobs.json
    -> company homepage, career page, and verified-job stages
    -> Job Database/02 through 04
```

The Remotive record keeps the job description. The JSON discovery record does not. Ranking and skill classification read markdown keyword lists. They do not parse employment history.

Discovery commands and stage files are operational and are to be preserved. Keyword ranking behavior stays as implemented in `Source/jobfinder/job_ranking.py`. Automatic job application is out of scope.

Private operational files created after Milestone 0 are ignored by the root `.gitignore`. Files already tracked, including `Documentation/current-resume.md` and `Job Database/`, stay tracked. Ignore rules do not erase Git history.

## Planned functionality

Approved, and not built yet except for the career profile described below. Milestones 0 and 1 are in the working tree. Milestone 0 is accepted. Milestone 1 is waiting for review. Milestones 2 through 5 complete the MVP. They add job-description intake, evidence fit, integrity-gated resume generation, and simulated screening.

```text
Manual job description
    -> accepted requirements
    -> verified role-scoped career profile
    -> evidence and gap report
    -> generated resume version
    -> deterministic integrity gate
    -> independent simulated screening and bounded refinement
    -> human approval
    -> Markdown export
```

Later milestones add DOCX and PDF, a localhost review UI, read-only import from discovery, local application records, and application outcome analysis. None of those are implemented.

Planned boundaries:

| Area | Role | State |
| --- | --- | --- |
| Job discovery | Existing adapters, JSON stages, keyword rank | Exists. Leave the pipeline in place. |
| Career profile | Employer, title, dates, and technologies with verification status | Implemented in Milestone 1. Stored in `data/jobfinder.sqlite3`. |
| Job evaluation | Required and preferred qualifications, then evidence fit | Not built. Generation waits for a person to accept the requirements. |
| Resume intelligence | Versions, integrity, simulated screening, refinement, approval | Not built. Generators must not write `Documentation/current-resume.md`. |
| Application management | Local status linked to an approved resume version | Not built. No automated submission. |
| Model gateway | Fake client, a manual prompt-and-response exchange, and a future direct API | Not built. No provider SDK is installed. |

The resume-intelligence system of record will be a new SQLite file under `data/`. That directory is gitignored and has not been created. Discovery JSON and the Remotive SQLite path stay as they are.

Workflow control will be ordinary Python functions with human gates. An autonomous agent framework is not part of the approved design. Simulated screening results must be labeled as simulations, not employer ATS scores.

## Implemented career profile

Milestone 1 adds `Source/jobfinder/profile/` and the `profile` CLI command group. Discovery modules do not import it. `Documentation/current-resume.md` is read and never written.

Verification status and evidence source are separate columns.

| Status | Meaning | Resume generation |
| --- | --- | --- |
| `supported_by_master_resume` | Text was found in the master resume | Not eligible |
| `candidate_confirmed` | The candidate confirmed the fact | Eligible only when scope is not `unresolved` |
| `pending_verification` | Waiting for a decision | Not eligible |
| `rejected` | Must not be used | Not eligible |

An employer claim also requires scope `employment`. A career-wide skill is never copied onto an employer by import. `profile associate` is the only way to attach an unresolved record to an employer, and it applies only to unresolved records.

Schema version 2 tables: `schema_migrations`, `import_runs`, `identity`, `profile_links`, `contact_details`, `employment`, `experience`, `technologies`, `experience_technologies`, `verification_approvals`. Dates are `YYYY-MM` when the resume line can be parsed. Original date text is kept. Overlapping months are stored and reported. They are not validation errors. Each imported row stores the resume sha256 it came from. Candidate confirmation is stored separately in `verification_status`, `verified_at`, `approval_scope`, and `approved_source_sha256`. Evidence source and source reference stay as imported.

Claim eligibility is destination-specific:

| Confirmed scope | Professional profile | Technical expertise | Employer-specific | Independent project |
| --- | --- | --- | --- | --- |
| Career-wide | Yes | Yes | No | No |
| Unresolved, without employment or independent wording | Yes | Yes | No | No |
| Employment | Yes | Yes | Yes, for that employer | No |
| Independent | Yes, when the wording does not assert an employer | Yes | No | Yes |

`supported_by_master_resume`, `pending_verification`, and `rejected` records are not eligible for any generated claim. Approving one resume hash does not approve rows imported from a different hash.

Technology release-date checks are not implemented. The reserved function is `jobfinder.profile.validate.technology_release_date_findings`.

Commands, from the `Source` directory:

```powershell
python -m jobfinder.cli profile init
python -m jobfinder.cli profile import-resume
python -m jobfinder.cli profile apply-supplements
python -m jobfinder.cli profile show
python -m jobfinder.cli profile list-employment
python -m jobfinder.cli profile list-experience
python -m jobfinder.cli profile list-skills
python -m jobfinder.cli profile list-unresolved
python -m jobfinder.cli profile list-unresolved-scope
python -m jobfinder.cli profile confirm EXPERIENCE_ID
python -m jobfinder.cli profile reject EXPERIENCE_ID
python -m jobfinder.cli profile associate EXPERIENCE_ID --employment EMPLOYMENT_ID
python -m jobfinder.cli profile approve-import --preview
python -m jobfinder.cli profile approve-import --authorize "I approve the imported master resume records for this source hash"
python -m jobfinder.cli profile approve-employer --employment EMPLOYMENT_ID --preview
python -m jobfinder.cli profile approve-employer --employment EMPLOYMENT_ID --authorize "I approve the imported records for this employer and source hash"
python -m jobfinder.cli profile export
python -m jobfinder.cli profile report
python -m jobfinder.cli profile validate
```

`--db` overrides `data/jobfinder.sqlite3`. `profile export` writes `data/exports/career-profile.json`. `profile report` writes `data/career-profile-review.md`. Both refuse `Documentation/current-resume.md` and any path under `Documentation/`.

The current private import contains 10 employment records, 95 experience records, and 26 career-wide skills. Imported resume rows remain `supported_by_master_resume` until the candidate runs an approval command. Git and on-call supplements are employer-specific. GitHub Actions, MCP, AI agents, and tool calling stay unresolved and can support professional-profile and technical-expertise claims without an employer. The only local resume file in the Python application is `Documentation/current-resume.md`. A newer ChatGPT resume was reported and is not in the repository, so it has not been imported.

## Standalone application skill

The `apply-for-job` Cursor skill is a workspace workflow. It is not part of the Python package and it does not implement Milestones 2 through 5. Discovery, ranking, Remotive, and the career profile are unchanged.

Invocation is `/apply-for-job <job-posting-url>`. The parent agent routes that invocation to `.cursor/agents/job-application-agent.md`. The skill at `.cursor/skills/apply-for-job/SKILL.md` is the workflow. The agent file only identifies the agent, pins the model, and points at the skill.

The pinned model is `grok-4.7[effort=high,fast=false]`. Cursor documents `grok-4.7` as the model id and documents bracket parameters for effort and speed. High effort is the model's default reasoning level. `fast=false` selects the standard speed tier, whose published token rates are lower than the fast tier. The model is in Cursor's included model pool, so it is not billed as a separate third-party model. Cursor can still substitute another model when an admin blocks it, the plan does not include it, or a legacy request-based plan requires Max Mode. The agent is instructed to stop in that case. There is no additional Cursor setting in this repository that can disable that product fallback.

Routing is the skill plus `.cursor/rules/apply-for-job-routing.mdc`. The parent delegates through Cursor's subagent mechanism. This repository cannot install a hard dispatcher. If the dedicated agent cannot be launched on the pinned model, the parent stops. During implementation, the session's subagent launcher accepted only Cursor's built-in subagent types and rejected `job-application-agent`. Automatic routing and the model pin are therefore configured, but they were not executed successfully in that session. A later Cursor session may load project agents after the file exists. That was not verified here.

Runtime requirements are Python 3.11 with the standard library, the local script under `.cursor/skills/apply-for-job/scripts/`, and the Cursor browser. PDF generation is local and has no package dependency. The script writes one-column Helvetica text and validates extractable text before it records a hash.

Each application lives under the gitignored `Jobs Applied/<job-name>-<id>/` directory. The state file is `job-details.json`. Resume approval and submission approval are separate commands, and each one is stored with the hash it approved. A changed resume PDF or a changed `application.md` invalidates the matching approval. Login, CAPTCHA, MFA, unsupported uploads, and personal legal signatures stop for the user. The workflow reloads state from disk after interruption.

The browser tools verified for this workspace can navigate and fill text fields. The installed browser schema has no file-upload command, and filesystem file-input calls are denied. When an employer form needs an upload the agent cannot perform, the user uploads the approved PDF. Session cookies are not saved.

Private application files are ignored by `/Jobs Applied/` in the root `.gitignore`. The default resume remains read-only. The skill does not write the career profile database.
