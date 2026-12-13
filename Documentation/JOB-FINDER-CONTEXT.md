# Job Finder Project Context

Audit date: 2026-11-29. Milestone 0 and Milestone 1 notes were added the same day. Current status was updated on 2026-12-12.  
Baseline commit: `93aa6056008bbef1382c6ee9ee196fad8ef71d5a` on `main`.  
Working tree at the original audit: clean. After the audit, the architecture proposal, this context file, Milestone 0 documentation, `.gitignore`, and the Milestone 1 career profile package are uncommitted. Discovery ranking source is unchanged.  
The approved plan is `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md`. Milestone status is `Documentation/Progress.md`.

Scope of verification: repository files, local JSON databases, and the local unit-test suite. No live job-board, company-site, Remotive, Bing, or model-provider requests were made for this audit.

## Current status — 2026-12-12

Job Finder is a local Python 3.11 command-line program with an empty dependency list. HTTP uses the standard library. There is no account system, scheduler, or model client. Automatic job application is out of scope.

Milestone 0 is accepted. Milestone 1 technical architecture is accepted. Candidate evidence approval is a separate decision and has not been granted. R1 job description acquisition and persistence is accepted. R1.1 automated job description acquisition is implemented offline and pauses R5.2C live validation until human review. R2 structured job requirements extraction and review is accepted. R3 candidate evidence matching and gap analysis is accepted. R4 integrity-gated resume generation and version management is accepted. R5.1 direct xAI API provider implementation and offline validation is accepted as offline provider infrastructure. R5.2A live xAI provider preparation is accepted for setup/connectivity. R5.2B is accepted for technical provider integration; semantic review remains outstanding because the success artifact did not retain the structured requirements. R5.2C offline UI integration is implemented. UI-1, UI-1.1, and UI-1.2 are accepted. Live production activation, additional live inference, R5.3 through R5.6, R6, and R7 are not authorized. Cursor SDK integration remains suspended. The preferred production provider candidate is the direct xAI API. The working tree has not been committed.

`Documentation/current-resume.md` is the only resume in the repository. It is read-only. Generators, imports, and the results page must not write it.

### Saved data

| Store | Path | What it holds |
| --- | --- | --- |
| Master resume | `Documentation/current-resume.md` | Hand-written resume. Discovery ranking still reads this file as keyword text. |
| Career profile | `data/jobfinder.sqlite3` | Imported employment, experience, technologies, and verification. Private and gitignored. |
| Board jobs, R1/R1.1 descriptions, R2 requirements, R3 matches, and R4 resumes | `data/job-board.sqlite3` | The job list shown by the results page, immutable job-description versions, automatic acquisition attempts, structured requirements analyses, candidate match reports, and tailored resume versions. Private and gitignored. |
| Discovery JSON | `Job Database/01` through `04` | Stage files. Company-career commands still read these. Stage 1 does not keep full job descriptions. |

The career profile was imported from the master resume and has not been bulk-approved. Rows with status `supported_by_master_resume` are not eligible for a generated resume until the candidate confirms them. A career-wide skill is not evidence of work at a named employer. The real profile must not be bulk-approved unless the candidate explicitly authorizes that command.

The board-job database was filled from `Job Database/01-job-board-results/jobs.json` (70 jobs). Refresh merges new matches into this database and still updates the stage 1 JSON file so the company-career commands keep working.

### Results page

Start it from the `Source` directory in a normal terminal:

```powershell
python -m jobfinder.cli ui
```

Open `http://127.0.0.1:8765/`. Leave that process running. Refresh has to run in a process the user starts.

Refresh scans these boards, in order, five results pages deep:

1. Built In
2. Dice
3. Indeed
4. LinkedIn Jobs
5. ZipRecruiter
6. Monster

If one board asks for a login, that board is skipped and the others continue. The scan does not log in, store credentials, or apply. Wellfound stays on the login-required list. The other names in `Documentation/job-board-sites-no-auth.md` have no scanner.

The page lists saved jobs newest posted date first. The Posted column is the date on the origin posting, displayed as `M-DD-YYYY`, for example `8-19-2026`. Jobs with no posted date stay at the bottom. The Source column is the board in the application link, such as Greenhouse or Dice, not only the board that was scanned. Rank and classification are not shown.

R1 adds a Description column to the same page. `Add` opens the Description workspace for jobs with no saved description. `View / Edit` opens the saved description and version history. R1.1 automatically starts one bounded background public acquisition attempt when an unsaved job workspace is opened, displays progress, stores retrieved text only as a review draft, and keeps explicit `Retrieve Job Description` and `Refresh Description` actions available. Manual paste remains the fallback. Failed or completed acquisition attempts are not repeated on every page load, and saved/manual descriptions are not overwritten. R2 adds a Requirements column. Requirements states are unavailable, analyze, review, approved, outdated, or failed. R3 adds a Candidate Match column. Candidate Match states are unavailable, analyze, view match, outdated, or failed. R4 adds a Resume column. Resume states are unavailable, generate, review, validation failed, approved, outdated, or failed. The page does not perform live AI extraction unless a separately authorized provider flow is enabled and explicitly authorized per request.

Duplicates are one row per company and title. Punctuation, `Inc`/`LLC`, and `.NET` versus `dotnet` do not make a second row. The kept copy prefers a more direct application link, then a higher keyword rank. Refresh does not delete jobs that were absent from the latest scan.

Keyword rank is overlap with the markdown skill and resume notes. It is not an employer ATS score and it is not a tailored-resume match.

R1.1 live-source readiness review hardened public description retrieval before live validation. Hostnames are resolved and all IPv4/IPv6 answers are checked for private, loopback, link-local, reserved, multicast, or unspecified destinations. Redirect destinations are validated before following, redirects are bounded, response size is enforced while reading, TLS certificate verification remains enabled, and requests do not carry cookies, credentials, candidate data, resume data, or AI-provider payloads.

The first proposed live acquisition target is the saved Acuity, Inc. `Software Engineer` Built In record. Read-only local database inspection found posting URL `https://builtin.com/job/software-engineer/13213682`, application redirect URL `https://builtin.com/job/software-engineer/13213682?handler=ApplyRedirect`, source `Built In`, and no saved description. The acquisition service tries the posting URL first, so it can validate against the actual posting page without changing the canonical application URL.

R1.1 readiness validation used mocked transports and isolated fictional browser data only: focused acquisition/UI tests ran 61 tests, 61 passed; full regression ran 209 tests, 209 passed. Live acquisition remains stopped at the human authorization checkpoint.

After the first authorized Acuity acquisition succeeded, the Description workspace review UI was refined without issuing another live request. Retrieved drafts now show the actual acquisition method in the primary status line, render a sanitized formatted preview by default, and keep a larger canonical editor under `Edit Description`. Saving unchanged acquired text preserves its acquisition provenance; saving edited acquired text records a `manual_correction` version. Existing acquisition history and saved immutable versions are not retroactively altered. Focused description-review tests ran 63 tests, 63 passed; full regression ran 211 tests, 211 passed.

### Resume intelligence

Section 21 of `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md` is approved, including R0 through R7. R0 has started and has one successful no-SDK-sandbox synthetic run. Windows Python 3.11.0 with `cursor-sdk` 1.6.0 fails during SDK bridge startup with `AttributeError: module 'os' has no attribute 'get_blocking'`. Phillip then established the dedicated `PersonalDev` WSL environment: Ubuntu 24.04.5 LTS, user `aliendev`, Python 3.12.3, venv `/home/aliendev/.venvs/jobfinder-cursor`, SDK 1.6.0, repository `/mnt/c/Development/Personal Dev/jobfinder`, and a session-scoped API key. The SILAC WSL distribution must remain untouched. In `PersonalDev`, the bridge error no longer occurs. A restricted personal API key returned HTTP 403, `PermissionDeniedError`, and `SDK_ERROR_CODE_ROLE_FORBIDDEN`; a temporary all-permissions personal key successfully authenticated and listed 58 models. The first synthetic attempt requested SDK sandboxing and failed with `BadRequestError` because local SDK sandboxing is not supported in the environment. A separately approved run without SDK sandboxing finished and returned valid JSON using synthetic data only. No career data was sent.

Accepted shape: Resume column on the existing results page; persistent requests; Cursor behind a provider interface after R0; resume data in `data/jobfinder.sqlite3`; JSON canonical, Markdown rendered from it; approved PDF blobs with SHA-256; DOCX on demand; no permanent resume files; explicit approval; read-only master resume; two automatic refinement passes; one worker. `/apply-for-job` stays separate.

The board list still collapses company plus title into `dedupe_key` and then deletes and reinserts every row. Resume identity is the normalized application URL captured when the request is created. `dedupe_key` is only a hint back to the current board row. Discovery is not being redesigned. A posting that merge already dropped is not recoverable as its own requisition.

R5.1 implements the direct xAI provider infrastructure without enabling live execution. The shared provider code lives in `Source/jobfinder/ai/xai_provider.py`; the persistent request lifecycle lives in `Source/jobfinder/ai/provider_execution.py`. The existing deterministic providers remain the only active UI execution path. Requirements and resume pages display production-provider status as disabled until a later explicit live-validation approval. No real API key is created or retrieved during R5.1.

Official xAI documentation reviewed on 2026-12-12 documents the public Responses API at `https://api.x.ai/v1`, Bearer authentication, `POST /v1/responses`, structured output through `text.format` with `json_schema`, `grok-4.7` availability, configurable reasoning, usage fields with cached and reasoning token accounting, and public API pricing dated 2026-12-08. Grok Build Fast pricing is not the public direct API pricing.

R5.1 credential strategy prefers Windows Credential Manager target `jobfinder/xai-api-key` for production use and dependency-injected synthetic credentials for tests. API keys must not be stored in SQLite, source, committed configuration, Markdown, logs, browser responses, job descriptions, resume records, or provider history.

R5.2A adds preparation for live validation only. The helper module `Source/jobfinder/ai/xai_live_validation.py` can check the Windows Credential Manager target locally, run a separately authorized non-inference connectivity check against `GET /v1/api-key` and `GET /v1/models`, and run one separately authorized fictional requirements extraction request. None of those live commands has been executed.

Official R5.2A documentation findings: `https://docs.grok.com/developers/rest-api-reference/inference` lists `https://api.x.ai` with Bearer auth; `https://docs.grok.com/developers/rest-api-reference/inference/models` documents `GET /v1/models`; `https://docs.grok.com/developers/rest-api-reference/inference/other` documents `GET /v1/api-key`; `https://docs.grok.com/developers/rest-api-reference/inference/responses` documents `POST /v1/responses`, `store`, `tools`, and `parallel_tool_calls`; `https://docs.grok.com/developers/advanced-api-usage/regions` documents the US endpoint; `https://docs.grok.com/developers/faq/security` documents 30-day default retention, no training without permission, and team-level ZDR.

The first live synthetic request should use global endpoint `https://api.x.ai/v1`, `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, structured JSON schema, `store=false`, no tools, no web search, no function calling, no parallel tool calls, timeout 120 seconds, one request, and no automatic retries. The previous $0.01 estimate is too low for the maximum configured response; R5.2A recommends a $0.05 human-approved estimate limit. This is an application estimate, not a provider-enforced spending cap.

R5.2A follow-up status: account setup, $5 prepaid API credit balance, Windows Credential Manager setup, local credential retrieval, and live non-inference connectivity validation succeeded. The first live synthetic requirements extraction timed out. No retry was run. The old helper wrote no failure diagnostic for the POST, so no HTTP status, response headers, response body, provider response id, request id header, or usage data is available.

Timeout investigation found a local transport defect: `--timeout-seconds 120` was stored as `request_timeout_seconds`, but the direct HTTPS transport passed `connect_timeout_seconds` to `HTTPSConnection`; live validation sets that value to 10 seconds. The failed run therefore likely used a 10-second socket timeout while waiting for response headers/body. Offline code now records sanitized lifecycle diagnostics and switches the socket to the requested response timeout after request transmission.

The second authorized synthetic requirements extraction reran the same fictional request with `--timeout-seconds 900` and failed locally with `validation_error: Invalid requirement category.` No additional live request has been run.

The structured-validation investigation found no synthetic inference diagnostic record under `Source/data/xai-live-validation/`; only the successful non-inference connectivity record is present. The exact rejected category, requirement text, provider response id, request id header, response body, usage, and actual cost are not recoverable from local artifacts.

Confirmed root cause: the provider-facing requirements schema duplicated the application contract and allowed unconstrained string values for `category`, `priority`, and `review_status`, while the application domain validator later enforced enumerations from `REQUIREMENT_CATEGORIES`, `PRIORITIES`, and `REVIEW_STATUSES`. The schema also failed to require every durable requirement field expected by local validation, including `minimum_years`, `constraints`, `notes`, and `alternatives`.

Offline correction: `Source/jobfinder/job_requirements.py` now owns the provider-facing requirements response schema derived from the same domain constants used by validation. `Source/jobfinder/ai/xai_provider.py` uses that authoritative schema and converts application validation failures into sanitized provider diagnostics with validation path/rule, response status/id when available, usage, and structured payload for synthetic replay. The original live response was not retained; replay tests use reconstructed synthetic fixtures that represent the confirmed mismatch.

Validation after correction: focused provider/requirements tests ran 32 tests, 32 passed. Full regression ran 178 tests, 178 passed.

The third authorized synthetic requirements extraction completed successfully against the global xAI endpoint with `grok-4.7`. It ran for 26,406 ms and wrote `Source/data/xai-live-validation/20261213T041356Z-synthetic-requirements.json`. The artifact records 1,931 input tokens, 3,893 output tokens, 17 requirements, and an application-estimated cost of $0.02722 using pricing version `xai.docs.2026-12-08`.

The success artifact does not retain HTTP status, provider response id, provider request id/header, provider-returned model id, response completion status, cached tokens, reasoning tokens, total tokens, provider-reported cost, lifecycle stages, or the generated requirement objects. Therefore R5.2B can verify live transport, structured validation, no-tool/no-retry behavior, usage capture, cost estimation, and hostile-instruction warning behavior, but it cannot support a requirement-by-requirement semantic review from local artifacts.

R5.2C is not authorized. The proposed scope is to integrate xAI as an explicit production provider option in the existing Requirements workflow, reuse `provider_execution.py` for background lifecycle and duplicate prevention, preserve human review/approval and staleness rules, show sanitized status/usage/cost, keep production disabled by default, and validate with mocked transports only until a separate live production extraction is authorized.

R5.2C offline implementation adds that integration without enabling live production execution. The Requirements page now shows mock extraction and xAI direct provider controls. Mock remains default. xAI controls are disabled unless app-level activation is explicitly configured; credentials alone do not enable requests. When enabled, a matching authorization phrase enqueues a provider execution job for the exact current description version and returns immediately.

Provider execution uses the existing `provider_execution.py` tables in the board/results SQLite database. Jobs track queued/running/completed/failed/cancelled/interrupted states, operation, provider/model, dependencies, model config fingerprint, sanitized errors, usage, estimated cost, result kind, and result id. Duplicate active requests for the same description/config are blocked, but intentional regeneration after a completed job remains possible.

Successful xAI requirements output is validated by the authoritative domain schema and saved into the normal immutable requirements analysis store. It is not auto-approved. Changing the description still makes prior analyses outdated, and candidate matching still requires a current approved analysis.

Diagnostics now retain richer response metadata when available, and successful synthetic validation artifacts retain the complete fictional structured output for semantic review. Cancellation is local only and does not prove provider-side cancellation or charge avoidance.

R5.2C offline validation passed: focused provider/UI tests ran 59 tests, 59 passed; full regression ran 181 tests, 181 passed.

UI-1 application workspace modernization is inserted before R5.2C live acceptance. R5.2C live validation is paused until human visual acceptance of the redesigned UI.

The results UI remains a single local Python/stdlib HTTP process in `Source/jobfinder/results_ui.py`. UI-1 adds reusable server-rendered components: an application shell, local design CSS, sidebar navigation, job header, job tabs, metric cards, filters, pagination, status pills, and shared table/form styling. No React, Tailwind, CDN dependency, separate frontend server, or new API architecture is used.

The root layout defect was the old fixed multi-column results table. It split title, company, source, location, mode, salary, Description, Requirements, Candidate Match, and Resume actions into separate narrow columns, so long titles and controls wrapped into cramped or overlapping cells. The main workspace now consolidates job title, company, and source into a primary column and moves detailed workflows into a per-job detail workspace.

The modernized job detail workspace has Overview, Description, Requirements, Match, Resume, and Application tabs. Existing Description, Requirements, Candidate Match, and Resume workflows keep their current business logic, immutable versions, dependency hashes, human approval gates, and staleness rules. The Application tab is a future-feature placeholder and does not submit applications.

The Requirements tab preserves R5.2C offline behavior: mock extraction remains available by default, xAI live controls stay disabled unless app-level activation is explicitly configured, provider execution is backgrounded through `provider_execution.py`, duplicate active requests are blocked, cancellation is local, cost/usage information is shown when available, generated analyses require human review, and candidate matching still requires current approved requirements.

UI-1 visual verification used an isolated ignored fixture database under `Source/data/ui1-visual` served at `http://localhost:8766/`. Screenshots were captured for the main workspace, filtered results, overview, description, requirements/provider execution, match, resume, and a narrow viewport. Responsive checks at 1280, 1440, 1920, and 900 pixels found no page-level horizontal scrolling in the fixture.

UI-1 is provisionally accepted from screenshots. UI-1.1 refines the existing UI without replacing the app shell, visual design system, local Python server, provider execution infrastructure, or persistence model.

UI-1.1 fixes the dashboard metric issue by counting current persisted records independently of the workflow badge label. The previous implementation counted only the mutually exclusive requirements workflow status, so an active provider execution could hide a current approved requirements analysis from the dashboard. The cards now count saved jobs, current approved requirements, current match reports, and approved resumes independently.

Saved Jobs labels now use `Find New Jobs` and `Apply Filters`. Job titles link to the job workspace; original-posting access remains available. Location/work-mode duplication is suppressed, salary display is more readable, workflow badges use semantic colors, and filters keep search, sorting, pagination, and page size behavior.

The job workspace keeps the shared header as the source of job title/company/context. Description, Requirements, Match, and Resume tabs use task-specific headings instead of repeating the title/company. UI labels convert internal enum values to readable presentation text without changing stored values.

Overview now shows clickable workflow stages and a recommended next action derived from existing description, requirements, match, resume, and application availability. Application remains a blocked future milestone and does not imply automated applications.

Requirements now prioritizes status, Analyze Requirements, provider/model, estimated cost, execution progress, structured review, and approval. Internal provider ids, endpoint/config, hashes, timestamps, and advanced diagnostics are behind Technical Details. Auto-refresh pauses if form input changed so unsaved edits or authorization input are not discarded.

Candidate Match adds an evidence coverage summary for confirmed evidence, partial evidence, confirmation needed, no supporting evidence, and confirmed gaps. It is still deterministic evidence coverage only, not an ATS score or hiring probability.

Resume now renders the derived Markdown as sanitized HTML and keeps canonical JSON under Advanced Editor. R5.3 structured editing and PDF generation remain out of scope.

UI-1.1 validation passed: focused UI/provider tests ran 63 tests, 63 passed; full regression ran 185 tests, 185 passed. Browser visual verification used isolated fictional data and mocked providers on localhost, with desktop checks at 1280, 1440, and 1920 pixels showing no page-level horizontal scrolling or overlapping-column regression.

UI-1 and UI-1.1 are accepted. UI-1.2 implements a professional dark theme while preserving the accepted workspace layout, navigation, server-rendered Python architecture, provider execution infrastructure, local SQLite persistence, approval requirements, dependency fingerprints, and staleness rules.

Theme architecture now uses semantic CSS custom properties in `Source/jobfinder/results_ui.py`. The shared component CSS references tokens for backgrounds, sidebar, surfaces, text, borders, links, buttons, focus indicators, disabled controls, inputs, tables, status badges, warnings, errors, code/technical details, and resume preview. Light and dark themes use the same components; theme-specific colors are not scattered through rendering functions.

Dark is the default theme. The dark palette follows the GitHub/Cursor/VS Code style reference: `#0D1117` application background, `#010409` sidebar, `#161B22` primary surface, `#1C2128` elevated surface, `#21262D` hover surface, `#30363D` border, `#E6EDF3` primary text, `#9DA7B3` secondary text, `#2563EB` primary action, `#58A6FF` links, `#3FB950` success, `#D29922` warning, and `#F85149` error, with tinted badge backgrounds for readability.

The sidebar contains a compact accessible theme selector for Dark, Light, and System. Changes apply immediately without a reload. The selected preference is stored in browser `localStorage` as `jobfinder.theme` and persists across navigation, refreshes, and browser restarts. System mode follows `prefers-color-scheme`. A small bootstrap script in the page head applies the stored/default preference before CSS renders to avoid a visible incorrect-theme flash.

The application uses `color-scheme` for native controls, visible focus outlines, readable disabled controls, and textual status labels in addition to badge color. The resume preview remains a white document surface with dark text in both themes so it continues to represent an employer-facing document preview; PDF generation and the structured resume editor remain deferred.

The AI settings sidebar entry now anchors to a themed provider configuration panel in Saved Jobs. It shows the xAI requirements provider configuration, disabled-by-default activation state, model, endpoint, reasoning effort, output limit, response timeout, request estimate, and technical details without enabling production provider execution.

UI-1.2 validation used isolated fictional data and mocked providers only. Focused UI tests passed 33 tests; focused UI/provider tests passed 66 tests. Browser checks captured dark-mode screenshots for Saved Jobs, Job Overview, Description, Requirements, Candidate Match, Resume, Resume preview, and AI Settings, plus a light-mode regression screenshot. 1280px, 1440px, and 1920px viewport checks showed no page-level horizontal scrolling or overlapping-column regression. Theme switching, persistence, System preference behavior, disabled provider controls, expanded Technical Details, expanded Advanced Editor, warnings, blockers, long titles, and substantial tables were verified in browser.

R5.2C live UI validation uncovered a CLI activation defect: the existing `ResultsApp(xai_requirements_enabled=True)` switch existed, but the supported `python -m jobfinder.cli ui` path did not expose or pass it. The correction adds a process-local `--enable-xai-requirements` flag to the `ui` command and passes it through `cli.py` -> `serve_results_ui()` -> `ResultsApp()`.

Standard startup remains disabled:

```powershell
python -m jobfinder.cli ui
```

Explicit process-local activation:

```powershell
python -m jobfinder.cli ui --enable-xai-requirements
```

Stopping the server and restarting without the flag disables live requirements extraction again. The flag does not persist to the database or any configuration file, does not queue provider jobs, does not call xAI, does not consume credits, does not transmit candidate data, and does not enable live resume generation. It only makes the existing xAI requirements controls available in that running UI process.

The individual per-request authorization phrase remains mandatory:

```text
I authorize one potentially billable xAI requirements extraction request
```

The live requirements provider configuration remains `xai_direct_responses`, `https://api.x.ai/v1`, `grok-4.7`, reasoning `medium`, output limit `4096`, connect timeout `10` seconds, request timeout `900` seconds, maximum attempts `1`, and estimated threshold `$0.05`.

The local agent's working directory is a temporary folder with that operation's payload only. Documented SDK controls are `tools=[]` and a tool deny list. Prompt text is not a sandbox. R0 must observe those controls on this Windows machine before real career data is sent.

Cursor 3.34.8 is installed on Windows. SDK interface inspection confirms `AgentOptions.tools`, `AgentOptions.disallowed_tools`, `LocalAgentOptions.sandbox_options`, `ModelSelection`, and `ModelParameterValue`. Model discovery found `grok-4.7` with `context` (`256k`, `500k`), `reasoning_effort` (`low`, `medium`, `high`, `xhigh`), and `fast` (`false`, `true`). The synthetic config was `grok-4.7`, `context=256k`, `reasoning_effort=high`, `fast=false`. The run reported 10,586 total tokens, 4,574 reasoning tokens, and 68.447 seconds. `agent.get_usage()` returned zero cost and zero tokens, which is inconclusive because the run result reported token usage. The temporary directory was removed. The original `tool_activity_detected=True` flag was broad substring matching over serialized transcript text; it is not proof of tool execution, and detailed transcript evidence was not retained. Offline structured tool-event tests pass. R0-A connectivity is accepted. R0-B functional feasibility is accepted for synthetic testing. R0-C production security is in progress and not accepted. R1 is not authorized.

M1 is still awaiting final review. Closing it does not include bulk approval. Imported rows stay `supported_by_master_resume` and are not generation evidence. Career-wide skills, employer-specific experience, candidate-confirmed rows, and unresolved-scope rows stay distinct.

Email and LinkedIn can be stored in `contact_details` and `profile_links`. The CLI cannot insert or confirm either value today. They must not be invented. Phone is omitted. The header stays empty until those two confirmed rows exist.

R0-C production isolation is organized as R0-C.1 Docker runtime/offline isolation, R0-C.2 trusted builds and synthetic credential handling, R0-C.3A controlled network egress, R0-C.3B containerized Cursor validation, and R0-C.4 final production security and operational acceptance. R0-C.1 and R0-C.2 are accepted. R0-C.3A is accepted for synthetic testing. R0-C.3B HTTPS preparation is accepted. R0-C.3B live non-inference connectivity validation was authorized and executed once. R0-C.3B synthetic inference is not authorized.

R0-C.1 validated the preferred container-provider design with Docker Desktop already installed. Docker Desktop was started for the validation, Docker CLI 28.0.1 and Compose v2.33.1 are available, the current context is `desktop-linux`, and the Linux engine is Docker Desktop 4.39.0 / Engine 28.0.1. Windows-hosted Python can communicate with Docker through subprocess calls to the Windows Docker CLI. `PersonalDev` Docker integration is not needed for this architecture and was not enabled. The SILAC `Ubuntu` WSL distribution was not accessed.

The offline proof of concept lives under `Source/jobfinder/ai/providers/isolated_cursor/` and is not integrated into the UI. It builds a Python 3.12 Linux provider image with `cursor-sdk` 1.6.0, runs as user `10001:10001`, reads JSON from stdin, writes one structured JSON response to stdout, and writes sanitized diagnostics to stderr. It performs deterministic offline operations only; it does not authenticate, discover models, run inference, transmit candidate data, read application databases, or generate resumes.

R0-C.1 Docker controls verified by tests: `--network none`, no host filesystem mounts, no Docker socket mount, no repository/database/master-resume mounts, `--read-only`, tmpfs at `/tmp` and `/run`, `--cap-drop ALL`, `--security-opt no-new-privileges`, non-root user, `--cpus 0.50`, `--memory 128m`, `--pids-limit 64`, and host-enforced subprocess timeouts. Runtime probes observed UID/GID `10001`, zero effective/permitted capabilities, `NoNewPrivs=1`, `Seccomp=2`, denied root writes, allowed `/tmp` writes, no outbound TCP under offline networking, inaccessible synthetic host canaries, and successful SDK import. Docker inspect also showed no bind mounts. The direct PyPI image build failed because the container could not validate PyPI TLS in this environment, so the passing R0-C.1 test image used a host-vendored copy of the already installed pinned SDK. That package trust/build issue remains unresolved for production.

The preferred production provider remains an ephemeral Linux container invoked by Job Finder with JSON over stdin/stdout. The container should receive only the operation payload, avoid host mounts, avoid database/repository/master-resume access, avoid the Docker socket, use resource/time limits, and return structured JSON for application-side validation. Docker default networking is not an outbound restriction; network allowlisting remains unresolved for R0-C.3/R0-C.4. Credentials must not be baked into images or passed on command lines. The current all-permissions key is temporary and not a production credential.

R0-C.2 determined that the direct Docker `pip install cursor-sdk==1.6.0` failure is caused by Norton Web/Mail Shield TLS inspection. Windows trusts the Norton root and host Python can validate the presented PyPI certificate; the Linux container does not trust that root and correctly rejects the chain. No TLS bypass, unverified CA installation, Docker Desktop proxy change, or host trust change was made.

The trusted build path now uses a verified Linux wheelhouse instead of copying packages from an existing Python installation. Wheels are downloaded with host TLS validation, checked against PyPI SHA-256 digests, stored under gitignored `data/r0c2-wheelhouse/`, and installed in Docker with `--no-index --require-hashes`. The tracked lock file is `Source/jobfinder/ai/providers/isolated_cursor/requirements.lock`.

Credential architecture now prefers Windows Credential Manager for production storage and a separate stdin credential envelope for ephemeral container delivery. Synthetic tests verified that stdin delivery does not expose the canary in stdout, stderr, structured responses, timeout reports, Docker config, or image history. A deliberate env-var injection test confirmed Docker inspect exposes environment credentials, so env injection is not preferred. This protects against ordinary application/log/config leakage, not against Docker or host administrators.

R0-C.2 network validation keeps `--network none` as the deny-all baseline. Tests show direct outbound TCP and DNS fail in the provider container. SDK docs support custom HTTP clients and proxies, but no complete Cursor endpoint allowlist was found. The recommended future network architecture is a Docker internal network with a controlled egress gateway/proxy that enforces an allowlist; Docker default bridge networking is not a restriction.

`Seccomp=2` means the provider process is in Linux seccomp filter mode. The exact policy is not identified by `/proc/self/status`, and Docker inspect does not name a custom seccomp profile. Treat this as evidence of an active filter, not proof that the policy is sufficient.

R0-C.3A implements the controlled egress proof of concept with a Docker internal network and a dedicated gateway container. The provider attaches only to the internal network. The gateway attaches to the internal network and a separate egress network, enforces an exact `host:port` allowlist before DNS/connect, denies CONNECT tunneling, and logs sanitized request metadata. Synthetic tests verified allowed gateway traffic, denied non-allowlisted traffic, failed direct bypass attempts, DNS isolation, gateway failure behavior, concurrent requests, and cleanup.

The provider base image is pinned to `python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`. The trusted build remains wheelhouse plus `--require-hashes`; the host-vendored SDK path is only a diagnostic fallback.

Cursor endpoint requirements remain incomplete without a live request. Docs cover API keys, model listing, agent creation/execution, cancellation, usage, and custom HTTP proxy support, but no full endpoint allowlist was found in docs or static SDK inspection. R0-C.3B should discover endpoints with a synthetic credential and fail-closed gateway logging, not with unrestricted bridge networking.

The resume inventory regression was corrected: generated `Jobs Applied/` artifacts are excluded from inventory, and the test now uses a temporary fixture root. Existing generated application records and the master resume were not modified.

R0-C.3B preparation found that denying CONNECT is too restrictive for likely HTTPS proxy compatibility. The gateway now supports CONNECT only for exact allowlisted `host:port` targets, rejects IP-literal targets and unapproved ports, validates resolved addresses before connection, and keeps TLS end-to-end. Synthetic HTTPS tests verified success with a trusted per-request test CA and failure without that CA. This proves the gateway can support narrowly restricted HTTPS tunneling; it does not prove Cursor SDK bridge compatibility.

SDK docs show Python SDK support for custom `httpx` clients and proxy configuration. Static SDK inspection shows the Python bridge subprocess inherits environment variables and the bundled bridge includes Undici proxy and WebSocket primitives. It does not prove the bridge honors `HTTP_PROXY`/`HTTPS_PROXY` for all remote Cursor traffic or reveal complete Cursor/Grok Build endpoint hostnames. The initial runtime endpoint allowlist remains empty/fail-closed until a separately authorized live connectivity test records sanitized denied destinations.

The proposed first live connectivity test is non-inference: trusted provider image, controlled gateway, stdin credential envelope, `Cursor.me()`, `Cursor.models.list()`, selected model configuration availability, sanitized gateway decisions, credential redaction, and cleanup. If a destination is denied, the test stops for review rather than opening unrestricted egress.

The first live connectivity run was executed from Windows PowerShell with the Windows Docker CLI. A WSL attempt failed before any live request because Docker CLI integration is unavailable in the `PersonalDev` distro; no WSL or Docker Desktop setting was changed. The Windows run used the trusted wheelhouse image, stdin credential envelope, internal provider network, controlled gateway, `api2.cursor.sh:443` allowlist, 1 CPU, 512 MB memory, and pids limit 128. The SDK bridge initialized, but the SDK returned `InternalServerError` with code `internal` and status `500` before authentication or model discovery could be verified. The gateway recorded no CONNECT allow/deny decisions, so this run does not prove that the SDK bridge honored the configured proxy environment. Credential redaction passed, and no live containers or networks remained after cleanup. No automatic retry was performed.

R0-C.3B live connectivity is not accepted. A focused offline diagnostic found that the Python SDK launches the vendored bridge with `subprocess.Popen()`, communicates with it over local HTTP Connect RPCs, and copies the provider process environment into the bridge subprocess. The bridge launches successfully under the hardened container with 1 CPU, 512 MB memory, and pids limit 128. Sanitized `/proc/<bridge-pid>/environ` inspection confirmed uppercase and lowercase proxy variables reach the bridge process. The provider can resolve and connect to the gateway, and existing synthetic HTTPS tests prove the gateway can tunnel allowlisted HTTPS. Gateway instrumentation now logs sanitized CONNECT, HTTP, and parse-error decisions.

The most likely failure origin is the local bridge or bridge-to-Cursor networking path, not Docker runtime restrictions or gateway reachability. Static inspection identified `https://api2.cursor.sh` as the normalized API endpoint but did not prove supported `HTTP_PROXY`/`HTTPS_PROXY` handling for bridge-to-Cursor traffic. Because the previous live run produced no gateway decisions before the SDK returned 500, the 500 must not be assumed to be a remote Cursor service response.

The prepared next diagnostic, not executed, is one approval-gated live non-inference run with lowercase and uppercase proxy variables, `NO_PROXY`/`no_proxy` limited to loopback, `CURSOR_SDK_LOG=debug`, stdin credential envelope, the same `api2.cursor.sh:443` allowlist, and pre-write credential redaction of diagnostic artifacts.

The final targeted diagnostic command was authorized and run from Windows PowerShell, but it stopped before build/container/live SDK execution because Docker Desktop's Linux engine pipe was unavailable. Docker client 28.0.1 was present, but the server was not reachable. The trusted image build did not start, no provider or gateway container started, and no `Cursor.me()` or `Cursor.models.list()` call was executed. Credential redaction passed for the sanitized setup-failure artifact. Docker Desktop was not started or reconfigured, and no retry was performed.

After review, Docker Desktop startup and one replacement diagnostic were authorized. Docker readiness succeeded with Docker client/server 28.0.1, `desktop-linux`, and a Linux engine. The trusted provider image built from the verified wheelhouse before the credential prompt. The replacement run used `--bridge-debug`, lowercase and uppercase proxy variables, loopback-only `NO_PROXY`, the `api2.cursor.sh:443` allowlist, the stdin credential envelope, 1 CPU, 512 MB memory, and pids limit 128. The bridge initialized and SDK debug output recorded one Python-to-bridge unary `sdk.v1.SdkCursorService/Me` attempt. The SDK returned `InternalServerError`, code `internal`, status `500`, not retryable, with no request id. `Cursor.models.list()` was not reached. The gateway recorded no CONNECT, HTTP, or parse-error decisions. Credential redaction and cleanup passed.

R0-C.3B live connectivity remains failed and is not accepted. Per the stopping condition, further Cursor SDK integration work in this gateway/proxy design is suspended. Cursor SDK should only be reconsidered if a supported bridge-to-Cursor proxy configuration is documented or provided. The accepted next provider direction is direct model API evaluation, with xAI direct API and `grok-4.7` as the preferred first production provider candidate. OpenAI and Anthropic remain alternatives. Do not create API credentials, purchase credits, or make live provider requests until a later approval.

The architectural stopping condition has now been accepted. Cursor SDK provider integration is suspended. This is not a finding that Cursor SDK is universally defective; it means supported bridge-to-Cursor connectivity through Job Finder's enforced gateway architecture was not demonstrated.

The isolated Cursor implementation remains preserved under `Source/jobfinder/ai/providers/isolated_cursor/`. Reusable pieces include the provider envelope, stdin credential envelope, redaction checks, verified wheelhouse build, container hardening, controlled gateway, synthetic network tests, cleanup handling, and Docker preflight findings. Cursor-specific pieces include `cursor-sdk`, bridge diagnostics, Cursor SDK operations, and Grok model catalog handling.

The roadmap is split into two workstreams. Workstream A is application functionality: M1 final acceptance, R1 job description acquisition and persistence, R2 requirements extraction, R3 evidence matching and gaps, R4 resume generation framework and versions, R6 simulated screening/refinement framework, and R7 approved document generation. It should use deterministic mock providers and synthetic fixtures when model-shaped responses are needed. Workstream B is production AI provider selection and acceptance, now starting with direct API provider evaluation. Production provider acceptance remains mandatory before real candidate data is transmitted externally.

Direct provider assessment currently favors xAI direct API with `grok-4.7` as the first Workstream B evaluation candidate because it preserves continuity with the successful synthetic Grok run, has official structured-output support, a normal HTTPS API endpoint, OpenAI-compatible Python examples, and low estimated cost. OpenAI GPT-6.2 Sol / GPT-6.1 Terra and Anthropic Claude Sonnet 5.5 are fallback evaluation candidates. Existing ChatGPT, Cursor, Claude, or Grok subscriptions must not be assumed to include direct API usage.

Execution isolation is revised for direct API providers: a Windows-hosted direct HTTPS client behind the provider interface is recommended first, because it is not an autonomous agent and should not have filesystem, shell, database, repository, or tool access. It must still use operation-specific payloads, OS credential storage, explicit endpoint allowlisting, TLS verification, timeouts/cancellation, structured response validation, sanitized diagnostics, application-owned persistence, and human approval. Docker remains available for future providers that execute autonomous code or require process isolation.

Current R0-C.3B validation: focused R0-C tests pass with 24 tests after adding the bridge-runtime diagnostic regression, the full regression suite passes with 121 tests, and cleanup checks found no remaining `jobfinder-r0c3a-*`, `jobfinder-r0c3b-*`, or `jobfinder-r0c3b-live-*` containers or networks.

The sequence is R0, then R1 through R7. R1 waits for final M1 acceptance. Former M2 through M7 are those R milestones, not a second plan. M8 through M10 follow R7.

### M1 technical review — 2026-12-11

The M1 technical review refreshed the canonical report at `data/career-profile-review.md` and ran read-only profile inventory and validation commands. The private profile database is `data/jobfinder.sqlite3`.

Profile inventory:

- Identity: PHILLIP LUNDQUIST.
- Headline: Senior Software Engineer — Platform Architecture, Cloud Systems, Identity.
- Employment records: 10.
- Experience records: 95.
- Career-wide skills: 26.
- Imported master-resume records awaiting candidate verification: 71.
- Candidate-confirmed supplemental records: 24.
- Candidate-confirmed unresolved-scope records: 4.
- Rejected records: 0.
- Contact details: 0.
- Profile links: 0.

Validation found zero errors and seven informational overlapping-employment findings. Those overlaps need candidate review but are not technical validation failures: PROPAY/IDENTIFIX, IDENTIFIX/PHARMATECHLABS, PHARMATECHLABS/EPISERVER, WAYPATH CONSULTING/WESTERN & SOUTHERN FINANCIAL GROUP, WESTERN & SOUTHERN FINANCIAL GROUP/DUKE ENERGY, DUKE ENERGY/COLLETTE TRAVEL, and COLLETTE TRAVEL/ASEA.

Technical acceptance and candidate evidence approval are separate decisions. Technical acceptance means the profile architecture, persistence, validation, provenance, confirmation mechanisms, and eligibility rules work. Candidate evidence approval means specific claims are factually accurate and authorized for resume generation. The technical review did not approve any imported evidence and did not modify the master resume or production profile database.

Eligibility findings:

- Candidate-confirmed claims are eligible only for their confirmed scopes.
- Imported `supported_by_master_resume` claims remain ineligible until candidate approval.
- Career-wide claims are not automatically attributed to individual employers.
- Unresolved employer attribution remains unresolved.
- Generated resume artifacts under `Jobs Applied/` are excluded from authoritative resume inventory.
- Employment discrepancies are not silently resolved.

Contact policy remains primary email plus LinkedIn profile and no telephone number. The current profile schema supports contact details and profile links, but the CLI cannot insert or confirm those rows yet. Contact collection should be a small future implementation step, not an expansion of M1 final technical acceptance.

Full regression on 2026-12-11: `python -m unittest discover -s tests` ran 121 tests, 121 passed, 0 failed, and 0 skipped.

R1 readiness: the approved next application task is manual job-description acquisition and persistence keyed by normalized application URL, including provenance, acquisition timestamp, content hash, version history, a results-page Description action, review/edit flow, and automated validation. R1 does not require a production AI provider.

### R1 implementation — job description acquisition and persistence

R1 is implemented in the existing standard-library local HTTP server. It does not add a web framework, JavaScript framework, separate backend service, external network request, model provider, or resume generation path.

Database ownership:

- `data/job-board.sqlite3` remains the board/results database and now also owns R1 job-description records.
- `data/jobfinder.sqlite3` remains the career profile database and is not modified by R1.
- Existing board rows and refresh behavior are preserved.

Schema additions:

- `job_description_meta` stores the R1 schema version.
- `job_description_jobs` stores stable job identity, original and normalized application URL, title, company, current version reference, creation timestamp, and update timestamp.
- `job_description_versions` stores immutable description versions with complete text, acquisition method, source provenance, acquisition timestamp, creation timestamp, version number, and content SHA-256.

Job identity:

- Identity is the SHA-256 of the normalized application URL.
- URL normalization lowercases scheme and host, removes URL fragments and default ports, rejects credentials and non-HTTP(S) URLs, and preserves path and query parameters.
- Query parameters are preserved because they may carry requisition identity. R1 does not redesign discovery deduplication.

Versioning and provenance:

- Manual paste is recorded as `manual_paste`.
- First save creates version 1.
- Changed content creates a new version.
- Identical content does not create a duplicate version.
- Previous versions remain available and the current version is explicitly referenced.
- Content hashing uses SHA-256 over the stored text after newline normalization and outer whitespace trimming. Meaningful multiline formatting is preserved.

UI workflow:

- Results page: select `Add` or `View / Edit` in the Description column.
- Description page: confirm company, title, original application link, acquisition method, last saved timestamp, current version, editable multiline text, save action, cancel/return link, and version history.
- Pasted content is rendered only as escaped plain text. HTML, scripts, and embedded instructions are not executed.

Security controls:

- The server remains local-only by default at `127.0.0.1`.
- SQL writes use parameterized queries and transactions.
- State-changing forms use a local form token.
- Request size and empty descriptions are rejected.
- Invalid application URLs are rejected.
- Browser responses do not expose stack traces or database internals for write failures.

Known R1 limitations:

- Manual paste does not prove the pasted description is complete or current.
- If a job has no valid application URL, R1 cannot create a stable identity and the UI shows an invalid URL state.
- Existing discovery dedupe still uses company plus title for board rows; R1 prevents description reassignment by using normalized application URL, but it does not recover requisitions already collapsed before R1.
- Automated retrieval, requirements extraction, matching, resume generation, and provider calls are R2+ work and remain unauthorized.

### R2 implementation — structured requirements extraction and review

R2 is implemented in the existing local results UI and the board/results SQLite database. It does not add a web framework, external service, model provider, network access, or career profile mutation.

Provider-neutral contract:

- Request fields include request id, operation type, schema version, stable job identity, exact job description version id, description content hash, title, company, description text, and timeout.
- Response fields include request id, schema version, provider id, optional model id, structured requirements, warnings, errors, duration, and usage units.
- Providers do not access SQLite. The application owns persistence, validation, review, approval, and business rules.

Structured schema:

- Requirement categories cover programming languages, frameworks/libraries, data technologies, cloud, infrastructure/DevOps, architecture/design, testing/quality, security, AI/ML, tools, professional experience, leadership, education, certifications, domain knowledge, responsibilities, employment constraints, and other.
- Priority values are `required`, `preferred`, `responsibility`, `informational`, and `unclear`.
- Each requirement stores a stable id, name, original wording, normalized representation, category, priority, source excerpt, optional minimum years, constraints, alternatives, notes, and review status.
- Alternatives are represented as explicit alternative groups, for example `React | Angular`. This avoids treating `React or Angular` as requiring both.
- General professional experience is represented separately from technology-specific experience.

Source evidence and validation:

- Every requirement must cite a supporting excerpt from the exact saved job description version.
- Numeric experience requirements are accepted only when the excerpt contains explicit year evidence.
- Unsupported excerpts, invalid categories, invalid priorities, invalid review statuses, and invalid experience years are rejected before approval.
- Source-excerpt validation proves only that text exists in the description, not that the interpretation is semantically correct. Human review remains required.

Mock provider:

- The deterministic mock provider is offline, reproducible, fixture-oriented, and clearly identified as non-production analysis.
- It supports successful synthetic output plus invalid schema, unsupported evidence, ambiguity, failure, and timeout fixtures.
- It is not represented as equivalent to a production reasoning model and is intentionally limited for arbitrary real job descriptions.

Persistence and review:

- `job_requirement_meta` records the R2 schema version.
- `job_requirement_analyses` records immutable analysis versions with description version dependency, provider id, model id, structured requirements, warnings, errors, review status, approval status, approval timestamp, content hash, and creation timestamp.
- Human edits save a new unapproved analysis version and preserve the original extracted analysis.
- Approval applies only to the exact analysis version and exact current description version.
- If the job description changes, previous analyses remain inspectable but become outdated relative to the current description.

UI workflow:

- Use Requirements `Analyze` to run deterministic mock extraction for the current description.
- Use Requirements `Review` to inspect requirements, source excerpts, categories, priorities, years, alternatives, constraints, and notes.
- A reviewer can correct fields, remove requirements, add a missing requirement with source evidence, save a revised analysis, and approve a specific analysis version.
- R2 stops before candidate matching. Approved requirements are prerequisites for future R3 matching but are not fit scores.

### R3 implementation — candidate evidence matching and gap analysis

R3 compares a current approved requirements analysis against existing career profile evidence. It writes match reports to the board/results database and does not modify the career profile, approve evidence, generate resumes, or call AI providers.

Matching prerequisites:

- Stable job identity.
- Exact job description version and content hash.
- Exact approved requirements analysis and content hash.
- Candidate evidence dependency fingerprint.
- Matching engine version `r3.matching.v1`.
- Matching configuration version `r3.technology-normalization.v1`.

Evidence eligibility:

- Candidate-confirmed eligible evidence can support confirmed matches.
- Imported or pending evidence can appear as potential support requiring confirmation but does not count as confirmed coverage.
- Rejected evidence cannot support a match.
- Career-wide evidence is not silently attributed to an employer.
- Unresolved-scope evidence remains confirmation-needed when attribution matters.

Match statuses:

- `confirmed_match`: eligible candidate-confirmed evidence supports the requirement.
- `partial_match`: some components or duration evidence are supported, but not enough for a full match.
- `confirmation_needed`: potential evidence exists but requires candidate confirmation or attribution.
- `no_supporting_evidence`: no matching profile evidence was found.
- `confirmed_gap`: only rejected or explicit negative evidence matches.
- `unclear_insufficient_information`: the profile does not contain enough confirmed information to evaluate a constraint.
- `not_applicable`: reserved for reviewed requirements explicitly marked not applicable.

Technology normalization is conservative and alias-based only. Supported aliases include C#/C Sharp, .NET/dotnet, JavaScript/JS, TypeScript/TS, SQL Server/Microsoft SQL Server/MSSQL, AWS/Amazon Web Services, Azure/Microsoft Azure, Docker, Kubernetes/K8s, Python, SQL, React, React Native, Angular, and AngularJS. Related but non-equivalent technologies remain distinct.

Coverage metrics are reported separately for required, preferred, responsibility, and employment-constraint buckets. Percentages use evaluated requirements in each bucket as the denominator. They are not ATS scores, screening predictions, or hiring probabilities.

R3 persists immutable historical reports in `candidate_match_meta` and `candidate_match_reports`. A report becomes outdated when the current description, approved requirements analysis, relevant evidence fingerprint, engine version, or config version changes.

### R4 implementation — integrity-gated resume generation and version management

R4 creates versioned tailored resumes from current accepted dependencies. It uses deterministic mock generation only and does not call production AI providers.

Generation prerequisites are the current job description version/hash, current approved requirements analysis/hash, current candidate match report/hash, candidate evidence dependency fingerprint, generation schema version `r4.resume.v1`, generation config version `r4.mock-generation.v1`, and integrity validation version `r4.integrity.v1`.

The generation payload is bounded to reviewed requirements, current match results, eligible candidate evidence, evidence ids, confirmed scope, employment inventory, policies, and required schema. Providers receive data and return structured data. No database, filesystem, shell, browser, MCP, credentials, or unrelated candidate records are exposed.

Structured resume JSON is authoritative. Browser preview and Markdown are derived. Resume versions are stored in `tailored_resume_meta` and `tailored_resume_versions`; no per-job Markdown, PDF, or DOCX files are created.

Integrity validation checks schema fields, dependency references, evidence ids, evidence eligibility, employer attribution, employment inventory preservation, employer names, dates, titles, contact policy, unsupported numeric claims, and application-readiness blockers. Deterministic validation catches reference and policy violations but does not prove complete semantic factual accuracy.

Approval is explicit and tied to an exact version/content hash. Versions with blocking integrity errors cannot be approved. Mock-generated resumes remain ineligible for actual application submission and are not application-ready while contact, production provider, and export prerequisites remain unresolved.

R4 does not implement production AI generation, screening, refinement, PDF/DOCX export, contact management, candidate evidence approval, or application submission.

## Executive summary

Job Finder is a local Python 3.11 command-line tool that discovers remote software-development jobs, normalizes them, filters them against a markdown skill and exclusion profile, ranks them by keyword overlap, and stores the results as JSON. A separate, older command fetches the public Remotive API into SQLite and applies CLI keyword filters.

A localhost results page lists board jobs from `data/job-board.sqlite3` and can rerun the no-auth board scan. There is no account system, no scheduler, and no LLM integration. The Milestone 7 review UI is not built. Discovery still reads the hand-written markdown as keyword lists. Milestone 1 also imports that same file into a private structured career profile. It does not generate resumes, track applications, or keep job-description text after a scan. The proposed resume generator is described under Current status above and is not built.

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
- `python -m jobfinder.cli ui` serves the local results page. There is no `__main__.py` package module, scheduler, production Docker deployment, or CI workflow. The only Dockerfile is the R0-C.1 offline provider proof of concept under `Source/jobfinder/ai/providers/isolated_cursor/`.

Configuration and environment:

- Python `>=3.11` (`Source/pyproject.toml`). The audit machine has Python 3.11.0.
- Runtime dependencies: none. HTTP uses `urllib.request`. HTML parsing uses `html.parser`. Persistence uses `sqlite3` and JSON.
- No `.env`, settings file, API key, or environment-variable configuration.
- Paths are argparse flags or defaults derived from the source file location (`parents[2]` is the repository root).
- Root `.gitignore` added in Milestone 0. It ignores `data/`, `*.sqlite3` and related SQLite sidecars, `.env` files, virtual environments, and Python caches. `!.env.example` remains available for a future example file.
- Tracked `__pycache__` files under `Source/` are still in the Git index. New untracked bytecode matches the ignore rule. Milestone 0 did not remove the tracked bytecode.
- No virtual environment directory is present under `Source/`.
- `data/` exists and is gitignored. It contains `jobfinder.sqlite3` (career profile) and `job-board.sqlite3` (results-page jobs). No generated resume or credential file is stored there.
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

Job Finder is one local process. The results page is served by that process on localhost. There is no separate frontend, backend service, or deployed environment.

| Area | What exists |
| --- | --- |
| Language | Python 3.11+. Package version 0.1.0. |
| UI | CLI, plus `python -m jobfinder.cli ui` at `http://127.0.0.1:8765/`. That page lists `data/job-board.sqlite3` and refreshes it with the no-auth scan. The Milestone 7 review UI is not built. |
| HTTP | `urllib.request` GET of public pages and the Remotive JSON API. |
| Persistence | SQLite for `fetch`, the career profile, and the results-page job list. JSON files remain for discovery stages 1 through 4. |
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
