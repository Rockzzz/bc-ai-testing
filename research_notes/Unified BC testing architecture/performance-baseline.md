# Playwright and execution performance baseline

Audit date: 2026-12-12. Scope is existing source, tests, docs, `data/reports`, `data/screenshots`, and read-only SQLite. No scenario was re-run, no browser was launched, and no Business Central API was called. No speedup is claimed. Where a metric has no recorded number, the status is **not instrumented** or **not present in artifacts**.

Filesystem times below are UTC from `stat` mtime/ctime. They are not application timers.

## How is the browser created, authenticated, reused, and closed? Is the context persistent? Where is session state stored?

### Takeaway

Each Playwright plan step starts a new headless-or-headed Chromium, opens one non-persistent page, runs that step’s action list, and closes the browser. The adapter never loads or saves a browser session. Web-client sign-in is not implemented.

### Cited Findings

- `PlaywrightAdapter.execute` imports Playwright, then enters `async with async_playwright()`, calls `chromium.launch(headless=...)`, `browser.new_page()`, and `page.goto(url, wait_until="domcontentloaded")`. After the action loop it calls `browser.close()`. The `async with` then ends. Launch options are only the headless flag. There is no `launch_persistent_context`, `new_context`, `storage_state`, `user_data_dir`, cookie jar, or video/trace. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 49–72 and 94–105
- The headless flag is `Settings.bc_playwright_headless` (env `BC_PLAYWRIGHT_HEADLESS`, default `True`). The URL is `params["url"]` or `Settings.bc_web_client_url`. — [settings.py](src/bc_ai_testing/config/settings.py) lines 64–65; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 29–30 and 68–72
- `config/default.yaml` sets `playwright.default_timeout_ms: 30000` and `playwright.screenshot_on_failure: true`. Those keys are not fields on `Settings` and are not read by the adapter. The adapter never calls `set_default_timeout`. — [default.yaml](config/default.yaml) lines 28–31; [settings.py](src/bc_ai_testing/config/settings.py) lines 64–65
- Supported action types are `click`, `fill`, `press`, `wait_for`, `navigate`, `screenshot`, and `expect_text`. There is no `login`, `storage_state`, or cookie action. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 114–150
- `ExecutionEngine` constructs one `PlaywrightAdapter` for the process, but the adapter keeps no browser field. `execute_plan` calls `adapter.execute` once per step inside a serial `for` loop. The next step therefore launches another browser. — [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 48–56 and 66–104
- Within one step, actions share the same `page`. The browser is not launched per action. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 94–105
- Browser authentication is absent. Entra client-credentials (`entra_auth.py`) is used by sandbox discovery and the Admin Center client, not by `PlaywrightAdapter`. The warehouse smoke scenario’s precondition text says “User can sign in to the BC web client”; the step actions are only `screenshot` and `wait_for` on `body`. — [pick_ui_smoke.yaml](scenarios/warehouse/pick_ui_smoke.yaml) lines 10–22; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 1–16
- The only in-memory cross-step bag is `AdapterContext.variables` / `last_output`. It is not a browser context. — [base.py](src/bc_ai_testing/adapters/base.py) lines 19–24
- `SafetyGate.write_session` wraps the Playwright call when the step is mutating. That is a write-permit scope, not a browser profile. — [architecture.md](docs/architecture.md) lines 75–75; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 66–66
- `data/interactive_sessions.db` (20,480 bytes) has table `interactive_approval_sessions` and **0 rows**. Those columns are approval nonces (`session_id`, `nonce`, `operation_fingerprint`, tenant/environment/company, `expires_at`, `consumed_at`), not cookies or `storage_state`. — read-only query of [interactive_sessions.db](data/interactive_sessions.db); schema in [approval_session.py](src/bc_ai_testing/core/approval_session.py) lines 22–37
- The unit test `test_playwright_adapter_mutation_without_gate_blocked` returns a safety-gate error before Playwright is imported. No test launches Chromium, saves storage state, or asserts reuse. — [test_safety_p03.py](tests/unit/test_safety_p03.py) lines 414–433
- Delivery-batch YAML does not use the adapter’s `actions` list. `purchase.delivery_batch.db_f_inspect` and `db_a01` pass `params.action` (singular) and, in one step, `capture_screenshot: true`. The adapter reads only `params["actions"]` and defaults a missing list to `[]`. An empty action list is treated as mutating (fail closed). — [delivery_batch_db_f_inspect.yaml](scenarios/purchase/delivery_batch_db_f_inspect.yaml) lines 19–52; [delivery_batch_db_a01.yaml](scenarios/purchase/delivery_batch_db_a01.yaml) lines 18–50; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 37–39; [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 61–69
- Screenshot files written by the adapter would be named `{step_id}_{index}.png` under `data/screenshots`. None of the on-disk DB-A13 names match that pattern, and the adapter never writes `.snapshot.yml` or `.snapshot.txt`. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 137–140

### Inferences

- The browser context is not persistent. Each step’s context exists only between `chromium.launch` and `browser.close` in that call.
- A signed-in Business Central page in historical snapshots was produced outside this adapter. The adapter itself would `goto` the configured URL with an empty profile.
- Delivery-batch scenario YAML, as written, would not replay the click/confirm sequence described in the DB-A13 report, because those steps do not supply `actions`.

### Gaps

- No stored browser profile, HAR, or cookie file was found, so the external tool’s user-data directory is unknown.
- Whether `browser.new_page()`’s implicit context was ever given extra Playwright options cannot be answered beyond the source: the call passes no options.

## Are timings recorded for browser initialization, authentication, screenshot capture, DOM/accessibility inspection, AI reasoning, individual browser actions, verification, total scenario duration, and Computer Use fallback?

### Takeaway

The only timers in code are a per-step wall clock around the whole adapter call and a run-level `started_at`/`finished_at`. Neither has a saved row. Every phase in the question list is **not instrumented**.

### Cited Findings

- Step timing: `datetime.now(timezone.utc)` is taken immediately before `adapter.execute` and immediately after. `duration_ms` is the integer millisecond difference. That interval includes launch, navigation, every action, and browser close. It does not include approval checks before the timer or assertion evaluation after it. — [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 97–118
- `StepResult` has `started_at`, `finished_at`, and `duration_ms`. `TestRun` has `started_at` and `finished_at` and does **not** have `duration_ms`. — [execution.py](src/bc_ai_testing/models/execution.py) lines 39–45 and 69–70
- Run wall clock is set in `execute_plan` before and after `execution.execute`, then saved on `test_runs.started_at` / `finished_at` and inside `payload_json`. — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 220–232; [repository.py](src/bc_ai_testing/storage/repository.py) lines 178–200; [database.py](src/bc_ai_testing/storage/database.py) lines 33–43
- The Markdown report prints step `Duration: {n} ms` only when `duration_ms` is not None, plus run started/finished timestamps. `reports/generated` does not exist. No file under `data/reports` contains `Duration:` or `duration_ms`. — [generator.py](src/bc_ai_testing/reporting/generator.py) lines 56–73
- Screenshot handling stores a path string only (`result["screenshot"]`). No elapsed time. `page.screenshot(path=...)` is called with no `full_page` argument (Playwright’s own default is viewport-only; this code does not request a full-page capture). — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 137–140
- Action results store `type`, optional `screenshot` or `actual` text, and `ok: True`. No per-action timestamp. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 125–153
- `VerificationEngine.evaluate_step` compares assertion paths in process and returns outcomes. It does not record time. — [verification_engine.py](src/bc_ai_testing/core/verification_engine.py) lines 18–26
- There is no DOM or accessibility snapshot method in `src/`. There is no LLM client. A repo search of `src` and docs found no `computer use`, `storage_state`, `perf_counter`, or duration field other than the step/run clocks above.
- `data/bc_ai_testing.db` (61,440 bytes), opened `mode=ro` with `PRAGMA query_only=ON` (stdlib `sqlite3`, no package installed): tables `approval_requests` (0), `reports` (0), `test_plans` (3), `test_runs` (0). Zero payloads mention `duration_ms`. Zero runs, so `started_at`/`finished_at` have no values. — [bc_ai_testing.db](data/bc_ai_testing.db)
- No `logs/` or `data/logs/` directory.

Phase status:

- Browser initialization: **not instrumented** (folded into step `duration_ms` if a run were saved; none has been).
- Browser authentication: **not instrumented** (no browser auth function).
- Screenshot capture: **not instrumented**.
- DOM/accessibility inspection: **not instrumented** in product code.
- AI reasoning calls: **not instrumented** (no in-process LLM call).
- Individual browser actions: **not instrumented**.
- Verification: **not instrumented**.
- Total scenario duration: code can persist run start/finish and step `duration_ms`, but **not present in artifacts** (0 `test_runs`, no generated reports, historical Markdown has no duration lines).
- Computer Use fallback: **not instrumented** (no code path and no counter).

### Inferences

- A future run through `execute_plan` would persist one duration per step and two timestamps per run, still without a breakdown of launch vs. navigation vs. screenshot vs. assertions.
- Historical DB-A13 / P1.3c write-ups were not produced by `ReportGenerator`, so they never received those fields.

### Gaps

- No live run was performed, so the step timer’s typical magnitude is unknown.
- External agent/MCP time spent deciding the next click is outside this process and is not logged here.

## What quantitative evidence exists in historical reports, logs, SQLite, and screenshot filenames, including DB-A13 / 26KPO0491?

### Takeaway

SQLite has three draft plans and zero executed runs. The only numeric performance-adjacent evidence is filesystem timestamps and sizes for the DB-A13 capture set. Those timestamps are not a measured scenario duration. P1.3c UI files named in a report are not on disk.

### Cited Findings

- DB-A13 report states overall **PASS** for enabling delivery batches on PO `26KPO0491` in sandbox `FQ_08122026` / company `NEW MASQ-KSA`, executed through the Business Central UI and described as Playwright. The step table records PASS/FAIL only. It has no milliseconds. — [db-a13-26KPO0491-execution-report.md](data/reports/db-a13-26KPO0491-execution-report.md) lines 1–27 and 99–111
- Before/after JSON records business fields (`lastModifiedDateTime` `2026-12-07T12:48:26.307Z` unchanged, 17 lines, qty 207). It has no capture-duration field. — [db-a13-26KPO0491-before.json](data/reports/db-a13-26KPO0491-before.json) lines 1–40
- P1.3c inspection report and JSON list three PNGs and one snapshot YAML and state inspect-only. They contain no timings. Those four files are **absent** from the repo (recursive name search). — [p1.3c-26KPO0491-ui-inspection.md](data/reports/p1.3c-26KPO0491-ui-inspection.md) lines 18–25; [p1.3c-26KPO0491-ui-inspection.json](data/reports/p1.3c-26KPO0491-ui-inspection.json) lines 25–29
- `test_plans` rows (metadata only; payloads not dumped):
  - `41b71609-50b6-45eb-93ff-d4a91f97cedc`, title `P1.3 Procurement/PPL preparation — purchase.order.receive (NEW MASQ-KSA / FQ_08122026)`, status `draft`, `created_at` = `updated_at` = `2026-12-12T06:34:57.966322+00:00`, payload length 1,523.
  - `e84b9865-7510-4abb-8fd3-75dd1b3a7a90`, title `P1.3b Delivery Batch UAT — DB-A01 (draft, no write)`, status `draft`, `2026-12-12T06:40:21.118492+00:00`, payload length 2,077.
  - `c2e5d27f-b3a2-4d62-84cf-96d07fc0df77`, title `P1.3c Draft — existing PO Delivery Batch inspect (26KPO0491)`, status `draft`, `2026-12-12T06:48:00.103991+00:00`, payload length 2,186.
  - Substring counts inside `payload_json`: `duration_ms` 0, `started_at` 0, `finished_at` 0, `playwright` 2, `screenshot` 1.
  - — read-only query of [bc_ai_testing.db](data/bc_ai_testing.db)
- `scripts/db_a13_capture_po_state.py` writes the before/after JSON. A search of that script found no timing, screenshot, or Playwright usage. — [db_a13_capture_po_state.py](scripts/db_a13_capture_po_state.py)
- `docs/architecture.md` describes the AI client, orchestrator, and Playwright adapter. It does not mention performance, timeouts, or browser reuse. — [architecture.md](docs/architecture.md) lines 10–34
- No log directory and no `reports/generated` directory. `reports` table row count is 0.

### Inferences

- DB-A13’s UI pass was not stored as a framework `test_run`. The three plans were saved as drafts earlier the same morning (06:34–06:48 UTC) and were not executed through `execute_plan`.
- Quantitative “baseline numbers” for speed do not exist. The artifact record supports a file inventory and a filesystem time span only.

### Gaps

- Log files that might have contained external-tool timings are not in the workspace.
- Plan payloads were not printed, so the one `screenshot` mention and two `playwright` mentions were not mapped to a specific plan id beyond the LIKE counts.
- P1.3c screenshot bytes and timestamps cannot be measured because the files are absent.

## How many screenshot and snapshot files exist per known run, and what do sizes and timestamps imply?

### Takeaway

One on-disk run, DB-A13, has 7 PNGs, 3 YAML snapshots, and 1 text snapshot (11 files, 2,280,359 bytes). Their mtimes span **426.615 seconds** (2026-12-12T06:57:15.504Z through 2026-12-12T07:04:22.118Z). That span is a last-write window, not an instrumented duration. The P1.3c run has a report and zero files.

### Cited Findings

DB-A13 directory listing of [data/screenshots](data/screenshots), sorted by mtime. SHA-256 is the first 16 hex characters. ctime is Windows creation time.

- `db-a13-01-before-po.snapshot.yml` — 298,043 bytes, 3,899 lines, sha256_16 `355dfbf31546bafe`, mtime `2026-12-12T06:57:15.504Z`, ctime `2026-12-12T07:04:38.080Z`
- `db-a13-01-before-po.png` — 176,465 bytes, sha256_16 `f40f0a093551db03`, mtime `2026-12-12T06:57:19.699Z`, ctime `2026-12-12T07:04:38.060Z`
- `db-a13-01-before-po.snapshot.txt` — 419,807 bytes, 3,906 lines, sha256_16 `f7a0f33ece92b426`, mtime `2026-12-12T06:57:25.048Z`, ctime `2026-12-12T06:57:28.003Z`
- `db-a13-01-before-menu.png` — 176,465 bytes, sha256_16 `f40f0a093551db03`, mtime `2026-12-12T06:57:35.463Z`, ctime `2026-12-12T07:04:38.040Z`
- `db-a13-02-enable-confirm.snapshot.yml` — 298,527 bytes, 3,909 lines, sha256_16 `0200104273308f47`, mtime `2026-12-12T06:57:39.596Z`, ctime `2026-12-12T07:04:30.963Z`
- `db-a13-02-enable-confirm.png` — 179,162 bytes, sha256_16 `587264b68adfdd01`, mtime `2026-12-12T06:57:41.425Z`, ctime `2026-12-12T07:04:38.096Z`
- `db-a13-03-after-enable.snapshot.yml` — 290,857 bytes, 3,811 lines, sha256_16 `62e23e231b8e9ffb`, mtime `2026-12-12T06:58:28.799Z`, ctime `2026-12-12T07:04:30.963Z`
- `db-a13-03-batch-list.png` — 79,224 bytes, sha256_16 `3cfb0a9e3e240e0c`, mtime `2026-12-12T06:58:45.889Z`, ctime `2026-12-12T07:04:38.110Z`
- `db-a13-04-batch1-card.png` — 103,825 bytes, sha256_16 `94ce33fdb811c542`, mtime `2026-12-12T07:00:22.192Z`, ctime `2026-12-12T07:04:38.127Z`
- `db-a13-05-second-enable-disabled.png` — 174,209 bytes, sha256_16 `c5ca52d2f172dc48`, mtime `2026-12-12T07:03:08.499Z`, ctime `2026-12-12T07:04:38.144Z`
- `db-a13-final-batch-list.png` — 83,775 bytes, sha256_16 `f9f32b3e8ae9c6a0`, mtime `2026-12-12T07:04:22.118Z`, ctime `2026-12-12T07:04:37.914Z`

Counts for this run: **7 PNG** (973,125 bytes), **3 YAML** snapshots (887,427 bytes), **1 TXT** snapshot (419,807 bytes). The execution report’s screenshot table lists the 7 PNGs and does not list the snapshot files. — [db-a13-26KPO0491-execution-report.md](data/reports/db-a13-26KPO0491-execution-report.md) lines 99–109

`db-a13-01-before-po.png` and `db-a13-01-before-menu.png` have the same byte length and the same SHA-256 prefix. The report describes them as different screens (PO vs. menu).

Observed mtime gaps between successive files (seconds, rounded to 0.1): 4.2, 5.3, 10.4, 4.1, 1.8, 47.4, 17.1, 96.3, 166.3, 73.6. Largest gaps sit before the batch-list PNG, the batch card, the second-enable PNG, and the final list PNG.

Most PNG/YAML **creation** times cluster at `07:04:30Z`–`07:04:38Z`, after their mtimes. The `.snapshot.txt` creation time (`06:57:28Z`) is about 3 seconds after its own mtime.

The text snapshot header records a page title for Purchase Order `26KPO0491`, a console line `Console: 17 errors, 6 warnings`, and a YAML tree with `[ref=…]` and `[box=x,y,w,h]`. It does not contain a duration. — [db-a13-01-before-po.snapshot.txt](data/screenshots/db-a13-01-before-po.snapshot.txt) lines 1–8

P1.3c named files, all absent: `p1.3c-26KPO0491-01-entra-signin.png`, `p1.3c-26KPO0491-02-po-header.png`, `p1.3c-26KPO0491-03-delivery-batches-menu.png`, `p1.3c-26KPO0491-snapshot.yml`. Count on disk: **0 screenshots, 0 snapshots**.

No other PNG, YAML snapshot, or `{step_id}_{index}.png` files were in `data/screenshots`.

### Inferences

- The mtime window (~7.1 minutes from first snapshot to final PNG) is consistent with a single manual or agent-driven capture session that wrote files over that interval. It includes whatever the operator or agent did between saves. It must not be quoted as scenario execution time.
- The later ctime cluster is consistent with those files being copied into `data/screenshots` around 07:04:38Z while preserving earlier mtimes. ctime is a poor capture clock for this set.
- Identical hashes mean the “before menu” PNG is a duplicate of the “before PO” PNG on disk, whatever the report labels say.

### Gaps

- No per-step start/stop was written beside the files, so gaps between mtimes cannot be assigned to browser launch, click, dialog, or AI think time.
- P1.3c file sizes and times are not recoverable from the remaining report text.

## How many AI/LLM calls does a scenario path make (planner, investigator, oracle)? Are durations stored?

### Takeaway

An in-process scenario execution makes **zero** LLM calls. There is no planner module, no investigator module, and the outcome oracle is a non-AI probe whose default implementation returns immediately. Durations for AI calls are **not instrumented** because the calls do not exist in this code.

### Cited Findings

- `src/` has no `planner` or `investigator` module. A search for `openai`, `anthropic`, and `llm` in Python sources hits only a denylist of untrusted approval channels (`mcp`, `agent`, `ai`, `assistant`, `llm`, `cli`, `shell`, `cursor`, `claude`) in the approval manager. — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) line 31
- Architecture places the AI client **outside** the process: it talks to the MCP server, which calls the orchestrator. The framework does not count or time those client turns. — [architecture.md](docs/architecture.md) lines 10–34
- `execute_plan` calls `ExecutionEngine.execute`, then `VerificationEngine.build_report`, then `ReportGenerator.generate`. None of those call a model. — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 229–240
- `OutcomeOracle.verify` is an abstract probe used when resolving an `IN_FLIGHT` approval, not on the normal execute path. `UnavailableOutcomeOracle` returns `UNKNOWN` with a fixed evidence dict and does not record elapsed time. `StaticOutcomeOracle` is a test double. — [outcome_oracle.py](src/bc_ai_testing/core/outcome_oracle.py) lines 47–57 and 95–116; CLI wires the unavailable oracle at [cli.py](src/bc_ai_testing/cli.py) lines 250–251
- `VerificationEngine` is deterministic path/operator comparison, not a model. — [verification_engine.py](src/bc_ai_testing/core/verification_engine.py) lines 18–26

### Inferences

- Any “AI reasoning” time during DB-A13 lived in the external agent session that drove the browser. This repository has no call count and no latency for that session.
- Adding a planner or investigator later would be new instrumentation, not a missing reader for an existing metric.

### Gaps

- The number of external model turns the agent used while capturing DB-A13 is **unknown**. Transcripts outside this repo were not used as evidence.

## What is the Computer Use fallback path, and how often did historical runs use it?

### Takeaway

There is no Computer Use fallback in this codebase. Historical frequency is **unknown**. DB-A13 files show accessibility snapshots were saved alongside PNGs; that is evidence of a snapshot-producing browser tool, not a recorded fallback counter.

### Cited Findings

- Search of the repo for `computer use`, `Computer Use`, `cursor-computer`, `launch_persistent`, and `storage_state` in Python, Markdown, YAML, and JSON returned no matches.
- `PlaywrightAdapter` has no fallback branch. An unknown action type raises `ValueError`. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 149–150
- The DB-A13 `.snapshot.txt` is a page header plus a YAML accessibility tree (`[ref=…]`, `[cursor=pointer]`, `[box=…]`). The three `.snapshot.yml` files are the same style of tree without that header. The product adapter does not write these files. — [db-a13-01-before-po.snapshot.txt](data/screenshots/db-a13-01-before-po.snapshot.txt) lines 1–8; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 137–140
- The execution report says the enable was done in the Business Central UI “(Playwright)” and lists the seven PNGs. It never says Computer Use, fallback, or a retry count. — [db-a13-26KPO0491-execution-report.md](data/reports/db-a13-26KPO0491-execution-report.md) lines 14–14 and 99–109
- No log line, SQLite column, or filename encodes a fallback event. `test_runs` count is 0.

### Inferences

- A fallback rate cannot be computed. Zero is the count of **coded** fallback invocations, not a measurement of what an external agent did.
- Bounding boxes in the snapshot text are element boxes in the accessibility dump. They are not a Computer Use click log.

### Gaps

- Whether the external session ever switched from snapshot actions to pixel/coordinate Computer Use is **unknown**. The artifacts do not say.

## Which code paths would need instrumentation to measure the listed metrics?

### Takeaway

Step and run wall clocks already exist but have never been persisted for a real run. Every finer metric needs new timers at the call sites below. Several metrics have no function to wrap until a feature is added.

### Cited Findings

- Browser initialization: time `chromium.launch` and `browser.new_page` at [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 67–71, separately from `page.goto` at line 72 and `browser.close` at line 105. Today they sit inside the single step timer at [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 97–107.
- Browser authentication: no function. A timer would have to be added with a new sign-in or `storage_state` load. API token acquisition in `entra_auth.py` is a different channel and is also untimed.
- Screenshot capture: time `page.screenshot` at [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 137–140. `screenshot_on_failure` in [default.yaml](config/default.yaml) line 31 is unused, so a failure-screenshot metric would also require implementing that hook.
- DOM/accessibility inspection: no product method. Historical snapshots were written outside the adapter. A metric needs a new snapshot call (and a writer distinct from `{step_id}_{index}.png`).
- AI reasoning: no in-process client. Measuring it means timing the external MCP/client boundary, which [architecture.md](docs/architecture.md) lines 10–16 places outside `ExecutionEngine`. There is nothing in-repo to decorate.
- Individual browser actions: time each branch inside `_run_action` at [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 127–147 and store elapsed time on `action_results` (currently `type` / `ok` only).
- Verification: time `VerificationEngine.evaluate_step` at [verification_engine.py](src/bc_ai_testing/core/verification_engine.py) lines 18–26. The step timer stops before this call — [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 104–118.
- Total scenario duration: persist the existing run timestamps ([orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 225–232) and add an explicit run `duration_ms` if a single number is required. `TestRun` does not have that field — [execution.py](src/bc_ai_testing/models/execution.py) lines 69–70. Reporting already prints step `duration_ms` when present — [generator.py](src/bc_ai_testing/reporting/generator.py) lines 72–73.
- Computer Use fallback: no branch exists. A counter can be added only after a fallback function exists. Filename/SQLite evidence cannot backfill it.

### Inferences

- The smallest change that matches current design is to keep the existing step `duration_ms` and add nested timers inside `PlaywrightAdapter.execute` / `_run_action`. Planner, investigator, DOM snapshot, browser login, and Computer Use cannot be measured by wrapping current functions; those functions are missing.
- Until a run is actually saved, even the existing step timer produces no baseline number.

### Gaps

- No instrumentation design was implemented in this audit. Exact field names for a future schema were not chosen.

## Which concrete bottlenecks are visible in code?

### Takeaway

The structural costs that are actually in the source are: a new Chromium per Playwright step, no browser-context reuse, no stored login, and strictly serial steps. “New browser per action”, “full-page screenshot every step”, and “serial AI calls” are **not** what this code does. None of these structures has a measured millisecond cost.

### Cited Findings

- **New browser per step, then close.** `chromium.launch` and `browser.close` are inside `execute`, and the engine calls `execute` once per step. There is no process- or run-level browser cache. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 67–71 and 105; [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 66–104
- **No context reuse and no session restore.** `new_page()` is called with no stored state, so every step repeats navigation from a clean profile. Sign-in cost, if a human or external tool paid it during DB-A13, is not avoided by the adapter. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 71–72
- **Serial steps.** The engine `await`s each step before starting the next and stops the plan on the first failure. — [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 66–116
- **Not a per-action browser.** The action `for` loop reuses `page`. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 94–100
- **Not a full-page screenshot on every step.** A PNG is taken only when an action’s `type` is `screenshot`, and `full_page` is not set. `screenshot_on_failure: true` is unused configuration. The warehouse smoke scenario does request one screenshot action, then a `wait_for`. — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 137–140; [default.yaml](config/default.yaml) lines 28–31; [pick_ui_smoke.yaml](scenarios/warehouse/pick_ui_smoke.yaml) lines 20–22
- **Not serial in-process AI calls.** The execute path does not call a model between actions. — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 229–237; [outcome_oracle.py](src/bc_ai_testing/core/outcome_oracle.py) lines 95–116
- **Scenario/adapter mismatch (correctness, with a performance consequence if those YAML files are executed as-is).** Empty `actions` still enters the Playwright context after the mutating-step gate and would launch Chromium, `goto` the URL, run zero actions, and close. — [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 61–69; [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 37–39 and 67–105
- **Large historical snapshots, untimed.** Three accessibility YAML files are 3,811–3,909 lines and about 284–292 KB each, plus a 419,807-byte text snapshot. The product code has no snapshot step, so this cost is evidence from the external capture, not from `PlaywrightAdapter`. — [data/screenshots](data/screenshots) file sizes recorded above
- **Duplicate PNG.** Two “different” DB-A13 screenshots are the same bytes (`f40f0a093551db03`, 176,465 bytes), so one labeled capture added no new pixels.

### Inferences

- The dominant in-code cost for a multi-step UI scenario, once the YAML actually supplies `actions`, is repeating browser startup and an unauthenticated `goto` on every step. That is a structural cost only. No launch-time sample exists.
- Optimizing full-page screenshots or in-process LLM chains would not change current behavior, because those patterns are not implemented.
- DB-A13’s ~427 second mtime span cannot be attributed to the per-step launch pattern. Those files were not named by the adapter.

### Gaps

- No trace, HAR, or Playwright video exists, so network vs. browser-startup vs. BC client render time cannot be split.
- `chromium.launch` duration on this machine was not measured, by constraint (no browser launch).
