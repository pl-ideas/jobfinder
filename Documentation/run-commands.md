# Run Commands

Run commands from the `Source` directory:

```powershell
cd "c:\Development\Personal Dev\JobFinder\Source"
```

## Local results page

Show the saved stage-1 jobs and refresh them from this computer:

```powershell
python -m jobfinder.cli ui
```

Open `http://127.0.0.1:8765/`. The page reads `data\job-board.sqlite3`. Refresh runs the same scan as `discover-job-boards --limit-per-query 100 --search-pages 5` and merges matches into that database. An empty database is filled once from `Job Database\01-job-board-results\jobs.json`. The Source column shows the board from the application link, such as Greenhouse, Ashby, Dice, or LinkedIn. The page does not log in or apply. Run the command in your own terminal, then open that address in a browser.

### Job descriptions

The Description column is the R1/R1.1 acquisition workflow:

1. Select `Add` for a job with no saved description, or `View / Edit` for a job that already has one.
2. Confirm the company, title, and original application link.
3. For jobs without a saved description, opening the job workspace starts one bounded background acquisition attempt. The page shows progress and does not block navigation.
4. Use `Retrieve Job Description` to make an explicit attempt after a failed/deferred attempt, or `Refresh Description` to make an explicit new attempt for a previously saved job.
5. Review the acquired content in the formatted preview, plus warnings and Technical Details. Generic HTML extraction can be partial and should be corrected before saving.
6. Use `Edit Description` when the retrieved content needs correction. The editor contains the canonical plain text and is the text that will be saved.
7. Save the reviewed description, or use manual paste when acquisition is unavailable, partial, expired, blocked, or inaccurate.
8. Review the current saved version and version history.

Descriptions are stored in `data\job-board.sqlite3` and are keyed by normalized application URL, not by transient SQLite row id. Editing changed text creates a new immutable version. Saving identical text does not create a duplicate version. Manual paste provenance is recorded as `manual_paste`; the application does not claim that pasted content was automatically retrieved or independently verified complete.

Saving an unmodified acquired draft preserves its acquisition method, such as `schema_org_jobposting`. Saving an edited acquired draft records the saved version as `manual_correction` while retaining the source URL/label context. Historical acquisition attempts and immutable description versions are not rewritten.

Automatic acquisition uses public source URLs already present on the discovered job. The order is stored discovery text if a complete description is ever available, Schema.org `JobPosting` JSON-LD, offline-tested Greenhouse and Lever public endpoints, generic public HTML extraction, and then manual fallback. Current board discovery does not persist complete descriptions, and snippets are not treated as complete descriptions.

Acquisition attempts are recorded in `job_description_acquisition_attempts` with status, method, completeness, original URL, final URL, content hash, timestamp, warnings, and diagnostics. Saved descriptions remain immutable in `job_description_versions`.

The editor treats all acquired or pasted content as untrusted plain text. HTML and scripts are escaped when displayed. Acquisition does not call AI providers, extract requirements, match candidate evidence, generate resumes, transmit candidate information, log in, bypass CAPTCHA, or apply to jobs.

Security controls for live-source readiness: retrieval resolves hostnames and validates all IPv4/IPv6 answers, blocks local/private/link-local/reserved/multicast/unspecified destinations, validates each redirect target before following it, limits redirects, verifies TLS certificates with the default Python SSL context, enforces response size while reading, allows only text/HTML/JSON content types, and sends no credentials, cookies, candidate data, resume data, or AI-provider payloads.

### First live acquisition validation target

Do not run this until Phillip explicitly authorizes the live request.

The first proposed target is the existing Acuity, Inc. `Software Engineer` record from the local board database:

```text
Source: Built In
Posting URL: https://builtin.com/job/software-engineer/13213682
Application URL: https://builtin.com/job/software-engineer/13213682?handler=ApplyRedirect
```

Procedure after authorization:

1. Start the local UI normally.
2. Open the Acuity job workspace from Saved Jobs.
3. Confirm the Description tab uses the posting URL as the first acquisition candidate and leaves the canonical application URL unchanged.
4. Allow the single automatic acquisition attempt to finish.
5. Review the retrieved draft, warnings, and Technical Details.
6. Save only if the content is the correct complete posting; otherwise use manual paste.
7. Do not run requirements extraction until the description has been reviewed and saved.

### Job requirements

The Requirements column is the R2 review workflow:

1. Save a job description first. Requirements are `Unavailable` until a description exists.
2. Select `Analyze` to run deterministic mock extraction for the current description version.
3. Review the extracted requirements, categories, priorities, source excerpts, alternatives, years, constraints, and notes.
4. Correct fields, remove incorrect requirements, or add a missing requirement with supporting source evidence.
5. Save the reviewed analysis.
6. Approve the exact reviewed analysis version when validation passes.

Requirements analyses are stored in `data\job-board.sqlite3` and are tied to the exact job description version and content hash. If the job description changes, existing analyses remain available but become `Outdated` for the current description. Approval does not prove that the employer posting is current or complete; it approves the reviewed interpretation of the saved description.

The deterministic mock provider is an offline fixture provider for development and tests. It does not contact external AI services and should not be treated as production AI analysis. R2 does not perform candidate matching, fit scoring, resume generation, or provider API calls.

### Candidate matching

The Candidate Match column is the R3 deterministic evidence-coverage workflow:

1. Save a job description.
2. Analyze and approve requirements for the current description.
3. Select `Analyze` in Candidate Match to generate a deterministic match report.
4. Review required and preferred coverage, employment constraints, supporting evidence, gaps, and confirmation-needed items.
5. Re-run matching when the description, approved requirements, or relevant candidate evidence changes.

Match reports are stored in `data\job-board.sqlite3` and reference the exact description version, approved requirements analysis, requirements hash, candidate evidence fingerprint, matching engine version, and normalization config version. Historical reports remain available. If dependencies change, the current report is shown as `Outdated`.

Candidate matching reads `data\jobfinder.sqlite3` but does not modify career profile records, approve imported evidence, reconcile dates, or edit the master resume. Coverage metrics are deterministic evidence summaries, not ATS scores, hiring probabilities, or resume-generation decisions.

### Tailored resumes

The Resume column is the R4 deterministic mock resume workflow:

1. Save a job description.
2. Analyze and approve requirements.
3. Generate a current candidate match report.
4. Select `Generate` in Resume to create a deterministic mock resume version.
5. Review the browser preview, canonical structured JSON, integrity findings, evidence references, readiness blockers, and version history.
6. Save supported edits as a new version.
7. Approve an exact eligible version for development review.

Resume versions are stored in `data\job-board.sqlite3`. The canonical structured JSON is authoritative; Markdown/browser previews are derived. R4 does not write `Documentation\current-resume.md`, does not create Markdown/PDF/DOCX resume files, and does not modify career profile evidence.

Mock-generated resumes are not application-ready. Application readiness still requires resolved contact information, production provider acceptance, and later export/application milestones. R4 does not perform screening, refinement, PDF generation, DOCX generation, or external AI calls.

## Quick Full Pipeline

Run all four stages in order:

```powershell
python -m jobfinder.cli discover-job-boards --limit-per-query 100 --search-pages 5
python -m jobfinder.cli discover-job-boards-auth
python -m jobfinder.cli verify-company-sites --limit-companies 100
python -m jobfinder.cli discover-career-pages
python -m jobfinder.cli discover-verified-jobs --limit-pages-per-company 100
```

Each stage automatically uses the latest JSON file from the previous stage unless `--input-file` is provided.

## Stage 1A: No-Auth Job Board Scan

Scan supported no-auth job boards and merge results into the stage 1 JSON file:

```powershell
python -m jobfinder.cli discover-job-boards --limit-per-query 100 --search-pages 5
```

This command uses:

```text
Documentation\job-board-sites-no-auth.md
```

Each search term requests up to five results pages. `--search-pages` changes that depth. A search stops before the fifth page when a later page contains no new job links. `--limit-per-query` still caps how many links are opened from each individual results page.

`discover-daily` is an alias for the same no-auth scan.

## Stage 1B: Auth-Required Job Board Scan

Print the next browser-session checkpoint from the auth list:

```powershell
python -m jobfinder.cli discover-job-boards-auth
```

This command uses:

```text
Documentation\job-board-sites-auth.md
```

This command does not perform a background HTTP scan. It prints the stored URL and asks you to have the Cursor agent open that URL in Cursor's browser. You log in manually, then tell the agent authentication is complete so it can use the open browser session read-only.

Print checkpoints for all auth-required boards:

```powershell
python -m jobfinder.cli discover-job-boards-auth --continue-after-auth-checkpoint
```

Output:

```text
..\Job Database\01-job-board-results\jobs.json
```

Suppress progress output:

```powershell
python -m jobfinder.cli discover-job-boards --quiet
```

## Stage 2: Verify Company Sites

Find and verify official company homepages from the latest stage 1 job-board file:

```powershell
python -m jobfinder.cli verify-company-sites
```

Input:

```text
..\Job Database\01-job-board-results\jobs.json
```

Output:

```text
..\Job Database\02-verified-company-sites\company-sites.json
```

Review up to 100 companies:

```powershell
python -m jobfinder.cli verify-company-sites --limit-companies 100
```

Use a specific stage 1 file:

```powershell
python -m jobfinder.cli verify-company-sites --input-file "..\Job Database\01-job-board-results\jobs.json"
```

## Stage 3: Discover Career Pages

Scan verified company homepages for career and job page links:

```powershell
python -m jobfinder.cli discover-career-pages
```

Input:

```text
..\Job Database\02-verified-company-sites\company-sites.json
```

Output:

```text
..\Job Database\03-verified-career-pages\career-pages.json
```

Use a specific stage 2 file:

```powershell
python -m jobfinder.cli discover-career-pages --input-file "..\Job Database\02-verified-company-sites\company-sites.json"
```

## Stage 4: Discover Verified Jobs

Scan verified career pages for matching remote software-development jobs:

```powershell
python -m jobfinder.cli discover-verified-jobs
```

Input:

```text
..\Job Database\03-verified-career-pages\career-pages.json
```

Output:

```text
..\Job Database\04-matched-company-jobs\verified-jobs.json
```

Limit per-company page traversal:

```powershell
python -m jobfinder.cli discover-verified-jobs --limit-pages-per-company 100
```

## Output Location

Stage outputs are stored under numbered folders:

```text
Job Database\01-job-board-results\jobs.json
Job Database\02-verified-company-sites\company-sites.json
Job Database\03-verified-career-pages\career-pages.json
Job Database\04-matched-company-jobs\verified-jobs.json
```

Each stage appends into its single output file by loading existing records, merging new results, and avoiding duplicates. All commands print progress unless `--quiet` is provided. Stage 2 uses public search results to verify official homepages and does not guess domains from company names.

## Authentication-Blocked Sites

If a job board requires authentication, stage 1 saves the accessible results collected so far and prints a browser-login checkpoint:

```text
BROWSER LOGIN REQUIRED: <site name>.
```

At that point:

1. Open the site normally in a browser.
2. Log in manually yourself.
3. Do not provide credentials to the agent.
4. After login is complete, request a browser-session scan for that specific site.

The scanner must not enter credentials, bypass CAPTCHA/MFA, submit applications, save jobs, message recruiters, or store cookies/tokens/session data.

Stage 1 also updates the local board lists:

```text
Documentation\job-board-sites-no-auth.md
Documentation\job-board-sites-auth.md
```

When a site requires authentication, it is removed from the no-auth list and added to the auth-required list.

To skip authentication-blocked sources and keep scanning later sources during a terminal run:

```powershell
python -m jobfinder.cli discover-job-boards --continue-after-auth-checkpoint
```

## Status Signals

Stage 2 company statuses include:

```text
VERIFIED
NO_SEARCH_RESULTS
MANUAL_VERIFICATION
EXCLUDED_EMPLOYER
FAILED
```

Stage 3 career-page statuses include:

```text
CAREER_PAGE_FOUND
HOMEPAGE_FOUND_NO_CAREER_LINKS
FAILED
```

Stage 4 review statuses include:

```text
FULLY_REVIEWED
LIMIT_REACHED
POSSIBLE_JS_PAGINATION
FAILED
```

## Career Profile

Run these from the `Source` directory. They read `Documentation/current-resume.md` and write only under `data/`. They do not change discovery commands.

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
python -m jobfinder.cli profile validate
python -m jobfinder.cli profile report
python -m jobfinder.cli profile export
```

`profile report` writes `data/career-profile-review.md`. `profile export` writes `data/exports/career-profile.json`. Add `--db` to point at another SQLite file. `approve-import` and `approve-employer` write only when `--authorize` is present. `--preview` does not confirm records. Approval of one source hash does not confirm records imported from a different hash.

## Apply-for-job skill

This is a Cursor skill, not a `jobfinder` CLI command. It does not change discovery, ranking, Remotive, or the career profile.

Invoke it in Cursor with a job posting URL:

```text
/apply-for-job https://example.com/careers/senior-software-engineer
```

The parent agent is instructed to delegate to `job-application-agent`. The workflow is `.cursor/skills/apply-for-job/SKILL.md`. The pinned model in `.cursor/agents/job-application-agent.md` is `grok-4.7[effort=high,fast=false]`. The implementation session could not launch that agent: its subagent list contained only Cursor's built-in types. If a later session also rejects it, stop and do not run the workflow on another agent or model.

The skill asks for resume approval before it fills an application, and for a second approval before submission. Generated files go under `Jobs Applied/`, which is gitignored. `Documentation/current-resume.md` is read and not written.

Local checks, from the repository root:

```powershell
python -m unittest discover -s ".cursor/skills/apply-for-job/tests" -v
```

Deterministic helpers:

```powershell
python .cursor/skills/apply-for-job/scripts/apply_for_job.py validate-url "https://example.com/careers/role"
python .cursor/skills/apply-for-job/scripts/apply_for_job.py status --application "Jobs Applied/<folder>"
```

The status command is how an interrupted application is resumed. It does not submit anything. Browser limits, including the lack of a verified PDF upload command, are in `.cursor/skills/apply-for-job/browser.md`.

## R5.1 Direct xAI Provider Offline Checks

R5.1 adds direct xAI provider infrastructure but does not authorize live provider execution. These checks use mocked HTTP responses and synthetic credentials only:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_xai_provider tests.test_provider_execution
python -m unittest discover -s tests
```

The production provider remains disabled by default. Do not create an API key or run a live xAI request unless Phillip explicitly authorizes the exact live validation operation.

R5.2A credential setup, performed by Phillip only:

1. Sign in at `https://console.x.ai`.
2. Select the intended team and confirm API credits or billing prerequisites.
3. Create a dedicated Job Finder API key with the narrowest available endpoint/model ACLs for Responses API and `grok-4.7`.
4. Store the key locally. Do not paste it into chat:

```powershell
cmdkey /generic:jobfinder/xai-api-key /user:xai /pass:<paste-key-locally-here>
```

5. Verify local credential availability without displaying the value:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation credential-check
```

R5.2A prepared non-inference connectivity validation, not executed:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation connectivity --endpoint "https://api.x.ai/v1" --model "grok-4.7" --request-budget-usd 0.05 --authorize-live-connectivity "I authorize one live non-inference xAI connectivity validation"
```

This uses `GET /v1/api-key` and `GET /v1/models`. It checks credential validity and model access only; it does not prove inference success.

R5.2A prepared synthetic inference validation, not executed:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation synthetic-requirements --endpoint "https://api.x.ai/v1" --model "grok-4.7" --timeout-seconds 120 --request-budget-usd 0.05 --authorize-live-inference "I authorize one live synthetic xAI requirements extraction request"
```

This sends one fictional job description only. It uses `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, structured JSON schema, `store=false`, no tools, no parallel tool calls, no automatic retries, validates source excerpts, captures provider usage, estimates cost, and writes sanitized diagnostics under `data/xai-live-validation/`.

R5.2A timeout follow-up, not executed:

The first authorized synthetic inference timed out. Investigation found the old transport effectively used a 10-second socket timeout for response headers/body despite `--timeout-seconds 120`. The next proposed test changes only the timeout and keeps the same fictional payload, endpoint, model, reasoning, schema, no-tools setting, no-retry policy, and $0.05 estimate limit:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation synthetic-requirements --endpoint "https://api.x.ai/v1" --model "grok-4.7" --timeout-seconds 900 --request-budget-usd 0.05 --authorize-live-inference "I authorize one live synthetic xAI requirements extraction request"
```

This command is not authorized until Phillip explicitly approves another potentially billable synthetic inference.

Any live execution needs a separate approval. Do not retry ambiguous timeouts automatically because the provider may already have processed the request.

R5.2B structured-output follow-up:

The second authorized synthetic inference used the corrected 900-second timeout and failed local validation with `validation_error: Invalid requirement category.` Do not run another live inference until Phillip explicitly authorizes it.

The local root cause was a contract mismatch: the provider-facing requirements schema allowed unconstrained strings for requirement categories, priorities, and review statuses, while the application validator enforced domain enumerations. The schema also omitted durable fields expected by application validation. The corrected schema is now generated from the domain constants in `jobfinder.job_requirements`.

Offline validation commands after the correction:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
python -m unittest discover -s tests
```

If another live synthetic requirements test is approved, use the same isolated fictional request boundary and keep retries disabled. The proposed command remains:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation synthetic-requirements --endpoint "https://api.x.ai/v1" --model "grok-4.7" --timeout-seconds 900 --request-budget-usd 0.05 --authorize-live-inference "I authorize one live synthetic xAI requirements extraction request"
```

R5.2B third synthetic inference result:

Phillip ran the corrected command once. It completed successfully with `grok-4.7` against `https://api.x.ai/v1` in 26,406 ms. The sanitized diagnostic artifact is:

```text
Source\data\xai-live-validation\20261213T041356Z-synthetic-requirements.json
```

Retained metrics: 1,931 input tokens, 3,893 output tokens, 17 requirements, and $0.02722 application-estimated cost. The artifact is under ignored `Source\data\` and does not contain credentials.

Limitations: the success artifact does not retain the generated requirement objects, HTTP status, provider response id, provider request id/header, cached tokens, reasoning tokens, total tokens, provider-reported cost, or lifecycle stages. A requirement-by-requirement semantic review requires retaining the structured output or another explicit review artifact in a future validation.

R5.2C production requirements extraction is not authorized. Do not run production provider extraction on a real saved job until Phillip explicitly authorizes that milestone and the exact live operation.

## R5.2C Offline UI Integration Checks

R5.2C integrates xAI requirements extraction into the existing Requirements UI, but live execution remains disabled by default. Credentials alone do not enable live requests.

Offline validation commands:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
python -m unittest discover -s tests
```

Expected behavior in the UI:

1. Start the local results page with `python -m jobfinder.cli ui`.
2. Open a saved job with a current description.
3. Open Requirements.
4. Mock extraction remains available and deterministic.
5. The xAI provider panel shows `xai_direct_responses`, `https://api.x.ai/v1`, `grok-4.7`, reasoning `medium`, output limit `4096`, and the `$0.05` application-side estimate threshold.
6. xAI controls are disabled unless app-level production activation is explicitly configured.
7. When activated in a mocked/offline test, xAI execution queues a provider job, displays queued/running/completed states, persists usage/cost metadata, and saves a validated requirements analysis for review.

Do not perform live UI validation until Phillip explicitly authorizes the exact live operation.

### R5.2C Live Requirements UI Startup

The supported UI command keeps live requirements extraction disabled unless explicitly enabled for the current process.

Disabled default:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.cli ui
```

Explicit process-local activation:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.cli ui --enable-xai-requirements
```

Disable again:

```powershell
# Stop the running UI server, then restart without the activation flag.
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.cli ui
```

`--enable-xai-requirements` does not persist to SQLite, local storage, environment variables, or configuration files. It does not call xAI, consume credits, queue provider jobs, transmit candidate data, or enable live resume generation. It only enables the existing xAI requirements controls in that running UI process.

Every live requirements extraction still requires the exact authorization phrase in the Requirements workflow:

```text
I authorize one potentially billable xAI requirements extraction request
```

The provider configuration remains:

```text
Provider: xai_direct_responses
Endpoint: https://api.x.ai/v1
Model: grok-4.7
Reasoning: medium
Maximum output tokens: 4096
Connect timeout: 10 seconds
Request timeout: 900 seconds
Maximum attempts: 1
Estimated request threshold: $0.05
```

CLI activation correction validation:

```text
python -m unittest tests.test_results_ui
Result: 37 passed.

python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
Result: 70 passed.

python -m unittest discover -s tests
Result: 192 passed.
```

## UI-1 Application Workspace Review

UI-1 modernizes the same local results UI. It does not authorize live xAI execution.

Launch the updated UI:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.cli ui
```

Open `http://127.0.0.1:8765/`.

Review checklist:

1. Confirm the main Jobs workspace is readable and has no overlapping columns.
2. Use search, work mode, source, workflow status, sorting, page size, and pagination.
3. Open a job and review the Overview, Description, Requirements, Match, Resume, and Application tabs.
4. Confirm Requirements still shows deterministic mock extraction and disabled-by-default xAI controls.
5. Confirm provider execution status, usage/cost language, local cancellation language, review/edit controls, and approval controls remain understandable.
6. Confirm candidate matching and resume workflows remain accessible from the job detail tabs.

For local visual testing, use an isolated or temporary board database. Do not run live xAI validation, do not enable production provider execution, and do not use real candidate data for UI fixtures.

UI-1 visual verification in development used an isolated ignored fixture database under `Source\data\ui1-visual` and captured screenshots for the main workspace, filtered results, job overview, description, requirements/provider execution, match, resume, and narrow viewport. Desktop viewport checks at 1280, 1440, and 1920 pixels plus a 900-pixel narrower check showed no page-level horizontal scrolling in the fixture.

## UI-1.1 User Experience Refinement Checks

UI-1.1 refines the existing UI shell and workflows. It does not authorize live xAI execution, billable operations, production provider activation, real candidate data, or automated applications.

Focused UI tests:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_results_ui
```

Focused UI/provider regression:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
```

Full regression:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest discover -s tests
```

UI-1.1 validation recorded during implementation:

```text
python -m unittest tests.test_results_ui
Result: 30 passed.

python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
Result: 63 passed.

python -m unittest discover -s tests
Result: 185 passed.
```

Browser visual verification should use an isolated fixture database with fictional jobs and mocked provider responses. Capture Saved Jobs, Job Overview, Requirements, Candidate Match, and Resume at 1280px, 1440px, and 1920px. Confirm no page-level horizontal scrolling, no overlapping columns, readable long job titles, preserved original-posting links, safe Requirements auto-refresh behavior, evidence coverage summary, and sanitized Resume preview rendering.

## UI-1.2 Dark Mode Validation

UI-1.2 adds theme support to the same local Python UI. Do not use live providers, production provider activation, real candidate data, or billable operations.

Focused UI tests:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_results_ui
```

Focused UI/provider regression:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
```

Full regression:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m unittest discover -s tests
```

UI-1.2 validation recorded during implementation:

```text
python -m unittest tests.test_results_ui
Result: 33 passed.

python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements
Result: 66 passed.

python -m unittest discover -s tests
Result: 188 passed.
```

Browser visual verification should use an isolated fixture database with fictional jobs and mocked provider responses. Confirm:

1. Dark is the initial default.
2. Dark, Light, and System selector buttons apply immediately without reload.
3. Theme preference persists through browser local storage key `jobfinder.theme`.
4. System mode follows `prefers-color-scheme`.
5. Saved Jobs, Job Overview, Description, Requirements, Candidate Match, Resume, and AI Settings are readable in dark mode.
6. Expanded Technical Details and the Resume Advanced Editor are readable.
7. Disabled provider controls, warnings, errors, status badges, form controls, focus states, and substantial tables remain readable.
8. The resume preview remains a white document surface with dark text inside the dark workspace.
9. Light mode still renders correctly.
10. 1280px, 1440px, and 1920px desktop viewports show no page-level horizontal scrolling or overlapping columns.

During implementation, the isolated UI was served from ignored fixture data under `Source\data\ui12-visual` on localhost. Screenshots were captured as `ui12-dark-*.png` plus `ui12-light-saved-jobs-regression.png`.
