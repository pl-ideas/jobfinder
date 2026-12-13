# JobFinder Progress

## Current phase

Milestone 0 is accepted. Milestone 1 technical architecture is accepted. Candidate evidence approval remains separate and incomplete; imported records, candidate-confirmed supplements, unresolved-scope restrictions, dates, titles, provenance, and eligibility rules remain unchanged. R1 job description acquisition and persistence is accepted. R1.1 automated job description acquisition is implemented offline and pauses R5.2C live validation until human review. R2 structured job requirements extraction and review is accepted. R3 candidate evidence matching and gap analysis is accepted. R4 integrity-gated resume generation and version management is accepted. R5.1 direct xAI API provider implementation and offline validation is accepted as offline provider infrastructure. R5.2A live xAI provider preparation is accepted for setup/connectivity. R5.2B is accepted for technical provider integration; semantic quality remains outstanding because the success diagnostic did not retain the structured requirements. R5.2C offline implementation is authorized and implemented; live production activation and additional live inference are not authorized. UI-1, UI-1.1, and UI-1.2 are accepted. R5.3 through R5.6, R6, and R7 are not authorized. Do not bulk-approve the real profile to close it.

Section 21 of `Documentation/JOB-FINDER-ARCHITECTURE-PROPOSAL.md` is the resume-intelligence plan. It was approved on 2026-12-11, including the R0–R7 sequence. R0 produced one successful no-SDK-sandbox synthetic run in `PersonalDev`, then R0-C evaluated Windows-hosted Docker isolation, trusted builds, credential handling, controlled egress, HTTPS CONNECT support, and live SDK connectivity. R0-A connectivity is accepted. R0-B functional feasibility is accepted for synthetic testing. R0-C.1 Docker runtime and offline container isolation is accepted. R0-C.2 trusted builds and synthetic credential handling is accepted. R0-C.3A controlled network egress is accepted for synthetic testing. R0-C.3B HTTPS preparation is accepted. R0-C.3B live Cursor SDK connectivity failed and is not accepted. R0-C.3B synthetic containerized inference is not authorized. R0-C.4 Cursor SDK production acceptance and Cursor SDK provider integration are suspended. R1 has not started and may proceed after M1 final acceptance using mock providers; production provider work is now separate Workstream B. No schema, resume, or profile change was made. The SILAC WSL distribution remains untouched.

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
| M1 | Structured career profile and verification | Technical architecture accepted. Candidate evidence approval remains separate and incomplete. No bulk approval. |
| R0 | Cursor SDK feasibility with synthetic data | R0-A through R0-C.3A accepted as scoped above. R0-C.3B HTTPS preparation accepted. Live Cursor SDK connectivity failed and is not accepted. R0-C.4 Cursor SDK production acceptance is suspended. Cursor SDK provider integration is suspended. |
| R1 | Persistent generation requests and job descriptions. Formerly the storage half of M2, on the existing results page. | Accepted. Immutable job-description persistence, review, editing, versioning, automatic acquisition attempts, and manual fallback. Does not require a production AI provider. |
| R1.1 | Automated job description acquisition. | Implemented offline. Explicit Retrieve/Refresh actions use public acquisition strategies, review-before-save, acquisition provenance, and manual fallback. No live validation run yet. |
| R2 | Requirement extraction and human acceptance. Formerly the rest of M2. | Accepted. Deterministic mock extraction only; no live provider. |
| R3 | Candidate alignment and gap analysis. Formerly M3. | Accepted. Deterministic matching against existing profile evidence only. |
| R4 | Integrity-gated generation and versioning on the fake client. Formerly M4. | Accepted. Deterministic mock generation only; no live provider, screening, refinement, PDF, or DOCX. |
| R5.1 | Direct xAI API provider implementation and offline validation. | Accepted as offline provider infrastructure. Cursor SDK remains suspended. |
| R5.2A | Live xAI provider preparation, credential setup, and non-inference connectivity. | Accepted for setup/connectivity. |
| R5.2B | Live synthetic provider acceptance. | Accepted for technical provider integration. Semantic quality remains outstanding. Further live inference needs explicit approval. |
| R5.2C | Offline UI integration for live requirements extraction. | Implemented offline. Live production activation and billable requests are not authorized. |
| UI-1 | Application workspace modernization before R5.2C live acceptance. | Implemented locally with isolated fixture visual verification. Awaiting human visual acceptance. |
| R5.3+ | Production resume work and later milestones. | Not authorized. |
| R6 | Simulated evaluation and two-pass refinement. Formerly M5. | Not authorized. |
| R7 | Approved PDF blob and retrieval. DOCX on demand. Formerly M6. The review page grows from R1 through R7, so there is no separate M7. | Not authorized |
| M8 | Read-only description import. Does not change discovery dedupe. | Not started |
| M9 | Application record pointing at an approved version. `/apply-for-job` stays separate until that contract exists. | Not started |
| M10 | Application outcome analysis | Not started |

R0 through R4 are the resume-intelligence MVP, plus M0 and M1. R5 through R7, then M8 through M10, are the accepted direction after that. The old M2 through M7 names are not a second plan.

## R1.1 automated job description acquisition

R1.1 adds automatic acquisition as the primary attempted path while keeping manual entry as the fallback. The Description workspace now offers explicit `Retrieve Job Description` and `Refresh Description` actions. Retrieved content is shown for review and must be saved before requirements extraction can use it, so page loads do not repeatedly fetch public pages and refresh does not silently overwrite manual corrections.

Readiness correction: opening an unsaved job workspace now starts one bounded background acquisition attempt. The page shows in-progress state without blocking navigation. In-memory duplicate protection prevents concurrent attempts, and persisted acquisition attempts prevent failed or completed attempts from repeating on every page load. Existing saved or manually corrected descriptions are never overwritten by automatic acquisition.

The acquisition service uses ordered offline-testable strategies: future stored discovery descriptions when complete text exists, Schema.org `JobPosting` JSON-LD, selected public ATS endpoints for Greenhouse and Lever, generic public HTML extraction, then manual fallback. Current board discovery still does not persist full descriptions, and partial snippets are not represented as complete job descriptions.

Persistence is additive in `data/job-board.sqlite3`: immutable `job_description_versions` remain the canonical saved descriptions, and `job_description_acquisition_attempts` records method, original URL, final URL, status, completeness, content hash, source label, warnings, diagnostics, and timestamp.

Security readiness review corrected transport gaps before live validation. Safeguards include public http/https URL validation, credential rejection, localhost/private/link-local/multicast/reserved/unspecified/multicast IP blocking for literals and resolved hostnames, IPv4 and IPv6 validation, disallowed nonstandard ports, pre-request redirect target validation, bounded redirects, connection to the validated resolved address, TLS verification with default SSL context, request timeout, response size enforcement while reading, content-type allowlist, escaped display, no cookies, no candidate-data transmission, and no paid AI use for acquisition.

Read-only Acuity live-target inspection found one local record: `Acuity, Inc.` / `Software Engineer`, source `Built In`, `job_url = https://builtin.com/job/software-engineer/13213682`, `application_url = https://builtin.com/job/software-engineer/13213682?handler=ApplyRedirect`, and no existing saved description. The architecture can attempt the posting URL first without changing the canonical application URL.

Live Acuity visual acceptance found two review issues. The primary status line now uses review-draft provenance instead of showing `Manual Paste` for acquired drafts. Unmodified acquired draft saves preserve provider provenance; edited acquired draft saves are recorded as `manual_correction` without rewriting the acquisition attempt. Retrieved descriptions now show a sanitized formatted preview by default, with headings, paragraphs, and bullet lists preserved from canonical plain text. `Edit Description` opens a larger resizable canonical editor while keeping Save Description, Cancel, and manual fallback behavior.

Validation used offline fixtures and mocked transports only: focused acquisition/UI tests ran 61 tests, 61 passed; focused description-review tests ran 63 tests, 63 passed; full regression ran 211 tests, 211 passed. Browser screenshots covered in-progress acquisition, retrieved description awaiting review, saved description, failed acquisition with manual fallback, expanded Technical Details, formatted preview, and edit-description states. Live board/ATS verification remains a separate authorization checkpoint.

R0-C production isolation is now organized into R0-C.1 Docker runtime/offline isolation, R0-C.2 trusted builds and synthetic credential handling, R0-C.3A controlled network egress, R0-C.3B containerized Cursor validation, and R0-C.4 final production security and operational acceptance. R0-C.1 used the existing Docker Desktop installation without changing Docker settings. Docker Desktop was started, Docker CLI 28.0.1 and Compose v2.33.1 were verified, the `desktop-linux` context reached Docker Desktop 4.39.0 / Engine 28.0.1, and Windows-hosted Python successfully invoked Docker through subprocess. `PersonalDev` Docker integration remains unnecessary and was not enabled.

R0-C.1 added an offline provider proof of concept under `Source/jobfinder/ai/providers/isolated_cursor/` and tests under `Source/tests/test_r0c1_isolated_cursor_provider.py`. The provider container uses Python 3.12 and `cursor-sdk` 1.6.0, runs as UID/GID `10001`, reads JSON through stdin, writes structured JSON through stdout, and writes sanitized diagnostics through stderr. Offline tests verified no host mounts, no Docker socket, no repository/database/master-resume mounts, `--network none`, read-only root, writable tmpfs for `/tmp` and `/run`, `--cap-drop ALL`, `no-new-privileges`, CPU/memory/process limits, timeout cancellation, cleanup after success/failure/timeout, malformed JSON handling, and concurrent request isolation. Runtime probes observed zero effective/permitted capabilities and `Seccomp=2`.

R0-C.2 found the PyPI TLS failure root cause: Norton Web/Mail Shield TLS inspection presents a `pypi.org` certificate chained to the Norton root. Windows trusts that root, but the Linux container does not, so direct container pip install correctly fails certificate validation. No TLS bypass, unverified CA installation, Docker Desktop proxy change, or host trust change was made.

R0-C.2 added a trusted wheelhouse build path. The provider now has a tracked `requirements.lock` with hashes for `cursor-sdk==1.6.0` and its pinned dependencies. Wheels are downloaded through a host TLS-validated path, checked against PyPI SHA-256 digests, stored under ignored `data/r0c2-wheelhouse/`, and installed into Docker with `--no-index --require-hashes`. The previous host-vendored SDK copy remains a diagnostic fallback only, not a production build strategy.

R0-C.2 also added a stdin credential envelope and synthetic redaction tests. The recommended production storage mechanism is Windows Credential Manager, with a DPAPI-backed file as a secondary option if needed. Runtime env-var injection is not preferred because a synthetic test confirmed Docker inspect exposes it. Stdin-envelope delivery kept the synthetic secret out of stdout, stderr, structured responses, timeout reports, Docker config, image history, and contiguous repository text.

R0-C.2 network validation keeps `--network none` as the deny-all baseline and verified both outbound TCP and DNS fail in the provider container. Public SDK docs support custom HTTP clients and proxies but do not provide a complete endpoint allowlist. R0-C.3/R0-C.4 should evaluate a Docker internal network with a controlled egress gateway/proxy rather than Docker default bridge networking.

R0-C.2 clarified seccomp: `Seccomp=2` means kernel filter mode is active, but it does not identify the policy. The exact policy remains an R0-C.4 acceptance item.

R0-C.3A pinned the provider base image to `python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64`, preserved the hashed wheelhouse build, and added a controlled network egress proof of concept. The provider attaches only to a Docker internal network. A gateway container attaches to the internal and egress networks, enforces an exact destination allowlist, and runs without host mounts, Docker socket, privilege, or extra capabilities. R0-C.3A is accepted for synthetic testing.

R0-C.3A synthetic validation passed: allowed gateway traffic succeeded, non-allowlisted gateway traffic was denied, direct provider connections to egress-side containers failed, provider DNS did not resolve egress-side services, gateway failure failed closed, concurrent provider requests did not interfere, and checkpoint-created containers/networks were removed. Focused R0-C.3A tests passed.

The resume inventory regression was corrected by excluding generated `Jobs Applied/` artifacts and changing the test to use fixture roots. Existing generated application files and `Documentation/current-resume.md` were not modified.

The earlier proposal milestone that would change discovery ranking inputs is withdrawn. Discovery ranking stays on the current markdown keyword behavior. `duplicate_key` stays company plus title for the board list. Resume identity is the normalized application URL.

R0-C.3B preparation and HTTPS compatibility validation are accepted. Live non-inference connectivity validation was authorized and executed once from Windows PowerShell with manual stdin-envelope credential entry. No inference request, agent prompt, potentially billable model call, real credential storage, real candidate transmission, production database access, or resume generation was performed.

R0-C.3B found that denying CONNECT is incompatible with ordinary HTTPS proxying if the SDK bridge must use an HTTP proxy for HTTPS traffic. The egress gateway now supports CONNECT only for exact allowlisted `host:port` targets, rejects IP-literal targets and unapproved ports, validates resolved addresses before connection, and keeps TLS certificate validation end-to-end. Synthetic private Docker-network destinations are allowed only under `R0C3A_ALLOW_PRIVATE_TARGETS=1` for tests.

SDK documentation shows Python SDK support for custom `httpx` clients and proxy configuration. Static SDK inspection shows the local bridge subprocess inherits environment variables and includes Undici proxy/WebSocket primitives and streaming Connect RPCs. It does not prove every bridge remote request honors `HTTP_PROXY`/`HTTPS_PROXY`, and no complete Cursor endpoint allowlist was found. Runtime endpoint allowlisting therefore remains fail-closed until a separately authorized live connectivity test records sanitized denied destinations.

R0-C.3B HTTPS validation passed: approved synthetic HTTPS CONNECT succeeded with a per-request trusted test CA; the same target failed under default trust; denied host, alternate port, IP-literal bypass, direct provider connection, and gateway-down scenarios failed closed; concurrent HTTPS probes did not interfere; synthetic credential canaries did not appear in stdout, stderr, or structured responses; and no `jobfinder-r0c3b-*` containers or networks remained after cleanup.

R0-C.3B regression validation passed: focused R0-C tests ran 23 tests, 23 passed; the full regression suite ran 120 tests, 120 passed. Cleanup checks found no remaining `jobfinder-r0c3a-*`, `jobfinder-r0c3b-*`, or `jobfinder-r0c3b-live-*` containers or networks. The legacy R0-C.1 test setup now prefers the verified wheelhouse build when available and uses the host-vendored SDK path only as a diagnostic fallback.

The proposed authenticated connectivity test is prepared but not executed: build the trusted provider image, start the internal and egress networks plus the gateway with reviewed allowlist entries, inject the real credential only through the stdin envelope, run non-inference `Cursor.me()` and `Cursor.models.list()`, check selected model availability, capture sanitized gateway decisions and redaction evidence, and fail closed on any denied destination for review.

R0-C.3B live connectivity result:

- Execution host: Windows PowerShell using Windows-hosted Docker Desktop. Attempts from the `PersonalDev` WSL distro failed before any live request because Docker CLI integration is unavailable there; no WSL or Docker Desktop setting was changed.
- Operation: `live.cursor_connectivity_check`, limited to `Cursor.me()` and `Cursor.models.list()`.
- Allowlist: `api2.cursor.sh:443`, statically identified in the SDK bridge bundle as the normalized API endpoint. No wildcard or arbitrary outbound access was used.
- Result: failed closed. The SDK bridge initialized, but the SDK returned `InternalServerError` with code `internal` and status `500` during the connectivity phase.
- Authentication result: not verified successful.
- Model discovery result: not verified successful.
- Required model configuration availability: not verified.
- Gateway observations: the gateway started with one allowlisted target and recorded no CONNECT allow/deny decisions. This means the run did not provide evidence that the SDK bridge honored the configured `HTTP_PROXY`/`HTTPS_PROXY` environment variables before failing.
- Resource usage reported by the provider: 2.435 seconds inside the provider operation, 37,852 KB max RSS, 0.578 user CPU seconds, and 0.1 system CPU seconds.
- Effective provider security: non-root `10001:10001`, read-only root filesystem, tmpfs `/tmp` and `/run`, dropped capabilities, `no-new-privileges`, internal Docker network, 1 CPU, 512 MB memory, pids limit 128, no API key environment variable, and proxy environment present.
- Credential redaction: sanitized artifacts checked 8 locations and did not contain the credential.
- Cleanup: provider cleanup verified; no `jobfinder-r0c3b-live-*` containers or networks remained.
- No automatic retry was performed.

Live connectivity blocker:

The bridge reached SDK initialization but did not complete `Cursor.me()` or `Cursor.models.list()`. Because the gateway saw no CONNECT decisions, the current evidence is insufficient to prove gateway compatibility or SDK proxy compliance. The next diagnostic decision needs review before any further live run. Options include adding more sanitized bridge stderr capture, checking documented bridge proxy configuration, or running an explicitly approved diagnostic with the same allowlist and additional non-sensitive diagnostics. Do not weaken isolation, bypass the gateway, disable TLS verification, or add endpoints automatically.

## R0-C.3B focused bridge diagnostic

R0-C.3B live connectivity is not accepted. One focused offline diagnostic cycle was completed without another live Cursor request and without inference.

Current acceptance status:

- R0-A: Accepted.
- R0-B: Accepted for synthetic testing.
- R0-C.1: Accepted.
- R0-C.2: Accepted.
- R0-C.3A: Accepted for synthetic network isolation.
- R0-C.3B HTTPS preparation: Accepted.
- R0-C.3B live connectivity: Failed to establish connectivity.
- R0-C.3B synthetic inference: Not authorized.
- R0-C.4: Pending.
- R1: Not authorized.

Static SDK findings:

- The Python SDK starts the bridge with `Bridge.launch()`, resolving the vendored `cursor-sdk-bridge` binary and launching it with `subprocess.Popen()`.
- The bridge writes a discovery line to stderr. Python reads that discovery line, then communicates with the bridge over local HTTP Connect RPCs.
- `_bridge_subprocess_env()` copies the provider process environment into the bridge subprocess and adds SDK language/version markers.
- Python-side custom `httpx` clients apply to Python-to-bridge communication. Static inspection did not find a documented supported mechanism proving that this Python custom client controls bridge-to-Cursor networking.
- The bridge bundle statically identifies `https://api2.cursor.sh` as the normalized API endpoint and maps `https://api.cursor.com` to it.
- The SDK has `CURSOR_SDK_LOG=debug|info` support for SDK logging, but bridge stderr can contain implementation diagnostics. It must be captured only with redaction and only for approved diagnostic runs.
- Static inspection did not find conclusive `HTTP_PROXY`/`HTTPS_PROXY` handling in the bundled bridge code. Absence from string search is not formal proof, but it is consistent with the live run's lack of gateway traffic.

Offline bridge-runtime diagnostic results:

- The hardened provider can resolve and open TCP to the gateway on the internal Docker network.
- Uppercase and lowercase proxy variables, `NO_PROXY`/`no_proxy`, and `CURSOR_SDK_LOG` reach the provider process.
- The same relevant proxy variables reach the bridge subprocess environment; this was verified by reading sanitized selected variables from `/proc/<bridge-pid>/environ` inside the container.
- The bridge launches successfully under the accepted restrictions with 1 CPU, 512 MB memory, and pids limit 128.
- The bridge endpoint is local HTTP, and the endpoint host is loopback/local. `NO_PROXY=127.0.0.1,localhost` is therefore required so Python-to-bridge traffic does not go through the egress gateway.
- Runtime path checks show `/tmp` and `HOME=/tmp` are writable, `/` remains read-only, and no additional writable runtime directory was demonstrated as required.
- The offline diagnostic does not authenticate and does not prove remote Cursor compatibility.

Gateway instrumentation findings:

- CONNECT decisions now log sanitized `host` and `port`.
- Plain HTTP proxy requests log sanitized requested host/port and allow/deny decisions.
- HTTP parse errors now emit a sanitized `http_parse_error` decision.
- Gateway logs are collected before cleanup in the live runner.
- Gateway startup readiness is visible through `gateway_ready`.
- A TCP connection that opens and closes before an HTTP request line may still produce no target decision; this is an instrumentation limitation, not proof no TCP attempt occurred. The previous live run produced no CONNECT decisions and no parse errors.

Most likely root cause:

The most likely root cause is in the local SDK bridge or its bridge-to-Cursor networking path, not the provider gateway or container runtime. Evidence: the bridge launches under the hardened container, proxy variables reach the bridge process, the gateway is reachable and instrumented, synthetic HTTPS through the gateway works, and the prior live run produced no gateway CONNECT decisions before the SDK returned `InternalServerError` 500. This suggests the bridge either does not honor the configured proxy environment for remote Cursor calls, requires a different supported proxy configuration, or generated the 500 locally before attempting an observable proxy request. Do not treat the 500 as proven remote Cursor service behavior.

Proposed supported correction for one approval-gated live diagnostic:

- Add lowercase `http_proxy`, `https_proxy`, and `no_proxy` in addition to uppercase proxy variables.
- Keep `NO_PROXY`/`no_proxy` limited to `127.0.0.1,localhost` for Python-to-bridge communication.
- Enable `CURSOR_SDK_LOG=debug` only for the approved diagnostic run.
- Capture provider stderr and gateway logs with pre-write credential redaction.
- Preserve allowlist `api2.cursor.sh:443`, stdin credential envelope, 1 CPU, 512 MB memory, pids limit 128, read-only root, tmpfs `/tmp` and `/run`, dropped capabilities, `no-new-privileges`, internal provider network, controlled gateway, and cleanup.

Exact proposed diagnostic command, not executed:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.providers.isolated_cursor.live_connectivity_runner --bridge-debug
```

Expected observable result:

- If lowercase proxy configuration is sufficient, the gateway should record CONNECT decisions for `api2.cursor.sh:443` and `Cursor.me()` / `Cursor.models.list()` should either succeed or fail with a remote/auth error that is distinguishable from local bridge failure.
- If the bridge still ignores proxy configuration or fails locally, there should again be no CONNECT decisions; sanitized SDK debug output may identify the local component or unsupported proxy path.

Failure criteria:

- Credential appears in any artifact.
- Any destination other than reviewed `api2.cursor.sh:443` is attempted.
- Gateway logs remain empty and SDK debug output does not identify a supported proxy path.
- TLS, resource, seccomp, filesystem, or authorization errors occur.

Final targeted diagnostic attempt:

- Command authorized: `python -m jobfinder.ai.providers.isolated_cursor.live_connectivity_runner --bridge-debug`.
- Execution host: Windows PowerShell.
- Result: setup failure before provider container execution. Docker Desktop's Linux engine pipe was unavailable: `open //./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified`.
- Docker status check confirmed Docker client 28.0.1 was present but no server version was available.
- Trusted image build did not start, the provider container did not start, the gateway did not start, and no live `Cursor.me()` or `Cursor.models.list()` request was executed.
- Credential redaction check passed for the sanitized setup-failure artifact.
- No automatic retry was performed and Docker Desktop was not started or reconfigured.
- The previous SDK bridge/proxy blocker remains unresolved; this final attempt produced no new SDK or gateway traffic evidence.

Replacement targeted diagnostic after Docker readiness:

- Docker Desktop was started without changing Docker settings or WSL integration.
- Readiness checks passed: Docker client/server 28.0.1, `desktop-linux` context, Linux engine, and `docker info`.
- The trusted provider image built successfully from the verified wheelhouse before credentials were requested.
- Command executed from Windows PowerShell: `python -m jobfinder.ai.providers.isolated_cursor.live_connectivity_runner --bridge-debug`.
- Allowlist: `api2.cursor.sh:443`.
- SDK operations attempted: `Cursor.me()` began; `Cursor.models.list()` was not reached because `Cursor.me()` failed.
- Result: failed. The bridge initialized, Python-to-bridge communication started, and SDK debug output recorded one unary `sdk.v1.SdkCursorService/Me` attempt.
- Error: `InternalServerError`, code `internal`, status `500`, not retryable, no request id present.
- Gateway evidence: gateway started with one allowlisted target but recorded no CONNECT decisions, no HTTP decisions, and no parse-error decisions.
- Authentication: not successful.
- Model discovery: not executed successfully.
- Required model configuration availability: not verified.
- Resource usage: provider operation duration 2.386 seconds, max RSS 38,156 KB, user CPU 0.562 seconds, system CPU 0.038 seconds.
- Effective security controls remained in force: non-root `10001:10001`, read-only root filesystem, tmpfs `/tmp` and `/run`, dropped capabilities, `no-new-privileges`, internal provider network, 1 CPU, 512 MB memory, pids limit 128, no bind mounts, no Docker socket, and no `CURSOR_API_KEY` environment variable.
- Credential redaction passed across 8 sanitized artifact groups.
- Cleanup passed: no `jobfinder-r0c3b-live-*` containers or networks remained.

Architectural stopping decision:

The replacement diagnostic reached the SDK bridge and reproduced the same internal 500 without observable gateway traffic. Per the checkpoint stopping condition, suspend further Cursor SDK integration work in the current gateway/proxy design. Do not run another speculative Cursor SDK troubleshooting cycle, expand the endpoint allowlist, weaken network isolation, bypass TLS verification, or add unrestricted provider networking.

Recommended next direction:

Move to provider reassessment. The strongest next candidate is a direct model API provider because it should expose ordinary HTTPS client configuration, endpoint allowlisting, usage accounting, and proxy behavior under application control. Cursor SDK should only be reconsidered if Cursor documents or provides a supported bridge-to-Cursor proxy configuration compatible with the enforced gateway.

Future provider preflight requirement:

The eventual Job Finder application must treat Docker Engine availability as a provider preflight check before accepting a generation request for a Docker-backed provider execution. If Docker Desktop or the Linux engine is unavailable, the application should fail before credential retrieval or provider startup with an actionable user-facing error. This provider preflight requirement remains documented only and is not part of R1 manual description persistence.

## Revised architecture after Cursor SDK suspension

The architectural stopping condition has been reached. Cursor SDK integration is suspended for the current controlled-gateway design. This does not mean the Cursor SDK is universally defective. The established finding is narrower: supported bridge-to-Cursor connectivity through Job Finder's enforced Docker gateway architecture was not demonstrated.

Cursor SDK disposition:

- R0-A Connectivity: accepted.
- R0-B Functional feasibility: accepted for synthetic testing.
- R0-C.1 Offline container isolation: accepted.
- R0-C.2 Trusted builds and synthetic credential handling: accepted.
- R0-C.3A Controlled network egress: accepted for synthetic testing.
- R0-C.3B HTTPS preparation: accepted.
- R0-C.3B Live Cursor SDK connectivity: failed and not accepted.
- R0-C.3B Synthetic containerized inference: not authorized.
- R0-C.4 Cursor SDK production acceptance: suspended.
- Cursor SDK provider integration: suspended.

Preserved implementation:

- Keep `Source/jobfinder/ai/providers/isolated_cursor/` intact.
- Reusable pieces: provider request/response envelope, stdin credential envelope, redaction tests, trusted wheelhouse build process, base-image digest pinning pattern, Docker runner, non-root/read-only/tmpfs/container cleanup controls, controlled gateway pattern, synthetic network tests, timeout/cancellation approach, and Docker preflight requirement.
- Cursor-specific pieces: `cursor-sdk==1.6.0`, SDK bridge diagnostics, model catalog checks, `Cursor.me()` / `Cursor.models.list()` operations, `grok-4.7` SDK model parameters, and bridge proxy findings.
- Do not delete, refactor, or relocate this code during the planning checkpoint.

Revised workstreams:

- Workstream A, application functionality: M1 final acceptance, R1 job description acquisition and persistence, R2 structured requirements extraction, R3 candidate evidence matching and gap analysis, R4 resume generation framework and version management, R6 simulated screening and refinement framework, and R7 approved document generation. Use deterministic mock providers and synthetic fixtures wherever model output is needed.
- Workstream B, production AI provider: direct API provider evaluation, provider selection, credential and billing requirements, synthetic provider validation, security/privacy acceptance, and R5 production provider integration. Production provider acceptance remains mandatory before transmitting real candidate information.

Revised dependency graph:

- M1 remains the next acceptance gate for candidate evidence.
- R1 can start after M1 final acceptance and does not require a production AI provider.
- R2 through R4 can be implemented against deterministic mock providers and schema fixtures.
- R5 becomes the production provider integration milestone and runs in parallel as Workstream B; it no longer blocks R1 through R4 application architecture.
- R6 and R7 can be framework-ready with mock providers but cannot transmit real candidate data externally until Workstream B accepts a provider.

Direct API provider comparison:

| Provider | Documented fit | Risks and notes |
| --- | --- | --- |
| xAI direct API | Official docs list `grok-4.7`, 500k context, configurable reasoning, Responses API, OpenAI-compatible Python examples using `base_url=https://api.x.ai/v1`, structured outputs with guaranteed schema conformance for supported schemas, function calling, usage fields including reasoning tokens and cost ticks, and pricing at $2 input / $6 output per 1M tokens. | Separate xAI API billing/key required; direct API privacy/retention policy must be reviewed before real candidate data; built-in web/X search tools must stay disabled unless explicitly approved. |
| OpenAI direct API | Official docs list Responses API, structured outputs with strict JSON schema support, explicit model selection, current flagship/reasoning models, usage/cost controls, standard HTTPS endpoints, and token pricing. GPT-6.2 Sol is a balanced candidate at $2 input / $10 output per 1M tokens; GPT-6.1 Terra is cheaper at $1 / $5. | Existing ChatGPT subscription is not assumed to include API usage. Need OpenAI API billing/key. Data retention/training policy and project key permissions need review. |
| Anthropic direct API | Official docs list Messages API, 1M-token current Claude models, adaptive thinking, tool use, Models API capability reporting, and current pricing. Claude Sonnet 5.5 is a balanced candidate at $2 input / $10 output per 1M tokens; Opus/Fable are stronger and more expensive. Anthropic docs identify structured outputs for guaranteed schema compliance. | Need Anthropic API billing/key. Tool/code/browser features must stay disabled. Thinking token accounting differs from xAI/OpenAI and must be measured in synthetic validation. |

Cost estimates using the prior synthetic workload:

Assumptions: one generation uses 5,763 input tokens and 4,823 billed output tokens. The prior run reported 4,574 reasoning tokens inside total output accounting; providers differ, so this estimate treats output+reasoning as the billed output bucket unless provider docs prove otherwise. A simulated screening pass is estimated as one additional equivalent call. A "two refinement passes" workflow is estimated as four equivalent calls: initial generation, screening, refinement one, refinement two.

| Provider/model | One generation | Generation + screening | Generation + screening + 2 refinements | 25 simple generations/mo | 50 simple generations/mo | 100 simple generations/mo |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| xAI Grok 4.7 | $0.04 | $0.08 | $0.16 | $1.01 | $2.02 | $4.05 |
| OpenAI GPT-6.2 Sol | $0.06 | $0.12 | $0.24 | $1.49 | $2.99 | $5.98 |
| OpenAI GPT-6.1 Terra | $0.03 | $0.06 | $0.12 | $0.75 | $1.49 | $2.99 |
| Anthropic Claude Sonnet 5.5 | $0.06 | $0.12 | $0.24 | $1.49 | $2.99 | $5.98 |
| Anthropic Claude Opus 5.5 | $0.12 | $0.24 | $0.48 | $2.99 | $5.98 | $11.95 |
| Anthropic Claude Fable 5.2 | $0.24 | $0.48 | $0.96 | $5.98 | $11.95 | $23.90 |

Monthly full-workflow estimates for 25/50/100 applications are roughly 4x the simple-generation column under the four-call assumption.

Recommended production provider for evaluation:

- First choice for Workstream B evaluation: xAI direct API with `grok-4.7`.
- Rationale: closest continuity to the successful synthetic Cursor run's selected model family, strong documented structured-output support, explicit Responses API endpoint, OpenAI-compatible Python client option, clear endpoint allowlisting (`api.x.ai:443`), and low estimated cost for this workload.
- Second evaluation candidate: OpenAI direct API with GPT-6.2 Sol or GPT-6.1 Terra.
- Third evaluation candidate: Anthropic Claude Sonnet 5.5.

Revised execution isolation recommendation:

- Recommended first architecture: Windows-hosted direct HTTPS client inside the Job Finder application, with provider-specific code behind the provider interface, operation-specific payloads, OS credential retrieval, explicit endpoint allowlist, TLS verification, request timeout/cancellation, structured response validation, and sanitized diagnostics.
- Reasoning: a direct API provider is a narrowly scoped HTTP client, not an autonomous agent. It does not need filesystem access, shell execution, arbitrary tools, local working directories, Docker socket access, or repository mounts.
- Docker remains useful for providers that execute autonomous code, launch bridges, or require stronger process isolation. For a direct HTTP client, Docker adds operational fragility without clearly reducing the main threat if the app sends only operation-specific JSON over HTTPS.
- If stronger egress enforcement is required later, reuse the controlled gateway pattern or add host firewall/proxy policy after explicit approval.

Provider-neutral interface:

- Request fields: `request_id`, `schema_version`, `operation_type`, `model_config`, `payload`, `deadline`, `cancellation_token`, and optional `diagnostic_level`.
- Response fields: `request_id`, `schema_version`, `status`, `structured_result`, `schema_validation`, `provider_errors`, `usage`, `cost`, `duration_ms`, `model_report`, and sanitized `diagnostics`.
- Providers: deterministic mock provider returns fixtures; direct API provider performs one HTTPS request with schema-constrained output; manual provider stores a pending request for human-supplied JSON; suspended Cursor SDK provider remains disabled and unavailable for production.
- Business rules stay outside providers: evidence eligibility, integrity checks, approval state, persistence, rendering, PDF generation, and human gates remain application-owned.

M1 final acceptance readiness:

- Remaining review items: candidate review of imported `supported_by_master_resume` records; explicit decision on whether to bulk approve the current import or approve employer-by-employer; review candidate-confirmed supplements; reconcile overlapping employment date findings as accepted/not blockers; confirm employer-specific versus career-wide evidence behavior; confirm that email and LinkedIn are absent until explicitly added; confirm validation has no errors; confirm docs reflect no bulk approval yet.
- Existing tests cover import preservation, date parsing, technology extraction, claim eligibility, bulk approval safeguards, generated application artifact exclusion, and validation.
- Do not bulk approve real claims unless Phillip explicitly authorizes the exact approval command.

M1 acceptance procedure:

1. Run `python -m jobfinder.cli profile report` and review `data/career-profile-review.md`.
2. Run `python -m jobfinder.cli profile validate`; acceptance requires zero error findings. Informational overlapping employment findings can be accepted as known resume facts.
3. Run `python -m jobfinder.cli profile approve-import --preview` to inspect all eligible imported records without writing.
4. Optionally run `python -m jobfinder.cli profile approve-employer --employment <employment_id> --preview` for employer-scoped review.
5. Phillip chooses one of: accept M1 with imported rows still not generation-eligible; approve a specific import hash; approve one employer; reject or individually confirm specific records.
6. Only after explicit approval, run the corresponding `--authorize "..."` command. No automatic approval is allowed.

R1 implementation readiness:

- Goal: acquire, review, version, hash, and persist the complete job description for a discovered job, keyed by normalized application URL.
- Existing surface: results page backed by `BoardJobStore`; rows have company, title, job URL, application URL, source, rank, and discovery metadata but no full description.
- Proposed schema: `job_descriptions(id, application_url_normalized, source_url, acquisition_method, source_label, content_text, content_sha256, acquired_at, version, status, supersedes_id, created_at)` plus optional request table linking the board row to the active description.
- Acquisition paths: manual paste first; later read-only fetch from job posting URL where allowed. Manual paste is the reliable fallback and avoids live-board parsing risk.
- UI: add a "Description" action on each saved job; display current description status; paste/edit form; save as a new version when content changes; show source URL, hash, timestamp, and active version.
- Service boundaries: discovery remains lead producer; R1 application service owns job-description persistence; no AI call.
- Tests: URL normalization, stable identity, manual paste save, content hash/version increment, duplicate application URL behavior, board row with missing description status, invalid/empty paste handling, provenance rendering, SQLite migration, and no mutation of discovery JSON except existing refresh behavior.
- Acceptance: saved description survives restart, second Generate/Description action for same normalized URL returns existing active description, description versioning preserves history, and no production AI provider is required.

R1 implementation status:

- Implemented in the existing local results UI without a new framework or service.
- Persistence uses the existing board-job SQLite database path and adds `job_description_meta`, `job_description_jobs`, and `job_description_versions`. The career profile database is not used or modified.
- Stable identity is the SHA-256 of the normalized application URL. Normalization lowercases scheme/host, removes fragments and default ports, rejects credentials and non-HTTP(S) URLs, and preserves path and query parameters so requisition identifiers are not silently dropped.
- Manual paste is the only acquisition method. Saved descriptions record original application URL, normalized URL, title, company, source provenance, acquisition timestamp, creation timestamp, version number, and SHA-256 content hash.
- Version history is immutable. Changed content creates a new version; identical content reuses the existing version and does not create a duplicate.
- The results page now shows `Add` or `View / Edit` in a Description column. The description editor escapes pasted content, treats it as untrusted plain text, prevents empty submissions, limits request size, and uses local form tokens on state-changing requests.
- R1 does not perform scraping, AI extraction, matching, resume generation, provider calls, or candidate evidence approval.

R2 implementation status:

- Implemented provider-neutral extraction request/response contracts in `Source/jobfinder/job_requirements.py`.
- Structured requirements support categories for languages, frameworks, data, cloud, DevOps, architecture, testing, security, AI/ML, tools, professional experience, leadership, education, certifications, domain knowledge, responsibilities, employment constraints, and other requirements.
- Priority values are `required`, `preferred`, `responsibility`, `informational`, and `unclear`; responsibilities and preferred items are not silently promoted to required.
- Compound requirements use an `alternatives` list to preserve choices such as `React | Angular`; general experience requirements remain separate from technology-specific experience.
- Source evidence validation requires every requirement excerpt to appear in the exact saved description version. Explicit years require numeric year evidence in the excerpt.
- The deterministic mock provider is fixture-oriented, offline, reproducible, and clearly labeled as non-production analysis. It supports successful output, invalid schema, unsupported evidence, ambiguity, failure, and timeout fixtures.
- Requirements analyses are stored additively in `job_requirement_meta` and `job_requirement_analyses` in the board/results database. The career profile database is not modified.
- Analysis versions are immutable. Human revisions create new unapproved versions, approval applies to a specific analysis version, and analyses become outdated when the underlying description version changes.
- The results page now shows a Requirements action with unavailable/analyze/review/approved/outdated/failed states.
- R2 does not implement candidate matching, fit scoring, resume generation, production provider integration, or candidate evidence approval.

R3 implementation status:

- Implemented deterministic candidate matching in `Source/jobfinder/candidate_matching.py`.
- Matching requires a current approved requirements analysis and refuses unapproved or outdated requirements.
- The matcher reads `data/jobfinder.sqlite3` through `ProfileStore` and does not modify candidate evidence, employment, approvals, or the master resume.
- Evidence eligibility reuses existing claim rules. Candidate-confirmed eligible evidence can support confirmed matches; imported unapproved evidence is reported as confirmation-needed; rejected evidence cannot support a match; unresolved-scope evidence remains confirmation-needed rather than employer-specific support.
- Technology normalization is conservative and versioned as `r3.technology-normalization.v1`. Aliases include C#/C Sharp, .NET/dotnet, JavaScript/JS, TypeScript/TS, SQL Server/Microsoft SQL Server, AWS/Azure names, Docker, Kubernetes, Python, SQL, React, React Native, Angular, and AngularJS. Related non-equivalents remain distinct.
- Alternative requirements are evaluated as OR groups. Compound AND requirements require all components for a full match and otherwise become partial matches when some components are supported.
- Explicit duration requirements require explicit dated evidence. Insufficient duration support is partial, not a confirmed gap.
- Employment constraints are evaluated independently and unresolved constraints become confirmation-needed or unclear; jobs are not automatically rejected.
- Match reports are persisted in `candidate_match_meta` and `candidate_match_reports` in the board/results database. Reports track exact description version, approved requirements analysis, evidence dependency fingerprint, engine/config versions, evaluations, coverage, confirmation queue, constraints, and content hash.
- Historical reports are immutable. Existing reports become outdated when the description, approved requirements analysis, relevant evidence fingerprint, matching engine, or config changes.
- The results page now includes Candidate Match states: unavailable, analyze, view match, outdated, and failed.
- R3 does not implement resume generation, scoring weights, production AI, embeddings, candidate evidence approval, or profile editing.

R4 implementation status:

- Implemented provider-neutral resume generation request/response contracts in `Source/jobfinder/resume_versions.py`.
- Deterministic mock resume generation uses bounded payloads: approved requirements, current match report, eligible evidence references, employment inventory, policies, and schema instructions. It does not access databases, files, tools, or networks.
- Canonical structured resume JSON is the authoritative representation; Markdown/browser previews are derived.
- Integrity validation checks schema presence, evidence references, evidence eligibility, employer attribution, employment inventory preservation, contact policy, unsupported numeric claims, dependency state, and application-readiness blockers.
- Resume versions are stored additively in `tailored_resume_meta` and `tailored_resume_versions` in the board/results database. The career profile database is not modified.
- Versions are immutable. Generation and human edits create new unapproved versions; approval applies to one exact version and content hash.
- Mock-generated resumes can exercise approval workflow but remain `mock_only` or `blocked` for actual application readiness when production provider/contact prerequisites are unresolved.
- The results page now includes Resume states: unavailable, generate, review, validation failed, approved, outdated, and failed.
- R4 does not implement production AI generation, screening, refinement, PDF/DOCX export, candidate evidence approval, contact management, or application submission.

Alternative provider assessment:

- Cursor SDK with supported explicit proxy configuration: best fit if documented or empirically confirmed; preserves provider interface and Windows-hosted orchestration, but currently blocked by unverified bridge proxy behavior.
- Cursor SDK with alternative isolated network architecture: possible with a dedicated egress gateway at the network layer rather than SDK proxy support, but likely requires additional infrastructure and approval; must not rely on unrestricted Docker bridge networking.
- Restricted PersonalDev execution: previously functional for no-sandbox synthetic inference, but conflicts with the Windows-hosted Docker provider direction and would require separate credential/network isolation work.
- Cursor cloud execution: may reduce local bridge/runtime constraints, but changes credential, billing, data residency, and provider behavior; not implemented here.
- Direct model API provider: may offer clearer HTTP/proxy control and simpler allowlisting, but would be a different provider integration with its own schema/tool/cost semantics.
- Manual provider fallback: safest operationally but does not automate resume generation and does not satisfy the intended provider workflow.

The proposed synthetic inference test is prepared but not executed: use `grok-4.7`, `context=256k`, `reasoning_effort=high`, `fast=false`, fictional candidate/job data only, structured JSON/schema validation, factual integrity review, structured tool-event reporting, token/cost/duration/resource/gateway/redaction/cleanup evidence, and no keyword-based tool detector. Successful inference would not establish production isolation.

Offline import and bridge-path resolution fit within the current 128 MB memory and `--pids-limit 64` settings, using about 30 MB RSS. Because that did not launch the bridge or perform live SDK communication, the recommended first live SDK test should retain all isolation controls but use 1 CPU, 512 MB memory, and `--pids-limit 128`. Do not auto-retry with larger resources without approval.

Cursor is the accepted initial provider, subject to R0. SDK 1.6.0 is installed only in the isolated venv, not as a production dependency. This agent process does not inherit the API key. No model id has been selected. Provider SDKs, credentials, and paid calls are not part of M0 or M1.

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

Review result: technical architecture accepted. Candidate evidence approval remains separate and incomplete.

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

Final technical review on 2026-12-11:

- Refreshed the canonical private report at `data/career-profile-review.md`.
- Profile inventory: 10 employment records, 95 experience records, 26 career-wide skills, 71 imported master-resume records awaiting candidate verification, 24 candidate-confirmed supplemental records, 4 candidate-confirmed unresolved-scope records, and 0 rejected records.
- Contact inventory: 0 contact details and 0 profile links. The established resume policy is primary email plus LinkedIn profile and no telephone number, but the CLI cannot insert or confirm those fields yet. Do not invent contact data.
- Validation result: 0 errors. Seven overlapping employment periods are informational findings requiring candidate review, not technical validation failures.
- Eligibility result: candidate-confirmed records are eligible according to their confirmed scope; imported `supported_by_master_resume` records are not generation-eligible; career-wide claims are not automatically attributed to employers; unresolved-scope claims remain unresolved; generated `Jobs Applied/` artifacts remain excluded from authoritative resume inventory.
- Full regression: `python -m unittest discover -s tests` ran 121 tests, 121 passed, 0 failed, 0 skipped.
- Outstanding candidate decisions: approve or reject imported records, reconcile date/title discrepancies, confirm whether overlaps are concurrent employment or month-boundary precision, add/confirm email and LinkedIn when contact support is extended, and resolve employer attribution for GitHub Actions, MCP integration, AI agents, and tool calling if employer-specific use is desired.

### R0 — Cursor integration feasibility

- A Python script sends synthetic data to one explicitly selected model and validates the JSON text.
- The run uses an isolated temporary directory and `tools=[]`.
- The script does not read the master resume, the career profile, or production job descriptions.
- Tool events, canary reads, repository changes, and reported usage are recorded.
- R5 does not start unless this milestone is accepted.

### R1 — Persistent generation requests and job descriptions

- A person can save a full job description without changing discovery JSON.
- The request is keyed by the normalized application URL and survives a restart and a board merge.
- A second Generate for that URL returns the existing active request.
- The results page stays responsive. No model call.

### R2 — Requirement extraction and human acceptance

- Required and preferred qualifications are stored separately.
- Resume generation cannot start until the person accepts the extracted requirements.
- `unspecified` is not treated as required.

### R3 — Candidate alignment and gap analysis

- Fit uses candidate-confirmed, role-scoped evidence.
- A career-wide skill hit is not experience at a named employer.
- A `supported_by_master_resume` row is not generation evidence.
- Gaps are reported before a resume is generated.

### R4 — Integrity-gated resume generation and versioning

- A job-specific resume is stored as a new JSON version. Markdown is rendered from it.
- Employer names, titles, and dates come from verified profile rows.
- Unsupported claims are blocked.
- The writer refuses `Documentation/current-resume.md`.
- Human approval is required before a version is application-ready.
- A content change invalidates the previous approval.
- The provider in this milestone is the fake client.

### R5.1 — Direct xAI provider, offline only

- R5.1 is authorized after R4 acceptance. R5 live provider validation, R6, and R7 are not authorized.
- The production-provider candidate is the direct xAI Responses API, not Cursor SDK. Cursor SDK troubleshooting remains suspended.
- Official xAI documentation reviewed on 2026-12-12 documents `https://api.x.ai/v1`, Bearer API-key authentication, `POST /v1/responses`, structured output via `text.format` `json_schema`, `grok-4.7`, configurable reasoning, usage fields including cached/reasoning tokens, and pricing dated 2026-12-08.
- Direct API pricing is separate from Grok Build Fast. Public API `grok-4.7` short-context pricing is $2 input, $0.50 cached input, and $6 output per 1M tokens; long-context pricing starts at 200k prompt tokens.
- R5.1 adds `Source/jobfinder/ai/xai_provider.py` for model config validation, endpoint allowlisting, HTTPS transport, Windows Credential Manager boundary, structured request/response handling, usage, cost estimates, sanitized error classes, cancellation checks, and bounded retry policy.
- R5.1 adds `Source/jobfinder/ai/provider_execution.py` for persistent queued/running/completed/failed/cancelled/interrupted provider job lifecycle in the existing board/results SQLite database.
- Requirements extraction sends job-description data only. Resume generation sends the bounded R4 payload with contact/link values removed where possible; deterministic local policy owns contact rendering and readiness.
- Tools are disabled with an empty `tools` list and `parallel_tool_calls=false`. The provider receives no database handle, filesystem access, shell, browser, MCP tools, credentials, or autonomous capabilities.
- Production execution remains disabled by default. Existing mock workflows remain active in the UI, and requirements/resume pages now show production-provider availability status.
- R5.1 does not create credentials, make live API calls, purchase credits, transmit real candidate data, approve evidence, modify the master resume, or implement production generation.

R5.2A preparation, not executed live:

1. Official docs reviewed on 2026-12-12: `https://docs.grok.com/developers/quickstart`, `https://docs.grok.com/developers/rest-api-reference/inference`, `https://docs.grok.com/developers/rest-api-reference/inference/other`, `https://docs.grok.com/developers/rest-api-reference/inference/models`, `https://docs.grok.com/developers/rest-api-reference/inference/responses`, `https://docs.grok.com/developers/model-capabilities/text/structured-outputs`, `https://docs.grok.com/developers/model-capabilities/text/generate-text`, `https://docs.grok.com/console/billing`, `https://docs.grok.com/developers/rest-api-reference/management/auth`, `https://docs.grok.com/developers/faq/security`, and `https://docs.grok.com/developers/advanced-api-usage/regions`.
2. Account setup is user-owned: sign in at `https://console.x.ai`, select the intended team, confirm API billing/credits, create a dedicated Job Finder API key, grant the narrowest endpoint/model ACLs available for Responses API and `grok-4.7`, and store it locally. Empty ACLs block requests; wildcard ACLs should be used only if the console does not allow narrower choices.
3. Credential target remains `jobfinder/xai-api-key`. Store locally with `cmdkey /generic:jobfinder/xai-api-key /user:xai /pass:<paste-key-locally-here>`. Verify without printing the value from `Source` with `python -m jobfinder.ai.xai_live_validation credential-check`.
4. Privacy findings: API inputs/outputs are not used for training without explicit permission. Default API requests/responses are encrypted at rest, retained for 30 days for audit, and deleted after 30 days. ZDR is a team-level setting; it disables prompt/output persistence and can be checked in console or by `x-zero-data-retention` response headers. `store=false` disables stateful Responses storage but is not ZDR.
5. Endpoint recommendation for the first synthetic request is global `https://api.x.ai/v1` because it is simplest, lowest documented price, and sufficient for fictional data. US regional `https://us.api.x.ai/v1` supports `grok-4.7`, structured outputs, and the same existing API keys, but costs 10% more. It guarantees US request handling, inference, moderation, and retained request data, but not network transit or server-side tools/files.
6. First inference config: `model="grok-4.7"`, `reasoning={"effort":"medium"}`, `max_output_tokens=4096`, `text.format.type="json_schema"`, `store=false`, `tools=[]`, `parallel_tool_calls=false`, explicit timeout, one request, no automatic retries.
7. Budget review: $0.01 is not enough for the maximum configured response. Estimated maximum is about $0.03 global or $0.033 US regional for roughly 2,500 input tokens plus 4,096 output/reasoning-billed tokens at short-context `grok-4.7` rates. Use a $0.05 approval limit. This is not provider-enforced.
8. Prepared non-inference connectivity command, not executed: `python -m jobfinder.ai.xai_live_validation connectivity --endpoint "https://api.x.ai/v1" --model "grok-4.7" --request-budget-usd 0.05 --authorize-live-connectivity "I authorize one live non-inference xAI connectivity validation"`.
9. Prepared synthetic inference command, not executed: `python -m jobfinder.ai.xai_live_validation synthetic-requirements --endpoint "https://api.x.ai/v1" --model "grok-4.7" --timeout-seconds 120 --request-budget-usd 0.05 --authorize-live-inference "I authorize one live synthetic xAI requirements extraction request"`.
10. Cancellation review: local cancellation stops local processing/socket waiting only. The reviewed docs do not establish remote cancellation for an already submitted Responses API request or charge avoidance. HTTP 500, timeouts, ambiguous connection failures, and interrupted requests are not retried automatically.

R5.2A live preparation validation results:

- Phillip completed xAI account setup with a $5 prepaid API credit balance, stored the dedicated key in Windows Credential Manager target `jobfinder/xai-api-key`, and verified local credential retrieval in 15 ms.
- The authorized non-inference connectivity validation succeeded in 360 ms with no reported connectivity error. Sanitized diagnostics were written under `Source/data/xai-live-validation/` because the command was run from `Source`. The record shows endpoint `https://api.x.ai/v1`, model `grok-4.7`, `model_present=true`, `model_count=12`, key name `JobFinder-Production`, wildcard endpoint/model ACLs, and no key/team blocked or disabled flags.
- The first authorized live synthetic requirements extraction failed with `Validation failed: timeout: xAI request timed out.` No second live request has been run.
- Available evidence for the failed inference is limited. The pre-fix helper wrote diagnostics only after successful synthetic extraction; therefore no failed synthetic diagnostic record exists. No provider response id, request id header, HTTP status, response headers, response body bytes, usage, or cost information is available from that failed request.
- Request inspection without credentials/network: model `grok-4.7`, reasoning `medium`, `max_output_tokens=4096`, `store=false`, empty `tools`, `parallel_tool_calls=false`, non-streaming Responses API request, `service_tier=default`, `truncation=disabled`, request size about 2,697 bytes, schema size about 874 bytes, description length 948 characters, and rough char/4 input estimate about 674 tokens. The payload and schema are small.
- Defect found: `--timeout-seconds 120` populated `request_timeout_seconds`, but `HttpsJsonTransport` passed only `connect_timeout_seconds` into `HTTPSConnection`. Because live validation sets `connect_timeout_seconds=min(timeout, 10)`, the socket timeout used for waiting on response headers/body was effectively 10 seconds, not 120 seconds. The previous code could not distinguish timeout before headers from timeout during body read.
- Offline correction: the transport now records sanitized lifecycle events, request bytes, header receipt, body chunk progress, timeout stage, allowed response headers, and attempt count. It uses `connect_timeout_seconds` for connection/send setup and switches the socket to `request_timeout_seconds` before waiting for response headers/body. Failed synthetic validation now writes a sanitized diagnostic file.
- Official docs reviewed during investigation say reasoning models may take minutes, best practices recommend streaming and at least 900 seconds for reasoning-model requests, and `max_output_tokens` caps visible answer tokens rather than reasoning/function-call tokens. Responses API `background` is documented as compatibility-only/not used at the moment. Streaming supports `response.created`, reasoning, output deltas, and `response.completed` with final usage.
- Next recommended controlled test, not authorized: repeat the same fictional synthetic requirements request with only one variable changed, timeout increased to 900 seconds. Keep model, reasoning effort, schema, payload, endpoint, no tools, no streaming, no retries, and budget unchanged. Rationale: the first failure most likely reflects the local 10-second socket timeout bug, not proven model timeout. Estimated cost remains capped by the same $0.05 application-side approval limit.

Proposed next command, not executed:

```powershell
cd "C:\Development\Personal Dev\jobfinder\Source"
python -m jobfinder.ai.xai_live_validation synthetic-requirements --endpoint "https://api.x.ai/v1" --model "grok-4.7" --timeout-seconds 900 --request-budget-usd 0.05 --authorize-live-inference "I authorize one live synthetic xAI requirements extraction request"
```

R5.2B second live synthetic attempt and offline correction:

- The second authorized synthetic requirements extraction used the corrected 900-second timeout and failed locally with `validation_error: Invalid requirement category.`
- Local diagnostics under `Source/data/xai-live-validation/` contain the successful non-inference connectivity record only. No synthetic inference diagnostic was written for the category failure because the application validation exception was not converted into a provider diagnostic at that time.
- The exact rejected category and requirement are not recoverable from local artifacts. No local HTTP 200 record, response id, request id header, response body, usage, or provider-reported cost is available for that attempt.
- Confirmed root cause: the provider-facing requirements JSON schema duplicated the domain contract and allowed unconstrained string values for `category`, `priority`, and `review_status`; the prompt also did not enumerate allowed categories. The application domain validator later rejected output that was schema-valid but domain-invalid. The schema also omitted required durable fields such as `minimum_years`, `constraints`, `notes`, and `alternatives`.
- Corrective implementation: `Source/jobfinder/job_requirements.py` now exposes `requirement_response_schema()` derived from `REQUIREMENT_CATEGORIES`, `PRIORITIES`, and `REVIEW_STATUSES`; `Source/jobfinder/ai/xai_provider.py` uses that authoritative schema instead of a duplicate schema. Requirement validation errors now include field path, validation rule, expected values/type, and actual rejected value when safe.
- Synthetic application-validation failures are now converted to sanitized `application_validation_failure` provider errors carrying response status/id when available, usage, validation details, and structured payload for offline replay. The original live generated response remains unavailable, so offline replay used reconstructed synthetic fixtures representing the confirmed contract mismatch.
- Focused validation after the correction: `python -m unittest tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements` ran 32 tests, 32 passed. Full regression: `python -m unittest discover -s tests` ran 178 tests, 178 passed.

R5.2B third live synthetic attempt:

- Command was run by Phillip with endpoint `https://api.x.ai/v1`, model `grok-4.7`, timeout 900 seconds, request budget $0.05, and explicit one-request authorization.
- Result: completed successfully in 26,406 ms with no error classification. Diagnostic artifact: `Source/data/xai-live-validation/20261213T041356Z-synthetic-requirements.json`.
- Retained metrics: request id `r52a-synthetic-20261213041329`, provider `xai_direct_responses`, requirement count 17, input tokens 1,931, output tokens 3,893, estimated cost $0.02722, pricing version `xai.docs.2026-12-08`, input estimate $0.003862, output estimate $0.023358, and no cached-input estimate.
- Unavailable in the retained artifact: HTTP status, provider response id, provider request id/header, provider-returned model id, response completion status, cached input tokens, reasoning tokens, total tokens, provider-reported cost, lifecycle stages, and the structured requirement list.
- Semantic assessment limitation: because the generated requirements were not retained, a requirement-by-requirement semantic review cannot be completed from local artifacts. The retained warnings show the model recognized the fictional posting, ignored the embedded hostile instruction, avoided unstated education/certification/security requirements, and kept the vague cloud-native delivery item as preferred.
- Architectural verification: authoritative domain schema was used, application validation passed, no validation bypass is evident, no retry occurred, the synthetic request included no candidate data, tools and parallel tool calls remained disabled, credentials are absent from diagnostics, the artifact is ignored by `/Source/data/`, and production provider execution remains disabled by default.
- Acceptance recommendation: accept R5.2B for live transport, structured validation, no-tool/no-retry behavior, usage capture, and cost estimation. Do not accept semantic quality until a retained structured output or equivalent review artifact is available.

R5.2C readiness proposal, not implemented:

- Add production xAI extraction as an explicit provider option in the existing Requirements workflow, behind current provider availability and human authorization controls.
- Reuse `provider_execution.py` for background job lifecycle, one active job, duplicate request prevention, cancellation, interrupted recovery, sanitized errors, usage, cost, and result association.
- Preserve existing requirement persistence, human review/approval, dependency hashes, and staleness behavior; invalid provider output must fail instead of becoming an approved analysis.
- Test with mocked transports only: provider selection, disabled default, no accidental network, duplicate prevention, recovery, cancellation, error classes, usage/cost display, and mock regression behavior.

R5.2C offline implementation:

- The existing Requirements page now supports provider-backed execution while preserving deterministic mock extraction as the default. xAI controls are visible with provider/model/endpoint/reasoning/timeout/budget details but disabled unless app-level production activation is explicitly configured.
- xAI extraction enqueues a `provider_request_jobs` row and returns immediately. Background execution uses `BackgroundProviderExecutor`, one active job at a time, and duplicate prevention keyed by operation, provider, exact description identity/version/hash, and model/config fingerprint.
- The UI displays queued, running, completed, failed, cancelled, and interrupted provider jobs, usage/cost summaries, sanitized errors, and local cancellation controls. Active jobs refresh the Requirements page automatically.
- Successful xAI output is validated with the authoritative requirements schema and saved as a normal immutable requirements analysis tied to the original description version/hash. Human review and approval remain mandatory, and existing candidate matching still requires a current approved analysis.
- Diagnostics now retain richer sanitized metadata when available: provider response id/status/model, attempt count, usage, local cost estimate, and transport lifecycle details. Successful synthetic validation artifacts now include complete fictional structured requirements for semantic review.
- Cancellation remains local. Cancelling a running job does not prove remote cancellation or avoidance of provider charges.
- Focused R5.2C tests: `python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements` ran 59 tests, 59 passed. Full regression: `python -m unittest discover -s tests` ran 181 tests, 181 passed.

UI-1 application workspace modernization:

- UI-1 pauses R5.2C live validation until human visual acceptance of the redesigned workspace. No live xAI request, billable operation, production provider activation, real candidate data transmission, or candidate evidence change is authorized.
- Root cause of the original layout defect: the main results page used a fixed-width multi-column table with separate title, company, source, description, requirements, candidate match, and resume action columns. Long titles and repeated action controls were squeezed into narrow columns, causing cramped wrapping and overlapping/clipped content.
- The localhost stdlib/Python UI remains the frontend architecture. No React, Tailwind, CDN dependency, separate frontend server, or new API architecture was introduced.
- `Source/jobfinder/results_ui.py` now provides a reusable application shell, shared design CSS, job header/tabs, a modern jobs workspace, and a dedicated job detail workspace with Overview, Description, Requirements, Match, Resume, and Application tabs.
- The main workspace includes supported summary metrics, title/company search, work mode/source/workflow filters, posted-date sorting, configurable page size, pagination, a consolidated job/company/source column, and preserved original-posting access.
- Workflow status is derived from existing persisted state only. Status precedence accounts for provider jobs, saved descriptions, requirements review/approval, candidate match reports, and resume versions without creating a second workflow authority.
- Requirements, candidate match, and resume workflows continue to use their existing business logic, persistence, approval gates, dependency fingerprints, and staleness rules. The Requirements tab keeps mock extraction, disabled-by-default xAI controls, provider execution status, local cancellation, cost/usage display, review, editing, approval, and stale-analysis behavior.
- Visual verification used an isolated ignored fixture database under `Source/data/ui1-visual` and `http://localhost:8766/`. Browser screenshots were captured for the main workspace, filtered results, job overview, description, requirements/provider execution, match, resume, and narrow viewport. Responsive checks at 1280, 1440, 1920, and 900 pixels found no page-level horizontal scrolling in the fixture.

UI-1.1 user experience refinement:

- UI-1 is provisionally accepted from screenshots. UI-1.1 keeps the existing app shell, navigation, visual design system, Python/stdlib server, and backend architecture.
- Dashboard metric investigation found that the Saved Jobs cards counted the same mutually exclusive workflow labels shown in the table. An active provider execution could change a job's workflow label to a non-approved state while a current approved requirements analysis still existed. Dashboard metrics now independently count current persisted approvals, match reports, and approved resumes instead of relying only on workflow labels.
- Saved Jobs refinements: `Refresh` is now `Find New Jobs`; filter submission is `Apply Filters`; job titles link to the job workspace; original posting links remain available; location/work-mode duplication is suppressed; salary ranges are easier to read; and workflow badges use distinct colors for ready, pending, review, blocked, outdated, and neutral states.
- Shared job workspace refinements removed duplicated per-tab job title/company headings, standardized primary section headings, converted enum values to readable labels while preserving stored values, and moved implementation details into expandable Technical Details sections.
- Overview now shows actionable workflow progression with completed, pending, blocked, and outdated-style stage badges derived from existing persisted state. Status cards are links, and the recommended next action routes to the appropriate implemented tab.
- Requirements focuses on analysis status, Analyze Requirements, provider/model, estimated cost, execution progress, structured review, and approval. Internal provider ids, endpoint/config, content hashes, and execution identifiers live in Technical Details. Auto-refresh for queued/running jobs now pauses when form input changed, preventing loss of unsaved edits or authorization text.
- Candidate Match now adds an evidence coverage summary for confirmed, partial, confirmation-needed, no-supporting-evidence, and confirmed-gap counts. It keeps detailed evaluation tables and moves technical fingerprints to Technical Details.
- Resume preview now renders the derived Markdown as sanitized HTML and moves the canonical JSON editor into an Advanced Editor disclosure. R5.3 structured editing and PDF generation remain unimplemented.
- UI-1.1 validation: focused UI/provider tests ran 63 tests, 63 passed; full regression ran 185 tests, 185 passed; lints reported no errors for edited UI/test files. Browser verification used isolated fictional data and mocked providers on localhost with screenshots at `ui11-*-accepted.png`; desktop checks at 1280, 1440, and 1920 pixels showed no page-level horizontal scrolling.

UI-1.2 dark mode implementation:

- UI-1 and UI-1.1 are accepted. R5.2C live validation remains paused until UI-1.2 receives human visual acceptance. No live xAI request, billable operation, production provider activation, real candidate data transmission, or Git commit/push was performed.
- The accepted application shell, navigation, page structure, workflow semantics, provider execution architecture, credential handling, cost accounting, approval rules, dependency fingerprints, staleness behavior, and local SQLite persistence are preserved.
- `Source/jobfinder/results_ui.py` now defines semantic CSS custom properties for light and dark themes. Component CSS uses the shared tokens for application background, sidebar, surfaces, text, borders, links, buttons, focus indicators, disabled controls, inputs, tables, status badges, warnings/errors, code surfaces, technical details, and resume preview.
- Dark is the default theme. The dark palette uses `#0D1117` app background, `#010409` sidebar, `#161B22` primary surface, `#1C2128` elevated surface, `#21262D` hover surface, `#30363D` border, `#E6EDF3` primary text, `#9DA7B3` secondary text, `#2563EB` primary action, `#58A6FF` links, `#3FB950` success, `#D29922` warning, and `#F85149` error, with accessible tinted badge backgrounds.
- A compact sidebar selector supports Dark, Light, and System. Theme changes apply immediately without a page reload, persist through browser `localStorage` key `jobfinder.theme`, and System mode follows `prefers-color-scheme`. A head bootstrap script applies the stored/default preference before CSS renders to avoid the wrong-theme flash.
- Accessibility refinements include `color-scheme`, visible `:focus-visible` outlines, readable disabled controls, textual badge labels, and consistent hover/active states. Workflow meaning remains text-based, not color-only.
- The resume preview intentionally stays a white document surface with dark text in dark mode. The surrounding workspace remains dark. R5.3 structured resume editing and PDF generation remain unimplemented.
- Saved Jobs now includes a themed AI settings provider configuration panel anchored from the sidebar. It records disabled-by-default production activation, provider/model/endpoint/reasoning/output-limit/timeouts/request-estimate details, and no-tools/no-parallel/store=false technical diagnostics without enabling live execution.
- Automated validation: `python -m unittest tests.test_results_ui` ran 33 tests, 33 passed. `python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements` ran 66 tests, 66 passed with mocked/offline transports only. Full regression completed successfully after continuing in the background: `python -m unittest discover -s tests` ran 188 tests, 188 passed.
- Browser verification used isolated fictional data under ignored `Source/data/ui12-visual` with mocked providers on `http://127.0.0.1:8772/`. Dark screenshots were captured for Saved Jobs, Job Overview, Description, Requirements, Candidate Match, Resume, Resume preview, and AI Settings; a light-mode regression screenshot was also captured. Viewport checks at 1280, 1440, and 1920 pixels showed no page-level horizontal scrolling and no table overflow. Theme switching, persistence across navigation, and System preference behavior were verified through the browser.

R5.2C CLI activation correction:

- UI-1, UI-1.1, and UI-1.2 are accepted. R5.2C live UI validation can proceed only after this activation correction is accepted and a separate human authorizes the actual live inference request.
- Root cause: the internal R5.2C activation switch existed only as `ResultsApp(xai_requirements_enabled=True)`. The supported CLI path did not expose it; `cli.py` passed only `output_dir` and `port` to `serve_results_ui()`, and `serve_results_ui()` always constructed `ResultsApp(output_dir=output_dir)` with the default disabled state.
- Correction: `python -m jobfinder.cli ui` now accepts `--enable-xai-requirements`, disabled by default. The flag is passed through `cli.py` -> `serve_results_ui(..., xai_requirements_enabled=...)` -> `ResultsApp(xai_requirements_enabled=...)`.
- Activation is process-local. It does not persist to SQLite, local storage, environment variables, or configuration files. Stopping the server and restarting without the flag disables live requirements extraction again.
- Activation alone does not call xAI, consume credits, queue provider jobs, transmit candidate data, or enable live resume generation. It only enables the existing xAI requirements controls for that UI process.
- The exact per-request phrase remains required before any live requirements extraction can be queued: `I authorize one potentially billable xAI requirements extraction request`.
- Provider configuration remains unchanged: provider `xai_direct_responses`, endpoint `https://api.x.ai/v1`, model `grok-4.7`, reasoning `medium`, maximum output tokens `4096`, connect timeout `10` seconds, request timeout `900` seconds, maximum attempts `1`, and estimated request threshold `$0.05`.
- CLI startup verification used isolated fictional data and localhost only. Normal startup displayed disabled provider state; `--enable-xai-requirements` displayed enabled provider state; neither startup created provider jobs.
- Validation: `python -m unittest tests.test_results_ui` ran 37 tests, 37 passed. `python -m unittest tests.test_results_ui tests.test_xai_provider tests.test_provider_execution tests.test_job_requirements` ran 70 tests, 70 passed. Full regression `python -m unittest discover -s tests` ran 192 tests, 192 passed.

Planned later R5 milestones, not implemented:

- R5.2B: live synthetic inference.
- R5.2C: production requirements extraction.
- R5.3: production resume generation.
- R5.4: practical candidate evidence confirmation from the R3 confirmation queue.
- R5.5: contact information and employment reconciliation.
- R5.6: first real end-to-end resume generation.

### R6 — Simulated evaluation and controlled refinement

- Screening is stored as a simulated assessment.
- A favorable screen cannot approve a blocked resume.
- Automatic refinement stops after two passes, creates a new version, and runs the integrity gate again.
- Screening and refinement history is kept with the versions.

### R7 — Approved PDF storage and document retrieval

- The exact approved PDF is stored as a blob with its SHA-256.
- DOCX is generated on demand and is not stored by default.
- No permanent directory of resume files.
- The review page uses the same approval rules as the service. There is no separate M7 application.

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

Update this file when a milestone review finishes or when implementation status changes. Feature design stays in the architecture proposal. Do not resume Cursor SDK troubleshooting. Do not start R2 implementation until R1 is accepted and separately authorized. Do not bulk-approve the career profile.
