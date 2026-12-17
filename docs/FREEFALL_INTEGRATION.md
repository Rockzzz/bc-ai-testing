# Freefall integration: investigation and design

Status (16 Dec 2026): **read-only proof of concept built, unit-tested with mocks, and run live
against the sandbox.** A first UI-vs-API value check passed, with the screen read by Claude and the
verdict decided by the framework (section 10b). Freefall 0.2.0 is installed at
`C:\Users\<user>\tools\freefall`, pinned to the audited commit `4367cb8` (MIT). No model has
received a frame.

## 1. Summary

Freefall can **look** at a Windows desktop and answer questions about it today. It
cannot yet **drive** a Windows desktop reliably, and its own project says so.

| Question | Answer |
|---|---|
| Can we observe the BC screen through Freefall MCP on Windows? | Yes. `freefall_observe` returns a JPEG of the whole primary display. |
| Can it read field values as text? | No. MCP returns pixels only. `freefall_decide` answers yes/no, choice or score questions. It does not extract text. |
| Can it click and type in BC on Windows? | Not usefully. Drive mode is refused on Windows. Background mode needs the separate Rust client, blocks Ctrl/Alt shortcuts, and posts window messages that Chromium/WebView2 often ignore. |
| Has the Windows path run on a real machine? | No. The Windows client README says the `src/win/` backends have only been type-checked, and the Windows MCP-bridge test is skipped as a "known gap". |
| Does BC data leave the machine? | Yes, unless local models are used. Each `decide` call and each planning turn sends screenshots to the configured cloud model. |

**Recommendation.**

1. Integrate Freefall now as a **read-only visual verification layer**: observe, decide, evidence.
2. Navigation and data reading stay with what we already have: URLs from `bc_ui/urls.py`, exact values from the BC API and the `window.__bc` Playwright helper.
3. Do **not** build desktop writes on Freefall until Windows drive mode exists upstream and has run on a real desktop. Re-evaluate at the next Freefall release.

Decisions taken for the proof of concept are in section 12.

## 2. What Freefall is

- A Python "brain" (`src/freefall/`): planner, safety gate, task store and MCP server.
- Native clients that capture the screen and post input:
  - `app/`: Swift, macOS. This is the mature one.
  - `clients/windows`: Rust, `freefall-windows.exe`.
  - `clients/linux`: Rust.
- Clients connect to the brain over a loopback WebSocket (`ws://127.0.0.1:8765/v1/session`).
- `freefall mcp` is a thin bridge. It forwards each tool call to a running `freefall serve` brain over a token-protected loopback port. If no brain or no client is connected, it creates a local session that captures with `mss` and allows **dry-run only**.

## 3. MCP tools (verified from `src/freefall/mcp/__init__.py`)

| Tool | Parameters | Returns | Notes |
|---|---|---|---|
| `freefall_observe` | none | text JSON `{seq, label, mode, tasks}` plus image content (base64 JPEG) | Whole primary display, max edge 1280 px. Sends nothing to a model. No element table, no window title, no text. |
| `freefall_run_task` | `text: str`, `mode: "dry-run"\|"background"\|"drive"\|"guide"` (optional), `provider`, `decider` (optional) | `{task_id, ...}` | Model-planned. Provider and decider must be in the user's Freefall config allowlist. Max 120 s, 6 turns by default. Raises "busy" while another task runs. |
| `freefall_task_status` | `id: int` | `{task_id, title, state, notes, origin}` | `state` is active, queued, done or stopped. The outcome is in `notes`. An ID from before a reconnect is "unknown task". |
| `freefall_tasks` | none | list of the above | |
| `freefall_act` | `lines: list[str]` | list of strings, one per line, e.g. `"click 10 20 (refused: guide mode never acts)"` | Line grammar in `commands.py`: `click X Y`, `type "text"`, `press ctrl+s`, `scroll`, `point "..."`, `press #N` (element). Coordinates are JPEG pixels. Every line goes through the safety gate, and the batch stops at the first refused line. |
| `freefall_point` | `instruction: str` | list of strings | One mouse step through the optional "Dexter" pointer model. Needs `FREEFALL_POINTER` and a client bound to one app. Not usable here. |
| `freefall_decide` | `questions: [{name, kind: "predicate"\|"choice"\|"score", instructions, options?, levels?}]` | `[{name, kind, probability?, choice?, probabilities?, score?, confidence?, backend, latency_ms}]` | Sends the latest frames to the decider model (default `openai:gpt-6-luna`). Acts on nothing. |
| `freefall_stop` | none | `{stopped: true}` | Cancels the task and pending commands. |
| `freefall_set_mode` | `mode` | `{mode}` | Only while idle, and only modes the connected client offered. Drive also needs consent that only the owning app or `drive_allowed=true` in the brain's config can grant. |

Errors come back as tool errors with plain text, for example `busy, stop the active task first`, `no screen frame`, `mode unavailable on this client` or `drive requires explicit app consent`.

## 4. Windows support matrix

| Capability | Python-only `freefall mcp` | With `freefall serve` + `freefall-windows` |
|---|---|---|
| Screen capture | `mss`, whole display | Windows.Graphics.Capture. Full screen, or Private mode bound to one app's windows. |
| UI Automation element table | none | Private mode only. Capped at 150 elements, 3000 nodes walked, values ≤200 chars. |
| Password fields | n/a | Never read and never acted on by element. |
| Dry-run | yes, the only mode | yes, the default |
| Guide (show, never act) | no | yes |
| Background (UIA patterns + PostMessage) | no | yes, with `--private APP`. Modifier shortcuts refused. |
| Drive (SendInput) | no | **refused** (`clients/core/src/runner.rs`, TODO: no consent flow, never run on real Windows) |
| Session lifetime | the MCP process | One-shot: `--text ... --seconds N` (default 30 s). MCP silently falls back to the local dry-run session between runs. |
| Esc-twice kill switch | hook in the CLI loop only | yes, except while an elevated window has focus |
| Real-machine testing | MCP bridge test skipped on Windows | backends type-checked only |

**BC specifically.**

- **BC web client in Edge or Chrome.** Chromium exposes UIA, so names should appear. But BC grids exceed the 150-element cap, and Chromium handles posted mouse and key messages unreliably.
- **BC Windows desktop app (WebView2 shell).** Likely worse. The content belongs to `msedgewebview2.exe`, not the bound process, so the pid binding may filter it out. This is inferred from the code, not tested.

## 5. Freefall safety model, and what it does not cover for BC

What it does:

- Every mutating line passes a gate in four steps:
  1. A hard deny for dangerous shell text.
  2. Always-confirm key combos.
  3. A decider risk score on the current frame (threshold 0.6, 2.5 s timeout, offline heuristic fallback).
  4. A floor: a target named with a risk word always asks.
- Risk words are hard-coded (`decide/local.py`) and include post, pay, payment, delete, remove, submit, send, purchase and transfer. A BC "Post" or "Delete" button hits the floor.
- The headless Windows client **denies every confirmation** (`ConfirmPolicy::Deny`). Risky clicks are therefore blocked, not merely confirmed.
- MCP callers cannot turn confirmations off, cannot pick a model outside the user's allowlist, and cannot grant themselves Drive.
- Kill switches: Esc twice within 1 s, `freefall_stop`, or closing the client. One acting agent per computer (`~/acting.lock`).

What it does not do, and what we must do ourselves:

- It knows nothing about BC environments or companies. It cannot tell sandbox from Production.
- The gate is not extensible. There is no config for custom deny words such as "Release" or "Send Approval Request", and "Release" is not a risk word.
- `FREEFALL_CONFIRMATIONS=false` or `drive_allowed` in the **brain's** environment weakens it. Our launcher must start the brain with a controlled environment.
- Full-screen capture sends everything visible (email, Teams, other tenants' tabs) to the model.

## 6. Fit with our framework

Our framework already has the right shape. Very little needs to change in `core/`.

| Existing piece | How the adapter uses it |
|---|---|
| `engine_selector._OPTIONAL_FLAGS["computer_use"]`, `Settings.enable_computer_use` (default false) | The adapter registers as engine `computer_use`. It is off unless `ENABLE_COMPUTER_USE=true`. The existing test that `computer_use` is not built by default stays green. |
| `result_contract.classify_executed_step` | A UI step that mutates is `UNKNOWN` until an independent read. A click is never a business pass. |
| `ExecutionEngine`: `output.mode == "planned"` or `NOT_RUN` → not a pass | A Freefall dry-run task returns `mode: planned`, so it is reported as NOT_RUN, never PASSED. |
| `business_verification.apply_independent_read` | A `bc_api` read with `verification_source: independent_read` confirms the business outcome, exactly as today. |
| `SafetyGate.write_session`, approvals, write permit, posting/irreversible/destructive switches | Any acting step goes through `_write_session` like Playwright. |
| `PolicyEngine.READONLY_UI_ACTION_TYPES` | Gains only the genuinely read-only `cu_*` types (observe, decide, expect, screenshot). The policy logic itself is not changed or weakened. |

Placement: a new `AdapterType.COMPUTER_USE = "computer_use"` and a package `src/bc_ai_testing/adapters/freefall/`. Playwright, BC API and AL adapters are untouched.

Small changes to shared code, all additive:

- `ExecutionEngine` builds the adapter only when `ENABLE_COMPUTER_USE=true`.
- `ExecutionEngine` reports a step as BLOCKED when an adapter returns `output.blocked = true`. No existing adapter sets it.
- The report generator adds a "Verification Layers" section and a `hybrid_verdict` key to the JSON.
- `pages.yaml` gains `item_card` (30) and `item_list` (31).

## 7. Architecture

```text
Scenario YAML ──► TestOrchestrator ──► ExecutionEngine
                                        │
             ┌──────────────┬───────────┼──────────────┬─────────────┐
             ▼              ▼           ▼              ▼             ▼
          bc_api       playwright   computer_use    al_test      al_runner
        (API layer)    (DOM layer)   (Freefall)    (AL layer)
                                        │ MCP stdio (separate venv / MSI)
                                        ▼
                                  freefall mcp ──► freefall serve ──► freefall-windows
```

Files. This is fewer than the brief suggested: the extra modules would be thin wrappers with nothing to hold.

| File | Holds |
|---|---|
| `adapters/freefall/client.py` | `FreefallClient`. Wraps only `freefall_observe`, `freefall_decide` and `freefall_stop`; every acting tool is refused before it is sent. Per-call timeout; on timeout or cancel it calls `freefall_stop`. `StdioTransport` starts `freefall mcp` with an allowlisted environment (`build_child_env`). Tests inject a fake transport. |
| `adapters/freefall/adapter.py` | `FreefallAdapter(BaseAdapter)`. Validates the step, runs its `actions`, checks Freefall's mode before and after, saves evidence locally, and returns `AdapterResult`. |
| `adapters/freefall/guard.py` | Fail-closed checks: sandbox URL builder, window title check, model-egress check, question building, thresholds. |
| `core/hybrid_verdict.py` | Maps step results to the report labels in section 9. Pure function, used by the report generator. |
| `tests/unit/test_freefall_adapter.py` | 43 mocked-MCP tests (section 10). |

### Step actions (`adapter: computer_use`)

Every action is read-only, and the policy's read-only list is kept equal to them by a test.

| Type | What it does | Sends a frame to a model? |
|---|---|---|
| `cu_observe` | `freefall_observe`, then saves the JPEG under `data/screenshots/freefall/` with its SHA-256, `seq`, `label` and `mode`. Runs only after `cu_window_title` has verified one browser hwnd. The foreground hwnd and title are read again immediately before the shot and again before the file is written. If they no longer match, the step is BLOCKED and the file is not written. | No |
| `cu_window_title` | Enumerates visible top-level windows with Win32. Exactly one browser (Edge, Chrome, Brave, Firefox) must have both `company_marker` (e.g. `(NEWMKS)`) and every `expect_in_title` text (the record No.) in its title. Process name alone is not enough. More than one match is BLOCKED. With `bring_to_front: true` it asks Windows to raise that hwnd (no keys or clicks). `SetForegroundWindow`'s return value is ignored: the foreground hwnd and title are read again and must be the window just selected. Browser titles for BC carry no product name. The Item List title does not include the item number. It polls up to `wait_ms`. Error messages never include the title. | No |
| `cu_open_url` | Takes `page` (alias or ID) and `filters`, builds the URL from `BC_WEB_CLIENT_URL` in **view mode**, and opens it in the default browser. Before opening, it checks that the IDs are allowlisted and a sandbox, the host is `businesscentral.dynamics.com`, the path names `BC_ENVIRONMENT`, and the URL company matches. A raw `url` is refused. | No |
| `cu_expect_no_dialog` | Predicate: is a dialog, error or sign-in prompt in front? Anything but a clear "no" blocks the step. | Yes |
| `cu_identify_page` | Choice over `options`. Passes when the choice equals `expected` with confidence ≥ `pass_at`. | Yes |
| `cu_expect` | Predicate: does `field` show `expected`? Or `expected_from`, a dot path into earlier step output such as `item.value.0.inventory`. With `expected_from`, a clear "no" is a **UI/API mismatch**. | Yes |

Acting (`cu_act`, `cu_task`, clicks, typing, `freefall_run_task`, `freefall_set_mode`) is **not implemented and has no switch**. A step with a mutating operation, or any other action type, is BLOCKED before Freefall starts.

Before every action the adapter also checks:

- **Enabled.** `ENABLE_COMPUTER_USE` must be true. The engine selector refuses a disabled engine, and the adapter checks again.
- **Read-only.** The step operation must be read, query, verify, discover or report, and every action must be in the table above.
- **Model egress.** Steps with model questions are BLOCKED while `COMPUTER_USE_MODEL_EGRESS=none` (the default), before Freefall starts.
- **Freefall mode.** Each step observes before and after its actions. A mode other than `dry-run` or `guide` blocks the step.
- **Screen identity.** Use `cu_window_title`, `cu_identify_page` and `cu_expect_no_dialog` in the scenario. The BC environment name is not in the window title, so environment safety rests on `cu_open_url` having opened the sandbox URL.
- **Cancellation.** A call timeout or task cancellation calls `freefall_stop`. Esc twice stays available to the person at the desk.
- **Evidence.** A failed or blocked step tries one more observe and saves `<step>_FAILED.jpg`.

## 8. BC scenarios

The scenarios are designed against existing sandbox records only (`knowledge/sandbox-test-data.md`). None was run.

| Scenario | Read-only POC? | Design | Blockers |
|---|---|---|---|
| **C: Inventory** | **Yes, first** | 1. `bc_api` read an item (inventory, unit cost). 2. `cu_open_url` the Item Card filtered to that item. 3. `cu_identify_page` = Item Card. 4. `cu_expect` "Inventory field shows `{{api.inventory}}`". 5. Report UI/API match or mismatch. | None |
| **D: Delivery batches** | **Yes, second** | Same pattern on 26KPO0491 (inspected read-only before): open the PO, then the Delivery Batches subpage by URL. `cu_expect` per batch ETR value and shipment info, taken from the AL/API reads used in `delivery_batch_db_f_inspect.yaml`. | Delivery batch fields are not on the standard API. Expected values come from the custom API, or from Playwright `bc_read_grid` as the exact source. |
| **B: Purchase order vendor change** | No | Read-only half now: open the PO, compare vendor, lines and payment stages with the API. The write half (change vendor) needs acting. | Windows drive refused. Background PostMessage into Edge is unproven. Even if it works, the change is approved, gated and verified by a `bc_api` independent read. Playwright already does this write reliably today. |
| **A: Sales order create** | No | — | **Conflicts with AGENTS.md rule 3** (use existing records, don't create documents in the shared sandbox). Proposed replacement: edit a line quantity on an existing open sales order, then restore it. That needs your OK and the same acting blockers as B. |

## 9. Hybrid verdict

Three layers, judged independently. A layer that did not run is `NOT RUN`, never a pass.

| Layer | Source | Strength |
|---|---|---|
| UI | `computer_use` steps (`cu_identify_page`, `cu_expect`) and Playwright DOM reads | Freefall: model judgment on pixels. Evidence only. Playwright `__bc`: exact DOM values. |
| API | `bc_api` reads with `verification_source: independent_read` | The business truth for records and fields |
| AL | `al_test` / `al_runner` | Business logic |

Report labels, per scenario:

| Label | When |
|---|---|
| `UI PASS` | Every UI-layer check passed (decide ≥ `pass_at`, or exact DOM match). |
| `API PASS` | Every API assertion passed on an independent read. |
| `AL TEST PASS` | The AL runner reported all tests passed with matching identity. |
| `UI/API MISMATCH` | A UI value check derived from an API value failed (decide ≤ `fail_at`, or a DOM value differs). Both values and the screenshot go in the report. |
| `BLOCKED` | Safety refused, environment or screen identity could not be verified, an unexpected dialog appeared, or Freefall was in the wrong mode. |
| `FAILED` | Engine error or assertion failure not covered above. |

A decide result between `fail_at` and `pass_at` is shown as `UI UNKNOWN`. A scenario is fully passed only when every layer it declares passed. A UI pass alone is never a business pass.

## 10. Proof of concept (read-only): what was built and tested

Built:

- `client.py`, `adapter.py`, `guard.py` and `core/hybrid_verdict.py`;
- engine registration and BLOCKED handling in `ExecutionEngine`;
- the verification-layer section in reports;
- Scenario C: `scenarios/inventory/item_visual_vs_api.yaml`.

`tests/unit/test_freefall_adapter.py` has 43 tests with a fake MCP transport. There is no Freefall, desktop, browser, BC, network or model in any of them. They cover:

- **Client.**
  - Observe parsing.
  - Acting tools never sent.
  - Decide answers read in both FastMCP list shapes.
  - Tool errors and missing images.
  - A timeout calls `freefall_stop`.
- **Child environment.**
  - Only allowlisted variables are inherited.
  - `FREEFALL_*` safety overrides are refused.
  - Cloud keys are refused unless egress is `cloud`.
- **Settings.**
  - Safe defaults: engine off, egress `none`.
  - Comma-separated lists parse from the environment.
- **Guard.**
  - The sandbox URL is in view mode.
  - Six fail-closed URL cases: no URL, wrong host, not a sandbox, not allowlisted, a different environment, a different company.
  - Window title, thresholds, question text, dot paths.
- **Adapter.**
  - Pass with local evidence.
  - UI/API mismatch with a failure screenshot.
  - Inconclusive answer gives ambiguous.
  - Wrong page fails.
  - background/drive mode blocks, before or after the actions.
  - A dialog blocks.
  - A wrong window blocks.
  - Egress `none` blocks model questions but allows observe.
  - Mutating operations, unknown actions, raw URLs and empty steps are blocked before Freefall starts.
  - A disabled engine blocks.
  - Unconfigured Freefall blocks.
- **Engine.**
  - Off by default, built when enabled.
  - A Scenario C-shaped plan gives `UI PASS` + `API PASS` with business verification still `absent`.
  - A mismatch run gives `UI/API MISMATCH` + `API PASS`; a blocked run gives `BLOCKED` + `API PASS`.
- **Policy, verdict, report and scenario.**
  - The policy read-only list equals the adapter's.
  - Hybrid verdict for every label.
  - The report section.
  - Scenario C loads and is read-only.

**Controlled writes.** Not safely supportable on Windows with Freefall 0.2.0:

- drive is refused;
- background is unproven on Chromium;
- the headless client denies all confirmations.

Keep BC writes on Playwright, behind the existing gate.

## 10a. Live sandbox run (16 Dec 2026, egress `none`)

Run with the framework's adapters directly; the steps are read-only, and `run` needs an interactive approval. Environment FQ_08122026, company NEW MASQ-KSA, item IT005662, default browser Brave, already signed in by a person.

| Step | Result |
|---|---|
| Freefall MCP connect (our client, cut-down environment, no keys) | OK. The live tool list matches the 9 audited tools. |
| API read of IT005662 (`bc_api`, GET) | **API PASS**: number and inventory present |
| `cu_open_url` + `cu_window_title` + `cu_observe` | Window check recorded `Items (NEWMKS) - Brave` (no item number) after three focus attempts. The saved final frame was the Cursor window, not Brave. That run is not a verified BC capture. |
| Full visual step (`cu_expect_no_dialog`, `cu_identify_page`, `cu_expect`) | **BLOCKED** by design: model egress `none` |
| Hybrid verdict | `BLOCKED`, `API PASS` |

The live run found and fixed three problems the mocks could not show:

1. **mcp 2.x field names.** The result fields are snake_case, so a Freefall error would have read as success. Fixed in `client.to_tool_result`, with tests for both SDK versions; a missing error flag now counts as an error.
2. **Window identity.** The window check required "Business Central" in the title, which browsers don't show. It now checks the browser process, the company marker and the record No.
3. **Focus.** The browser opened behind the editor, so Freefall's full-screen frame showed the editor, not BC. The check correctly blocked; `bring_to_front` now asks Windows to raise the window.

Also noted, not changed (outside this scope): importing `adapters.bc_api` before `bc_ai_testing.core` hits an existing circular import, and `BcApiAdapter` refuses even GETs without a bound safety gate.

## 10b. Screen value vs API (16 Dec 2026)

**Readers.** The framework compares a screen value with the API value in code. Two ways to get the screen value exist:

- **`cu_read_value`** (built, tested with mocks, not yet run live). A local Ollama vision model transcribes the field from a fresh local capture. Before any image is sent, `vision.py` verifies:
  - the endpoint is loopback HTTP;
  - port 11434 is listened on by `ollama.exe` on loopback only;
  - the model is installed locally with the `vision` capability and is not an Ollama `:cloud` model (no `remote_host`).

  The prompt never contains the API value. Freefall's own model egress stays `none`.
- **Recorded reading** (used live). A person or Claude reads the captured screenshot before seeing the API value. `scripts/freefall_live_readonly.py compare` then records the reading, the evidence SHA-256 and a note, and the framework decides pass, mismatch or unreadable. On 16 Dec 2026 the user chose Claude as the reader and dropped Ollama for now: screenshots viewed this way go to Anthropic.

**Labels.**

- A `computer_use` step that passed without a value check is `UI CAPTURED (value not verified)`, not `UI PASS`, and does not count as a passed layer.
- `UI PASS` means a value check on the screen passed.
- A recorded reading adds `UI VALUE PASS (read by …)`, `UI/API MISMATCH (read by …)` or `UI VALUE UNREADABLE (read by …)`.

**Live results** (FQ_08122026 / NEW MASQ-KSA / IT005662, Brave):

| Run | Result |
|---|---|
| Item Card capture | Correct page and company, but **Inventory not visible** without scrolling, so it was unreadable, and no verdict was claimed |
| Item List filtered to IT005662 (`run --observe-only`) | API PASS. The window check accepted `Items (NEWMKS) - Brave`. The final JPEG was Cursor, so the UI value was UNREADABLE and the capture was not BC evidence. |
| Claude's blind reading "0" from the tile vs API inventory 0 (`compare`) | **`UI VALUE PASS (read by claude)`**, decided by the framework |

Caveats:

- Zero is a weak test value.
- In tile view the fields are unlabelled; the value was read at the standard Inventory position.
- For a stronger check, use an item with non-zero inventory in a view where the field is labelled.
- Captures also show other browser tabs (other documents), the bookmarks bar and the tenant GUID in the address bar. They stay under the git-ignored `data/`.

**Reproducing.**

```powershell
$env:FREEFALL_MCP_COMMAND = "$env:USERPROFILE\tools\freefall\.venv\Scripts\freefall.exe"
.venv\Scripts\python scripts\freefall_live_readonly.py smoke
.venv\Scripts\python scripts\freefall_live_readonly.py run --observe-only
# read the *_final_evidence.jpg capture, then:
.venv\Scripts\python scripts\freefall_live_readonly.py compare --report data\reports\run_<id>.json `
    --evidence data\screenshots\freefall\item_card_visual_03_final_evidence.jpg --screen-text "<value>" --read-by human
```

The script refuses to run unless:

- every step is read-only and uses `bc_api` or `computer_use`;
- the posting, irreversible and destructive switches are all false;
- the target is a verified sandbox;
- Freefall's egress is forced to `none`.

It doesn't print BC values unless `--show-values` is given.

**Baseline test failure.** `tests/integration/test_mcp_server_boots.py::test_create_server` fails on a version string. That failure predates this work and is still failing; report it in every test run.

## 11. Installation, configuration and running

**Running the mocked tests** needs nothing beyond the dev environment:

```powershell
.venv\Scripts\python -m pytest -q tests\unit\test_freefall_adapter.py
```

**A live sandbox evaluation** (done once, section 10a):

1. Install Freefall in **its own environment**. It pins `mcp==1.30.0`; ours uses `mcp` 2.x, so they cannot share a venv. Either:
   - `py -3.13 -m venv C:\tools\freefall\.venv`, then `pip install` a pinned Freefall release; or
   - the unsigned MSI. The MCP command is then `<install>\brain\python\python.exe` with arguments `-I,-B,-m,freefall.cli,mcp`.
2. Models: configure Freefall's decider in `%USERPROFILE%\.config\freefall\config.toml`. Keep it local (for example Ollama) unless a cloud provider is approved. Keys never go in this repo.
3. Settings in `.env` (see `.env.example`):
   - `ENABLE_COMPUTER_USE=true`;
   - `FREEFALL_MCP_COMMAND=...`;
   - `FREEFALL_MCP_ARGS=mcp`;
   - `COMPUTER_USE_MODEL_EGRESS=local` (the operator states the decider is local; the adapter cannot check Freefall's config);
   - `FREEFALL_ENV_PASSTHROUGH` only for what Freefall needs.
4. Windows: BC in Edge on the primary monitor, not elevated, signed in by a person. Close windows that must not be captured: Python-only Freefall captures the whole display.
5. Run Scenario C through the normal plan, approve and execute flow. Evidence is under `data/screenshots/freefall/`; the report shows the verification layers.

Without approved egress, only the observe-only parts run. `cu_observe`, `cu_window_title` and `cu_open_url` work; the model questions are BLOCKED by design.

**Enabling controlled desktop execution.** Not possible in this build: there are no acting actions and no switch. Adding them requires, at least:

- Freefall Windows drive mode upstream, proven on a real machine;
- a new mutating action type that goes through `SafetyGate.write_session` with approval and a write permit, like Playwright;
- a BC deny list applied before each line (Post, Release, Delete, Send Approval Request, Pay);
- an independent `bc_api` read to verify every write;
- your explicit approval.

## 12. Decisions (16 Dec 2026)

1. **Data egress.** No screenshots or company data to any cloud AI provider for now. No cloud keys are configured and no live model calls are made. The default `COMPUTER_USE_MODEL_EGRESS=none` enforces this in code. Local vision models and cloud approval will be evaluated separately.
2. **Scope.** Read-only proof of concept with mocked tests only. Freefall is not installed; there is no live BC session, no desktop operation, no record change and no commit.
3. **Scenario A** (create a sales order) is not built: it conflicts with AGENTS.md rule 3.

## 13. Limitations (as of Freefall 0.2.0)

- No text extraction over MCP. Values are checked with yes/no questions built from API values, so the UI layer is model judgment, not exact.
- `COMPUTER_USE_MODEL_EGRESS=local` is the operator's statement. The adapter cannot read Freefall's model config, so a misconfigured Freefall could still send frames to a cloud model. Keep cloud keys out of the Freefall process (the adapter refuses to pass them), and note that a ChatGPT/Codex CLI login needs no key.
- A capture is kept only when the same browser hwnd, company marker and record number are still the foreground window immediately before and after the shot. `SetForegroundWindow` returning true is not that check. If the window cannot be confirmed, the step is BLOCKED and no other application's frame is saved as BC evidence. Freefall still grabs the whole display, so a confirmed frame can include whatever else is on that monitor.
- None of the adapter code has run against real Freefall. The mocks follow Freefall 0.2.0's source, and a live evaluation may surface differences in its responses.
- Whole-screen capture on the Python-only path. There is no window binding without the Rust client.
- Windows drive refused. Background mode is unproven on Chromium and WebView2, and blocks modifier shortcuts.
- The Windows client is one-shot (30 s default). MCP falls back silently to a separate local dry-run session.
- Task limits: 120 s and 6 turns by default. BC workflows usually need more.
- The safety gate cannot be extended. "Release" is not a risk word.
- The BC environment name is not visible in the window title. Environment safety depends on our own URL launch.
- Freefall's Windows code has not run on a real Windows machine, by its maintainers' own account.
