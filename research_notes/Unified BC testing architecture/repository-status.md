# Repository implementation status (`bc-ai-testing`)

Audit date: 2026-12-12. Scope is the local tree at `d:\AL development\bc-ai-testing`. This pass read source, tests, scenario YAML, and docs. It did not install packages, call Business Central, use MCP write tools, open a Production session, change live data, or re-run DB-A13 / 26KPO0491. Pytest was not executed, so “tests exist” is not the same as “tests currently pass.” Secrets, tokens, and tenant IDs from `.env` were not copied; only environment-variable names are cited.

Package version is `0.1.0`, classifier `Development Status :: 3 - Alpha` — [pyproject.toml](pyproject.toml) lines 6 and 26; [src/bc_ai_testing/__init__.py](src/bc_ai_testing/__init__.py) line 3.

## Package layout

### Takeaway
The Python package under `src/bc_ai_testing` matches the README layout (MCP server, core, three adapters, scenarios, SQLite, reporting, keyring, settings, Pydantic models). `desktop/` is a README only. `config/default.yaml` is not loaded by `Settings()`. Ad-hoc probe scripts live under `scripts/` and are outside the package entry points.

### Cited Findings
- Declared layout in [README.md](README.md) lines 47–65: `mcp_server/`, `core/`, `adapters/` (`bc_api`, `al_test`, `playwright`), `scenarios/`, `storage/`, `reporting/`, `secrets/`, `config/`, `models/`, plus top-level `scenarios/`, `config/`, `desktop/`, `tests/`, `docs/`.
- Console scripts: `bc-ai-testing` → `bc_ai_testing.cli:main`; `bc-ai-testing-mcp` → `bc_ai_testing.mcp_server.server:main` — [pyproject.toml](pyproject.toml) lines 70–72.
- Runtime dependencies: `mcp`, `httpx`, `pydantic`, `pydantic-settings`, `pyyaml`, `keyring`, `rich`, `jinja2` — [pyproject.toml](pyproject.toml) lines 35–45. Optional extras `playwright`, `desktop` (PySide6), `api` (FastAPI/uvicorn), `dev` — lines 48–67. No `import jinja`, `fastapi`, `uvicorn`, or `PySide` appears under `src/**/*.py` (search of that tree returned no matches).
- `get_settings()` returns `Settings()` from environment / `.env` only — [src/bc_ai_testing/config/settings.py](src/bc_ai_testing/config/settings.py) lines 135–137. `load_yaml_config` (lines 123–132) is exported from [src/bc_ai_testing/config/__init__.py](src/bc_ai_testing/config/__init__.py) and is not called by CLI, orchestrator, or adapters. [config/default.yaml](config/default.yaml) (approval mode, empty allowlists, `test_allow_posting: false`, `screenshot_on_failure: true`, `timeout_seconds`, `max_retries` comment) is therefore not the live settings source.
- Docs present: [docs/architecture.md](docs/architecture.md), [docs/mcp-setup.md](docs/mcp-setup.md), [docs/admin-center-permissions.md](docs/admin-center-permissions.md), [README.md](README.md), [CONTRIBUTING.md](CONTRIBUTING.md), [desktop/README.md](desktop/README.md).
- MCP client samples: [config/mcp.cursor.json](config/mcp.cursor.json), [config/mcp.claude-desktop.json](config/mcp.claude-desktop.json). Placeholders only (`YOUR_TENANT_ID`, `YOUR_COMPANY_GUID`, `YOUR_APP_CLIENT_ID`) in the Cursor sample, lines 11–14.
- Tests: `tests/conftest.py`; unit modules `test_safety_p0.py`, `test_safety_p01.py`, `test_safety_p02.py`, `test_safety_p03.py`, `test_safety_p04.py`, `test_sandbox_discovery_p1.py`, `test_sandbox_discovery_p11.py`, `test_orchestrator_flow.py`, `test_policy_and_verification.py`, `test_scenario_loader.py`, `test_credential_store.py`; one integration module `tests/integration/test_mcp_server_boots.py`. No e2e directory.
- Bundled scenarios (10 YAML files, no JSON scenarios found): `scenarios/sales/sales_order_release.yaml`, `scenarios/purchase/purchase_order_receive.yaml`, `scenarios/purchase/delivery_batch_db_a01.yaml`, `scenarios/purchase/delivery_batch_db_f_inspect.yaml`, `scenarios/finance/gl_entry_query.yaml`, `scenarios/inventory/item_availability.yaml`, `scenarios/warehouse/pick_ui_smoke.yaml`, `scenarios/manufacturing/prod_order_al_test.yaml`, `scenarios/hr/employee_list_readonly.yaml`, `scenarios/custom/custom_api_extension_smoke.yaml`.
- Scripts (not package entry points; not executed in this audit): `scripts/db_a13_capture_po_state.py`, `scripts/p1_3_procurement_api_probe.py`, `scripts/p1_3b_delivery_batch_masterdata_probe.py`, `scripts/p1_3b_build_db_catalog.py`, `scripts/p1_3b_find_uat_alternates.py`, `scripts/p1_3c_discover_existing_pos.py`, `scripts/p1_3c_find_released_pos.py`, `scripts/p1_3c_map_uat_to_existing_pos.py`. Docstrings describe them as read-only probes or catalog builders. Several import `get_settings`.
- Historical artifacts exist under `data/reports/` and `data/screenshots/` (including DB-A13 / 26KPO0491 filenames) and `data/bc_ai_testing.db`. Those files were not opened or re-executed. Copied AL sources under `data/reports/al-source-delivery-batch/` are report artifacts, not an AL app project in `src/`.
- [desktop/README.md](desktop/README.md) lines 1–17: PySide6 UI is “intentionally deferred.”

### Inferences
- The installable product is the `src/bc_ai_testing` package plus `scenarios/`. Probe scripts and `data/` outputs are operational leftovers, not a second runtime.
- `jinja2`, FastAPI, and PySide6 are declared dependencies or extras without corresponding application modules.

### Gaps
- Pytest was not run, so current pass/fail of the unit suite is unknown.
- Contents of `data/bc_ai_testing.db` and historical report JSON were not inspected (possible secrets / live identifiers).

## MCP server and tool definitions

### Takeaway
This repository implements an MCP **server** (stdio), not a client of an external MCP. Twelve tools are registered on a `FastMCP` / `MCPServer` instance and call `TestOrchestrator`. `decide_approval` is wired and always raises `PermissionError`. The only automated check constructs the server; it does not speak stdio or invoke tools.

### Cited Findings
- Entrypoint `create_server()` builds `TestOrchestrator`, loads `mcp.server.mcpserver.MCPServer` or falls back to `mcp.server.fastmcp.FastMCP`, and calls `register_tools` — [src/bc_ai_testing/mcp_server/server.py](src/bc_ai_testing/mcp_server/server.py) lines 17–64. `main()` calls `server.run(transport="stdio")` or `server.run()` — lines 67–76. Package module runner: [src/bc_ai_testing/mcp_server/__main__.py](src/bc_ai_testing/mcp_server/__main__.py).
- Tools in [src/bc_ai_testing/mcp_server/tools/registry.py](src/bc_ai_testing/mcp_server/tools/registry.py):
  - `list_test_scenarios` lines 14–28 → `orchestrator.list_scenarios`
  - `get_test_scenario` lines 31–34 → `get_scenario`
  - `discover_tests_from_request` lines 37–46 → `discover_from_request`
  - `create_test_plan` lines 49–64 → `create_plan_from_request`
  - `submit_test_plan_for_approval` lines 67–72 → `submit_plan_for_approval`
  - `list_pending_approvals` lines 75–81 → `list_pending_approvals`
  - `decide_approval` lines 84–99 → unconditional `PermissionError` (“MCP agents cannot approve…”)
  - `get_test_plan` lines 102–104
  - `execute_test_plan` lines 107–113 (async) → `execute_plan`
  - `get_test_run` lines 116–118
  - `list_test_runs` lines 121–127
  - `reload_scenarios` lines 130–133
- Server instructions (lines 43–49 of `server.py`) tell clients that MCP agents cannot approve writes or access the gate secret.
- Boot test asserts only `server.name == "bc-ai-testing"` and `server.version == "0.1.0"` — [tests/integration/test_mcp_server_boots.py](tests/integration/test_mcp_server_boots.py) lines 6–9. It does not list tools or call them.
- [docs/mcp-setup.md](docs/mcp-setup.md) lines 31–37 still tells the AI workflow to “call `decide_approval` only after explicit consent.” That conflicts with `registry.py` lines 84–99, which never records a decision. [desktop/README.md](desktop/README.md) lines 15–16 also says the MCP `decide_approval` tool is available for the approval workflow.
- No Python module in `src/` imports an MCP client. Cursor/Claude JSON files only launch this process — [config/mcp.cursor.json](config/mcp.cursor.json) lines 2–8 (`python -m bc_ai_testing.mcp_server.server`).

### Inferences
- Tool registration is real code, not a comment. Whether a given Cursor/Claude config currently points at this repo was not verified.
- Docs that instruct agents to call `decide_approval` are stale relative to the hard refusal.

### Gaps
- Stdio handshake, tool schema export, and a live client session were not exercised.
- `config/mcp.claude-desktop.json` was not line-reviewed beyond confirming the file exists.

## AI planning and scenario generation

### Takeaway
Natural language does not call a model. It is whitespace-token overlap against scenario id, name, description, area, and tags. A plan is a copy of matched scenario steps into Pydantic `TestPlan` records stored in SQLite. No prompt files, model names, or LLM client code exist in `src/`.

### Cited Findings
- `TestOrchestrator.discover_from_request` delegates to `ScenarioRegistry.search_natural_language` — [src/bc_ai_testing/core/orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 98–99.
- Ranking: tokens longer than 2 characters; score is count of tokens found as substrings; top `limit` returned — [src/bc_ai_testing/scenarios/registry.py](src/bc_ai_testing/scenarios/registry.py) lines 74–87. Docstring: “Simple keyword ranking.”
- `create_plan_from_request` uses explicit `scenario_ids` or the top 5 keyword matches, copies each scenario step (adapter, operation, params, assertions), sets `requires_approval` via `PolicyEngine`, status `DRAFT`, and `repository.save_plan` — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 106–158.
- CLI `plan create "<request>" --scenario-id` calls the same method — [src/bc_ai_testing/cli.py](src/bc_ai_testing/cli.py) lines 63–68 and 199–206.
- Loader accepts `.yaml` / `.yml` / `.json` and validates `ScenarioDefinition` — [src/bc_ai_testing/scenarios/loader.py](src/bc_ai_testing/scenarios/loader.py) lines 16–28. Duplicate ids raise — [registry.py](src/bc_ai_testing/scenarios/registry.py) lines 32–41.
- Search unit test expects `"release sales order GL"` to match `sales.order.release` or `finance.gl.entries.query` — [tests/unit/test_scenario_loader.py](tests/unit/test_scenario_loader.py) lines 17–24.
- `{{var}}` substitution in [src/bc_ai_testing/adapters/base.py](src/bc_ai_testing/adapters/base.py) lines 48–57 replaces only top-level string param values. Nested dicts such as `body.customerNumber: "{{customer_number}}"` in [scenarios/sales/sales_order_release.yaml](scenarios/sales/sales_order_release.yaml) lines 36–38 are left unchanged. `save_as: customer` stores the whole GET payload under `customer`, not `customer_number` — [src/bc_ai_testing/adapters/bc_api/adapter.py](src/bc_ai_testing/adapters/bc_api/adapter.py) lines 54–56.
- `ScenarioStep.on_failure` (default `abort`) and `ScenarioDefinition.cleanup_steps` exist on the model — [src/bc_ai_testing/models/scenario.py](src/bc_ai_testing/models/scenario.py) lines 82 and 105. `ExecutionEngine.execute` always `break`s on failure and never reads `cleanup_steps` or `on_failure` — [src/bc_ai_testing/core/execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 66–128.
- `AdapterType.COMPOSITE` is an enum value — [models/scenario.py](src/bc_ai_testing/models/scenario.py) line 29. `ExecutionEngine` registers only `BC_API`, `AL_TEST`, and `PLAYWRIGHT` — [execution_engine.py](src/bc_ai_testing/core/execution_engine.py) lines 48–56. A composite step becomes `StepResultStatus.ERROR` “No adapter registered” — lines 85–95.
- Functional areas `service`, `projects`, and `cross_module` are enum members — [models/scenario.py](src/bc_ai_testing/models/scenario.py) lines 18–22 — with no bundled YAML.

### Inferences
- README claims “Accept natural-language testing requirements” and “Generate structured test plans” ([README.md](README.md) lines 7–9) are true only as keyword match plus YAML expansion.
- Sales-order release, as written, cannot thread the customer number from the query step into the create body with the current resolver.

### Gaps
- No evaluation of ranking quality beyond the one unit assertion in `test_scenario_loader.py`.
- No prompt or model configuration was found; absence is from a source-tree search for `openai`, `anthropic`, `llm`, and `prompt` under `src/**/*.py` (only CLI getpass text and a forbidden-channel set containing `"llm"`).

## BC API adapter

### Takeaway
`BcApiAdapter` plus `BusinessCentralClient` implement OAuth client-credentials calls scoped to the configured tenant, environment, and company. Reads are GET; creates/actions are POST; updates PATCH; deletes DELETE. Mutating HTTP requires an in-context write permit. A separate read-only stack (`EntraClientCredentialsAuth`, `ReadOnlyHttpClient`, `SandboxDiscoveryService`) is used for discovery and is stricter about token and URL binding. Execution HTTP errors become `RuntimeError`, not `WriteTransportError`.

### Cited Findings
- Company URL: `{BC_BASE_URL}/v2.0/{BC_TENANT_ID}/{BC_ENVIRONMENT_ID or BC_ENVIRONMENT}/api/{BC_API_VERSION}/companies({BC_COMPANY_ID})/{path}` — [src/bc_ai_testing/adapters/bc_api/client.py](src/bc_ai_testing/adapters/bc_api/client.py) lines 42–58. Absolute scenario URLs raise `PermissionError` (lines 52–57).
- Token: POST `https://login.microsoftonline.com/{BC_TENANT_ID}/oauth2/v2.0/token`, `grant_type=client_credentials`, secret from keyring name `bc-client-secret`, scope `https://api.businesscentral.dynamics.com/.default`. Token cached on the instance with no expiry check in this class — lines 60–80. `BC_CLIENT_ID` required or `RuntimeError` — lines 63–65.
- Dispatch — [adapter.py](src/bc_ai_testing/adapters/bc_api/adapter.py) lines 60–97: `read`/`query`/`verify` GET; `create` POST; `update` PATCH; `delete` DELETE; `custom` POST `{path}/{action}` or blocked if `action` missing; `post`/`release`/`ship`/`invoice`/`receive` POST optional action suffix; `discover` GET `$metadata` or path.
- Mutating methods call `require_mutating_permit` with adapter `bc_api`, fingerprint, `BC_TENANT_ID`, `BC_ENVIRONMENT_ID`, `BC_COMPANY_ID` — [client.py](src/bc_ai_testing/adapters/bc_api/client.py) lines 91–104. Missing fingerprint on POST/PUT/PATCH/DELETE raises `PermissionError` — lines 93–96. Host must be in `allowed_api_hosts` — lines 106–111.
- HTTP status `>= 400` raises `RuntimeError` with `mask_tenant_url` and `response.text[:1000]` — lines 127–131. 204 or empty body returns `{"status_code": ...}` — lines 132–133. No retry loop in this client.
- Safety gate rejects scenario overrides of `tenant_id`, `environment_id`, `company_id`, `base_url`, and absolute paths — [src/bc_ai_testing/core/safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 165–178. URL path must contain configured tenant id, environment id, and company id — lines 202–214.
- Adapter catches `PermissionError` and any other `Exception` and returns `AdapterResult(success=False)` — [adapter.py](src/bc_ai_testing/adapters/bc_api/adapter.py) lines 49–52. Those exceptions leave the `write_session` context first (see Recovery).
- Discovery auth is a different class: `EntraClientCredentialsAuth` validates JWT audience and tenant and binds the token URL — [src/bc_ai_testing/core/entra_auth.py](src/bc_ai_testing/core/entra_auth.py) lines 1–9 and 33–39; used by [src/bc_ai_testing/core/sandbox_discovery.py](src/bc_ai_testing/core/sandbox_discovery.py) lines 64–66 and 118–120. `BusinessCentralClient.get_token` does not call `EntraClientCredentialsAuth`.
- Read-only transport allows only GET/HEAD, rejects bodies, requires HTTPS and an allowlisted host, and does not follow redirects — [src/bc_ai_testing/core/readonly_transport.py](src/bc_ai_testing/core/readonly_transport.py) lines 25–26, 32–38, 40–50, 90–108. Discovery aborts if `TEST_ALLOW_POSTING` is true — [sandbox_discovery.py](src/bc_ai_testing/core/sandbox_discovery.py) lines 85–90.
- Credential store uses `keyring` service name from `BC_CREDENTIAL_SERVICE` (default `bc-ai-testing`) — [src/bc_ai_testing/secrets/credential_store.py](src/bc_ai_testing/secrets/credential_store.py) lines 11–28. CLI `secrets get` prints existence and length, not the value — [cli.py](src/bc_ai_testing/cli.py) lines 159–162.

### Inferences
- Read vs write is enforced in two layers: policy/safety gate for plan steps, and `require_mutating_permit` inside the HTTP client. Calling `BusinessCentralClient.post` outside a permit context fails closed.
- Execution auth is weaker than discovery auth (no audience/tenant JWT check, token URL not passed through `assert_discovery_endpoint`).
- Environment **display name** can appear in the API path when `BC_ENVIRONMENT_ID` is empty (`bc_environment_id or bc_environment`, client.py lines 44–45). Write allowlisting still requires an environment id (see Environment section), so a write with an empty id fails earlier.

### Gaps
- No live GET/POST was issued. Error-body truncation behavior against a real BC fault was not observed.
- Whether `BC_API_VERSION` values other than `v2.0` work is untested in this audit.

## AL Test bridge

### Takeaway
The repo cannot compile, discover, or run AL tests by itself. `AlTestAdapter` POSTs JSON to an HTTP endpoint when one is configured and allowlisted. If no endpoint is set, the step returns `success=True` with `mode: "planned"` and never calls AL. That stub sits inside `write_session`, so a mutating `custom` step can be marked consumed without a test run.

### Cited Findings
- Adapter requires `params["codeunit"]`; optional `method`, `arguments`, `filter`, `endpoint` — [src/bc_ai_testing/adapters/al_test/adapter.py](src/bc_ai_testing/adapters/al_test/adapter.py) lines 30–52.
- No endpoint: returns `AdapterResult(success=True, output={"mode": "planned", ...})` — lines 56–66.
- With endpoint: `require_write_permit` for adapter `al_test`, then `httpx` POST, timeout 120s, `raise_for_status`, success if JSON `passed` or `success` is true — lines 68–90.
- Gate: if an endpoint is present, host must be in `allowed_al_endpoint_hosts`; empty allowlist raises `PermissionError` — [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 160–169 and [safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 180–184. If endpoint is absent, `_assert_al_target` returns without a host check — safety_gate.py lines 181–183.
- Default `allowed_al_endpoint_hosts` is an empty list — [settings.py](src/bc_ai_testing/config/settings.py) lines 76–76; `.env.example` lists `BC_AI_TESTING_ALLOWED_AL_ENDPOINT_HOSTS=` empty — [.env.example](.env.example) line 26.
- Bundled scenario `manufacturing.prod_order.al_test` sets `requires_approval: false`, `operation: custom`, `codeunit: 50100`, `method: TestProductionOrderCreate`, and asserts `path: mode` exists — [scenarios/manufacturing/prod_order_al_test.yaml](scenarios/manufacturing/prod_order_al_test.yaml) lines 10–22. Policy ignores YAML `requires_approval: false` for mutating ops including `custom` — [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 79–87; test [tests/unit/test_policy_and_verification.py](tests/unit/test_policy_and_verification.py) lines 26–30. The planned payload’s `mode` field would satisfy the assertion if the step were allowed to run.
- No AL compiler, `.al` project, test-codeunit discovery, or VS Code AL bridge under `src/`. `AdapterType` has no compile operation.

### Inferences
- The only path that returns success without network is the missing-endpoint stub. A configured endpoint fails closed until `BC_AI_TESTING_ALLOWED_AL_ENDPOINT_HOSTS` is set, and still does not compile AL.
- Manufacturing scenario text (“Uses the AL Test bridge endpoint when configured”) overstates what a default run does.

### Gaps
- No unit test was found that executes `AlTestAdapter` (search of `tests/**/*.py` function names did not include an AL adapter test).
- The external bridge’s request/response contract is only what this client sends; no bridge server exists in this repo.

## Playwright adapter

### Takeaway
Playwright support is a per-step Chromium launch with a small action list and optional PNG screenshots. There is no persistent context, no storage-state or cookie reuse, no accessibility tree, and no Computer Use fallback. Bundled Delivery Batch YAML does not use the action schema the adapter implements. `playwright` is an optional import.

### Cited Findings
- Each `execute` imports `playwright.async_api`, launches Chromium (`BC_PLAYWRIGHT_HEADLESS`, default true), `browser.new_page()`, `goto` the step URL or `BC_WEB_CLIENT_URL`, runs actions, then `browser.close()` — [src/bc_ai_testing/adapters/playwright/adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 49–105. No `storage_state`, `new_context` persistence, or user-data directory.
- Missing package returns `success=False` with an install message — lines 50–58.
- Actions implemented: `click`, `fill`, `press`, `wait_for` (`wait_for_selector`), `navigate`, `screenshot`, `expect_text` (`inner_text` contains expected) — lines 122–150. Anything else raises `ValueError`.
- Screenshots only for `type: screenshot`, path `{data_dir}/screenshots/{step_id}_{index}.png` — lines 61–63 and 137–140. [config/default.yaml](config/default.yaml) line 31 `screenshot_on_failure: true` is not read by the adapter (and `load_yaml_config` is unused).
- Mutating UI: unknown or non-readonly actions are mutating. Readonly action types are only `screenshot`, `wait_for`, `expect_text`. Missing `actions` is treated as mutating — [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 39–40 and 61–77. Mutating steps re-check `?company=` on `page.url` after navigation and require a write permit — [adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 74–91; company check [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 171–203 (page title is explicitly not accepted).
- Warehouse smoke uses only `screenshot` and `wait_for` on `body`, so policy classifies it as non-mutating — [scenarios/warehouse/pick_ui_smoke.yaml](scenarios/warehouse/pick_ui_smoke.yaml) lines 14–23. It still needs a URL and an installed browser; there is no sign-in action.
- Delivery Batch YAML uses keys the adapter does not read (`action: open_page`, `page`, `action: open_purchase_order`, `po_number`, `capture_screenshot`, `vendor_number`) — [scenarios/purchase/delivery_batch_db_f_inspect.yaml](scenarios/purchase/delivery_batch_db_f_inspect.yaml) lines 19–52 and [scenarios/purchase/delivery_batch_db_a01.yaml](scenarios/purchase/delivery_batch_db_a01.yaml) lines 18–39. Assertions expect `title`, `number`, `deliveryBatches`, which the adapter output dict (`url`, `action_results`, `final_url`) does not set — adapter.py lines 93–104.
- Source search under `src/**/*.py` found no `accessibility`, `storage_state`, `computer`, or `aria` usage in adapters.

### Inferences
- Browser lifecycle is one-shot per step. Auth cookies from a previous step or a human login are not reused by this code.
- `db_f_inspect` is labeled read-oriented in YAML, but `ui_action` without an `actions` list is mutating under `playwright_actions_mutating(None) is True` (policy lines 61–63), so those steps hit the write gate rather than running as readonly screenshots.
- Computer Use is absent, not a fallback path.

### Gaps
- Playwright was not installed or launched in this audit. No unit test targets `PlaywrightAdapter`.
- Historical screenshots under `data/screenshots/` show that some earlier process captured UI; this adapter’s code path was not matched to those filenames.

## Approval and SafetyGate (P0 through P0.4)

### Takeaway
Mutating adapter calls go through `SafetyGate.write_session`. Writes require allowlisted tenant/environment/company IDs, local sandbox confirmation, live Admin Center type `Sandbox` (default), a fingerprint-matched human approval, and `TEST_ALLOW_POSTING=true` for posting/irreversible operations. MCP and agent channel names cannot approve. The test harness flag exists only as an `ApprovalManager` constructor argument. Unit tests cover these gates; this audit did not execute a write.

### Cited Findings
- Gate entry `assert_write_allowed` — [safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 73–105: non-mutating returns after optional URL check; mutating calls `require_write_config`, `assert_identity_allowlisted`, `assert_sandbox`, `assert_live_sandbox_type`, posting switch, adapter-specific target checks, then `ensure_write_approved`.
- `write_session` — lines 107–160: `begin_write`, re-check fingerprint, `issue_write_permit`, `mutating_permit` context. `WriteTransportError` with `may_auto_release` calls `release_write_after_clear_failure`; other `WriteTransportError` and generic `Exception` call `leave_in_flight_uncertain`; `PermissionError` after begin releases; success calls `complete_write`.
- Posting set is `post`, `invoice`, `receive`, `ship`, `delete` — [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 18–26. `release` is mutating (not in `READONLY_OPS`, lines 8–15) and is **not** in the posting set, so `TEST_ALLOW_POSTING` does not block `release`. Gate check: [safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 87–92, message includes `TEST_ALLOW_POSTING is false`.
- Setting default `test_allow_posting: bool = False`, alias `TEST_ALLOW_POSTING` — [settings.py](src/bc_ai_testing/config/settings.py) lines 78–80. `.env.example` line 47 sets `TEST_ALLOW_POSTING=false` and lines 49–52 say `BC_AI_TESTING_ALLOW_NONINTERACTIVE_APPROVAL` and `BC_AI_TESTING_ALLOW_TEST_APPROVAL_BYPASS` are ignored. Comments in settings.py lines 95–97 state the noninteractive flag was removed.
- Write permit: bound to token, operation fingerprint, adapter, tenant, environment, company; TTL default 120 seconds — [src/bc_ai_testing/core/write_permit.py](src/bc_ai_testing/core/write_permit.py) lines 17–18 and 49–69. ContextVar; replay and cross-field mismatch raise `PermissionError` — lines 93–180. Context exit adds the token to a consumed set — lines 183–196.
- Forbidden approval channels: `mcp`, `agent`, `ai`, `assistant`, `llm`, `cli`, `shell`, `cursor`, `claude` — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 30–32. `decide` rejects those and any channel outside `trusted_approval_channels` (default `interactive-cli`, `desktop-ui`) — lines 211–229 and [settings.py](src/bc_ai_testing/config/settings.py) lines 88–90. `source_channel` / `decided_by` are documented as audit labels — [models/approval.py](src/bc_ai_testing/models/approval.py) lines 61–69; [interactive_approval.py](src/bc_ai_testing/core/interactive_approval.py) lines 1–9.
- TTY required: [interactive_approval.py](src/bc_ai_testing/core/interactive_approval.py) lines 39–51. CLI `approvals decide` builds a decision only via `InteractiveApprovalSession` — [cli.py](src/bc_ai_testing/cli.py) lines 220–240. There is no `--by` bypass in that parser (lines 78–85).
- Test harness: `build_test_decision` raises unless `enable_test_harness=True` — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 167–178. `TestOrchestrator(..., enable_test_harness=False)` default — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 41 and 62–68. CLI constructs `TestOrchestrator()` with the default — [cli.py](src/bc_ai_testing/cli.py) line 185. MCP `create_server` does the same — [server.py](src/bc_ai_testing/mcp_server/server.py) line 37.
- Approval statuses: `pending`, `approved`, `rejected`, `expired`, `auto_approved`, `in_flight`, `consumed` — [models/approval.py](src/bc_ai_testing/models/approval.py) lines 15–22. `ensure_write_approved` blocks consumed, in-flight, expired, fingerprint mismatch, and tenant/env/company mismatch — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 400–453.
- CAS transitions use SQLite `BEGIN IMMEDIATE` plus `revision` — [repository.py](src/bc_ai_testing/storage/repository.py) lines 112–153; callers `begin_write` / `complete_write` / `release_write_after_clear_failure` — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 455–539.
- YAML `requires_approval: false` cannot bypass mutations, including under `auto_all` — [policy_engine.py](src/bc_ai_testing/core/policy_engine.py) lines 79–87 and 104–113. Readonly ops can skip approval in `auto_readonly` and `auto_all`.
- Architecture summary of the same rules: [docs/architecture.md](docs/architecture.md) lines 72–93. That document matches the code paths above more closely than `docs/mcp-setup.md` does.
- Unit tests (defined, not re-run here):
  - P0 [tests/unit/test_safety_p0.py](tests/unit/test_safety_p0.py): `test_production_environment_rejected` line 130; `test_sandbox_display_name_cannot_override_invalid_environment_id` line 184; `test_scenario_requires_approval_false_cannot_bypass` line 243; `test_mcp_agents_cannot_approve` line 254; `test_ai_decided_by_rejected_even_via_manager` line 282; `test_expired_approval_rejected` line 342; `test_absolute_urls_rejected_by_client` line 379; `test_unapproved_host_rejected` line 385; `test_fingerprint_binds_tenant_env_company` line 470.
  - P0.1 [tests/unit/test_safety_p01.py](tests/unit/test_safety_p01.py): `test_non_tty_approval_rejected` line 128; `test_bare_cli_user_channel_rejected` line 133; `test_forged_proof_token_rejected` line 152; `test_interactive_session_builds_valid_proof` line 172; `test_wrong_gate_secret_rejected` line 220; `test_posting_remains_disabled_by_default` line 568. File header line 1 calls this “interactive approval, live type, permits, recovery.”
  - P0.2 [tests/unit/test_safety_p02.py](tests/unit/test_safety_p02.py): `test_valid_hmac_without_registered_session_rejected` line 132; `test_valid_proof_cannot_be_reused` line 154; `test_proof_for_one_operation_cannot_approve_another` line 173; `test_expired_session_cannot_approve` line 200; `test_source_channel_and_decided_by_are_not_identity_proof` line 233; `test_concurrent_decide_cannot_approve_twice` line 513; `test_posting_remains_disabled` line 596.
  - P0.3 [tests/unit/test_safety_p03.py](tests/unit/test_safety_p03.py): `test_permit_rejects_different_fingerprint` line 307; `test_permit_rejects_different_target` line 328; `test_cas_prevents_double_begin_write` line 441; `test_cas_transition_rejects_stale_revision` line 470; `test_production_approval_manager_rejects_test_channel` line 544; `test_env_vars_cannot_enable_test_harness` line 557; `test_posting_still_false_by_default` line 567.
  - P0.4 [tests/unit/test_safety_p04.py](tests/unit/test_safety_p04.py): `test_permit_expiry_rejected` line 250; `test_permit_replay_after_session_rejected` line 275; `test_cross_adapter_permit_reuse_rejected` line 299; `test_concurrent_permit_consume_only_once` line 345; `test_multiprocessing_cannot_double_begin_write` line 431; `test_fresh_process_startup_without_bypass_env` line 467; `test_fresh_process_bypass_env_does_not_enable_harness` line 498; `test_posting_disabled` line 629. Section comment “Outcome recovery” at line 534.
- `WriteTransportError` is raised in tests (for example [test_safety_p01.py](tests/unit/test_safety_p01.py) line 429) and handled in the gate. Production adapters do not construct it (see Recovery).

### Inferences
- P0–P0.4 are implemented as Python control flow plus unit tests, not only as architecture prose.
- `desktop-ui` is a trusted channel name, but no desktop process exists to produce a session proof. Trusting that channel in settings does not create a UI.
- A `release` sales-order step still needs human approval and a sandbox permit, and does not need `TEST_ALLOW_POSTING=true`.

### Gaps
- Tests were not executed in this audit.
- Interactive TTY approval was not performed (it would require a human and the gate secret).

## Environment and company validation

### Takeaway
Production is blocked by display-name/id markers, by an explicit sandbox environment-id allowlist, and by a live Admin Center response whose `type` must be exactly `Sandbox` and whose `aadTenantId` must match `BC_TENANT_ID`. A sandbox-like display name does not promote an unknown id. Company checks for API writes use the company GUID in the URL; Playwright writes use the `company` query parameter only.

### Cited Findings
- `EnvironmentGuard.PRODUCTION_DISPLAY_NAMES = {"production", "prod"}`. If environment id or display name is in that set, kind is `PRODUCTION`. Kind is `SANDBOX` only when the id is in `sandbox_environment_ids`. Otherwise `UNKNOWN`, including when the display name contains “sandbox” — [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 39–65. Comment line 64: display name must not upgrade an unverified id.
- `assert_sandbox` raises on `PRODUCTION`, on an empty `BC_AI_TESTING_SANDBOX_ENVIRONMENT_IDS`, and on any non-sandbox kind — lines 92–110.
- `assert_identity_allowlisted` requires tenant, environment, and company ids to be non-empty and present in `BC_AI_TESTING_ALLOWED_TENANT_IDS`, `BC_AI_TESTING_ALLOWED_ENVIRONMENT_IDS`, and `BC_AI_TESTING_ALLOWED_COMPANY_IDS`, and to match `BC_TENANT_ID` / `BC_ENVIRONMENT_ID` / `BC_COMPANY_ID` when those are set — lines 67–90. Settings fields: [settings.py](src/bc_ai_testing/config/settings.py) lines 40–76. `.env.example` lines 19–23 documents empty allowlists as fail-closed for writes. `BC_ENVIRONMENT` is labeled “Display name only (never used alone to authorize writes)” — [.env.example](.env.example) lines 4–6.
- Live check: if `require_live_environment_type` (default `True`, settings.py lines 82–84) and no verifier, writes raise — [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 112–120. Orchestrator installs `AdminCenterEnvironmentTypeVerifier` when the flag is true — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 53–58.
- Admin Center verifier fail-closed on timeout, transport error, HTTP 3xx, 401/403, 404, 5xx, other 4xx, non-JSON, missing `name` / `type` / `aadTenantId`, id mismatch, tenant mismatch, and type not in `{Sandbox, Production}` — [environment_type.py](src/bc_ai_testing/core/environment_type.py) lines 119–262 and 47. `_kind_from_type`: only exact `Sandbox` → sandbox, exact `Production` → production, else unknown — lines 384–389. Guard also requires `result.type_name == "Sandbox"` — [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 133–147.
- Permission string cited in the 401/403 error: `AdminCenter.ReadWrite.All` — [environment_type.py](src/bc_ai_testing/core/environment_type.py) lines 50 and 170–176. This audit did not verify that permission in a tenant.
- Playwright company: `company` query param must equal `BC_COMPANY_NAME` or `BC_COMPANY_ID` — [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 171–203.
- Discovery additionally binds companies, Admin Center, and Entra URLs to exact host and path — [src/bc_ai_testing/core/discovery_endpoints.py](src/bc_ai_testing/core/discovery_endpoints.py) (module used by sandbox discovery). Unit tests: [tests/unit/test_sandbox_discovery_p11.py](tests/unit/test_sandbox_discovery_p11.py) `test_companies_url_bound_to_exact_tenant_and_environment` line 78, `test_rejects_companies_url_with_wrong_tenant` line 86, `test_rejects_companies_url_with_wrong_environment` line 97, `test_rejects_unallowlisted_host` line 114, `test_admin_and_entra_urls_exact` line 121. P1: `test_discovery_service_blocks_write_methods` — [tests/unit/test_sandbox_discovery_p1.py](tests/unit/test_sandbox_discovery_p1.py) line 408.

### Inferences
- Three independent checks must all pass for a write: local id allowlists, local sandbox id list, and live Microsoft type. Clearing only the display name to “Sandbox” is insufficient in this code.
- `require_live_environment_type=false` skips the Microsoft call (environment_guard.py lines 114–115). Default is true, so a stock process fails closed until Admin Center answers `Sandbox`.

### Gaps
- Live Admin Center classification was not called. Behavior on a real Production vs Sandbox payload is covered by unit tests only to the extent those tests mock HTTP (not re-read assertion-by-assertion beyond the function names and the verifier source).

## SQLite history and reporting

### Takeaway
One SQLite file (`{data_dir}/bc_ai_testing.db`) stores plans, approvals, runs, and report paths as JSON payloads. A second file (`interactive_sessions.db`) stores single-use approval sessions. Reports are hand-built Markdown and JSON written next to the database under `reports/`. Jinja2 is unused.

### Cited Findings
- Schema tables `test_plans`, `approval_requests`, `test_runs`, `reports` with indexes on plan id and approval status — [src/bc_ai_testing/storage/database.py](src/bc_ai_testing/storage/database.py) lines 7–56. Path: `data_dir / "bc_ai_testing.db"` — [settings.py](src/bc_ai_testing/config/settings.py) lines 114–120. Default data dir `./data` — settings.py line 33. `.env.example` line 29: `BC_AI_TESTING_DATA_DIR`.
- Recorded plan fields include id, title, objective, `natural_language_request`, status, full `payload_json` — database.py lines 9–18. Approvals store operation, summary, status, payload, `decided_at` — lines 20–31. Runs store status, payload, started/finished — lines 33–42. Report rows store run id, format, path — lines 45–51.
- Repository methods: `save_plan`, `get_plan`, `list_plans`, `save_approval`, `get_approval`, `transition_approval`, `list_pending_approvals`, `list_approvals_for_plan`, `save_run`, `get_run`, `list_runs`, `save_report_path` — [repository.py](src/bc_ai_testing/storage/repository.py) lines 24–223.
- Session schema `interactive_approval_sessions` (session id, request id, unique nonce, fingerprint, tenant, environment, company, approved intent, expiry, consumed_at) — [approval_session.py](src/bc_ai_testing/core/approval_session.py) lines 21–38. Opened at `data_dir / "interactive_sessions.db"` — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 85–87.
- After execution, orchestrator saves run, builds `VerificationReport` counts, writes reports, and saves paths — [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 229–254.
- `ReportGenerator` writes `run_{id}.md` and `run_{id}.json` containing plan, run, and verification — [src/bc_ai_testing/reporting/generator.py](src/bc_ai_testing/reporting/generator.py) lines 18–83. Markdown includes status, request text, assertion counts, step errors. No Jinja template.
- CLI `history` and `show-run` read the repository — [cli.py](src/bc_ai_testing/cli.py) lines 124–128 and 291–297. MCP `list_test_runs` / `get_test_run` do the same — registry.py lines 116–127.
- Assertion operators implemented in code: equals, not_equals, contains, greater_than, less_than, exists, not_exists, matches — [verification_engine.py](src/bc_ai_testing/core/verification_engine.py) lines 92–109. Unit test covers equals only — [test_policy_and_verification.py](tests/unit/test_policy_and_verification.py) lines 34–53.
- [config/default.yaml](config/default.yaml) lines 22–26 set `reporting.output_dir: reports/generated`, which `ReportGenerator` does not use; it uses `settings.reports_dir` (`data/reports`).

### Inferences
- History is “whatever the orchestrator saved,” not a full HTTP trace. BC response bodies land inside step output inside `payload_json` when a run completes through `ExecutionEngine`.
- Two databases means approval session consumption is not in the same schema file as plans.

### Gaps
- Live rows in `data/bc_ai_testing.db` were not queried.
- No test was found that snapshots a generated Markdown report.

## Recovery and idempotency

### Takeaway
Approval recovery is implemented: in-flight CAS, single-use permits, and an outcome-oracle interface. The production oracle always returns UNKNOWN, and the CLI resolve command installs that oracle, so a human cannot consume or release an in-flight approval through the CLI against a real BC outcome. Idempotency keys are local UUIDs on the approval row and are not sent on BC HTTP calls. Adapters do not raise `WriteTransportError`, so the “request never sent → auto-release” branch is only reachable from tests or future callers.

### Cited Findings
- `idempotency_key` on `ApprovalRequest` — [models/approval.py](src/bc_ai_testing/models/approval.py) line 44. Set to `uuid4()` in `begin_write` if empty — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 469–469; or `secrets.token_hex(16)` in `leave_in_flight_uncertain` — line 554. `BusinessCentralClient.request` sends no idempotency header — [client.py](src/bc_ai_testing/adapters/bc_api/client.py) lines 113–126.
- Failure kinds and auto-release rule: only `PRE_FLIGHT_REJECTED` and `CONNECTION_NOT_ESTABLISHED` may auto-release; `REQUEST_SENT_OUTCOME_UNKNOWN` and `RESPONSE_RECEIVED` may not — [write_failures.py](src/bc_ai_testing/core/write_failures.py) lines 8–34. Gate behavior: [safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 144–158. Comment lines 154–156: `ValueError`, `RuntimeError`, and timeouts stay `IN_FLIGHT`.
- Grep of `src/**/*.py`: `WriteTransportError` is constructed only in `write_failures.py` and caught in `safety_gate.py`. Adapters raise `RuntimeError` / `httpx` errors / `ValueError`, which the gate treats as uncertain.
- `UnavailableOutcomeOracle.verify` always returns `OperationOutcome.UNKNOWN` with message that in-flight cannot be released — [outcome_oracle.py](src/bc_ai_testing/core/outcome_oracle.py) lines 95–117. Default oracle on `ApprovalManager` — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) line 88. `StaticOutcomeOracle` is a test double — outcome_oracle.py lines 60–92.
- `resolve_in_flight`: EXECUTED → consumed; UNKNOWN → `PermissionError` if the caller asked to consume or release; ABSENT → approved only with a fresh interactive session proof — [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) lines 565–707. Evidence must bind fingerprint and, when present, tenant/env/company — [outcome_oracle.py](src/bc_ai_testing/core/outcome_oracle.py) lines 30–44.
- CLI `approvals resolve` has no `--release` flag. It requires `--verify-and-consume` or `--verify-and-release`, then `set_outcome_oracle(UnavailableOutcomeOracle())` before `resolve_in_flight` — [cli.py](src/bc_ai_testing/cli.py) lines 86–107 and 242–279. With that oracle, lines 645–650 of `approval_manager.py` reject both flags.
- In-flight retry is blocked in `ensure_write_approved` — approval_manager.py lines 414–419, message tells the operator to run `bc-ai-testing approvals resolve`.
- Architecture text matches this design — [docs/architecture.md](docs/architecture.md) lines 83–87 — and is ahead of any BC read-back probe. No subclass of `OutcomeOracle` in `src/` queries Business Central.

### Inferences
- “Recovery” in this repo is a state machine that refuses to guess. It does not reconcile a purchase order or sales order by reading BC.
- Local idempotency prevents a second `begin_write` on the same approval (CAS plus consumed/in-flight checks). It does not make a BC POST idempotent if the first request reached the server and the process crashed after the response was lost.
- Because adapters swallow transport errors into `AdapterResult` only after the context manager has already classified them, a BC `RuntimeError` should leave the approval `IN_FLIGHT` and the step `FAILED`. That interaction is visible in the control flow (gate `except Exception` re-raises; adapter catches outside the `async with`). It was not executed.

### Gaps
- No production outcome probe (GET-after-write) exists to implement `CONFIRMED_EXECUTED` / `CONFIRMED_ABSENT`.
- `WriteTransportError(CONNECTION_NOT_ESTABLISHED)` is untested against a real socket failure in adapters because adapters never raise that type.

## Scenario definitions and tests

### Takeaway
Ten YAML scenarios load as data. Unit tests check that they parse, that keyword search hits sales/finance, that a sales plan can be approved with the test harness, and that an unapproved purchase plan cannot execute. They do not run BC, AL, or Playwright. DB-A13 / 26KPO0491 appears in scenario prose, scripts, and `data/` artifacts only as historical evidence; it was not re-executed and there is no `db_a13` scenario file.

### Cited Findings
- Scenario ids and operations (from file headers and step `operation:` lines):
  - `sales.order.release` — query, create, release — [scenarios/sales/sales_order_release.yaml](scenarios/sales/sales_order_release.yaml) lines 1–2, 17, 32, 47. Adapter `bc_api`.
  - `purchase.order.receive` — query, receive — [scenarios/purchase/purchase_order_receive.yaml](scenarios/purchase/purchase_order_receive.yaml) lines 1–2, 17, 33.
  - `finance.gl.entries.query` — query — [scenarios/finance/gl_entry_query.yaml](scenarios/finance/gl_entry_query.yaml) lines 1–2, 16.
  - `inventory.item.availability` — query — [scenarios/inventory/item_availability.yaml](scenarios/inventory/item_availability.yaml) lines 1–2, 14.
  - `warehouse.pick.ui_smoke` — ui_action — [scenarios/warehouse/pick_ui_smoke.yaml](scenarios/warehouse/pick_ui_smoke.yaml) lines 1–2, 17.
  - `manufacturing.prod_order.al_test` — custom — [scenarios/manufacturing/prod_order_al_test.yaml](scenarios/manufacturing/prod_order_al_test.yaml) lines 1–2, 14.
  - `hr.employee.list` — query — [scenarios/hr/employee_list_readonly.yaml](scenarios/hr/employee_list_readonly.yaml) lines 1–2, 14.
  - `custom.api.extension_smoke` — query — [scenarios/custom/custom_api_extension_smoke.yaml](scenarios/custom/custom_api_extension_smoke.yaml) lines 1–2, 15.
  - `purchase.delivery_batch.db_a01` — ui_action, create, ui_action; description says OUT OF SCOPE and “do not execute” — [delivery_batch_db_a01.yaml](scenarios/purchase/delivery_batch_db_a01.yaml) lines 1–6 and 21, 33, 46. Mentions a follow-up “DB-A13 Enable” in prose (line 7) but that is not a scenario id in the tree.
  - `purchase.delivery_batch.db_f_inspect` — ui_action, ui_action, verify; params include `po_number: "26KPO0491"` — [delivery_batch_db_f_inspect.yaml](scenarios/purchase/delivery_batch_db_f_inspect.yaml) lines 1–2, 22, 37, 49, and 26.
- Loader test requires at least 7 files and non-empty steps; registry search test as cited above — [test_scenario_loader.py](tests/unit/test_scenario_loader.py) lines 7–24. The tree now has 10 YAML files; the test’s `>= 7` still passes if the loader can parse the extra Delivery Batch files. It does not assert those extra ids.
- Orchestrator tests: create sales plan, submit, harness-approve, status `APPROVED`; execute purchase receive without approval raises `PermissionError`; finance scenario listed as non-mutating — [test_orchestrator_flow.py](tests/unit/test_orchestrator_flow.py) lines 8–43. No assertion that an adapter performed I/O.
- Policy/verification tests listed in the Safety and reporting sections. Credential round-trip uses an in-memory keyring — [tests/unit/test_credential_store.py](tests/unit/test_credential_store.py) line 35 (`test_set_get_delete_secret`). [tests/conftest.py](tests/conftest.py) line 26 defines `MemoryKeyring`.
- MCP boot test does not call tools — [test_mcp_server_boots.py](tests/integration/test_mcp_server_boots.py) lines 6–9.
- Historical DB-A13 files present and not re-run: `scripts/db_a13_capture_po_state.py` (docstring line 1 names PO 26KPO0491 and a sandbox display name), `data/reports/db-a13-26KPO0491-execution-report.md`, `data/reports/db-a13-26KPO0491-before.json`, `data/reports/db-a13-26KPO0491-after.json`, `data/reports/p1.3c-26KPO0491-db-a13-readonly-assessment.md`, and `data/screenshots/db-a13-*.png`. No `scenarios/**/db_a13*.yaml` was found.

### Inferences
- The unit suite is a safety and planning suite. Green tests would not demonstrate a BC write, an AL codeunit, or a logged-in web client.
- Delivery Batch YAML is catalog data that the current Playwright action runner cannot satisfy. Treating those files as implemented UI tests would be unsupported.

### Gaps
- Assertion bodies inside the large `test_safety_p0*.py` files were sampled via names and a few imports, not every `assert` line.
- `purchase_order_receive.yaml`, finance, inventory, HR, and custom YAML bodies were not quoted beyond id, name, and operation.

## Capability classification

### Takeaway
Safety, approval, environment gating, scenario loading, keyword planning, SQLite history, Markdown/JSON reports, MCP tool registration, and read-only discovery are implemented in code and have unit tests. BC execution HTTP, Playwright actions, and the AL HTTP client are partial. LLM planning, AL compile/discover, Computer Use, desktop UI, FastAPI, live outcome oracle, and Delivery Batch execution are missing or experimental stubs.

### Cited Findings
Classification uses only behavior found in modules above.

| Capability | Class | Evidence |
| --- | --- | --- |
| Package, CLI (`scenarios`, `plan`, `approvals`, `run`, `history`, `secrets`, `discover`), settings from env | Implemented | [cli.py](src/bc_ai_testing/cli.py) lines 22–130; [settings.py](src/bc_ai_testing/config/settings.py) lines 135–137 |
| `config/default.yaml` as runtime config | Missing (unused) | `load_yaml_config` never called by runtime; [settings.py](src/bc_ai_testing/config/settings.py) lines 123–137 |
| MCP stdio server and 11 data tools | Implemented | [server.py](src/bc_ai_testing/mcp_server/server.py) lines 29–76; [registry.py](src/bc_ai_testing/mcp_server/tools/registry.py) lines 13–133 |
| MCP `decide_approval` | Implemented as a hard refusal | [registry.py](src/bc_ai_testing/mcp_server/tools/registry.py) lines 84–99 |
| MCP client of some other server | Missing | No client imports under `src/` |
| Keyword NL discovery and plan-from-YAML | Implemented | [registry.py](src/bc_ai_testing/scenarios/registry.py) lines 74–87; [orchestrator.py](src/bc_ai_testing/core/orchestrator.py) lines 106–158 |
| LLM / prompt scenario generation | Missing | No model client or prompt assets under `src/` |
| Nested `{{var}}` templating | Partial | [base.py](src/bc_ai_testing/adapters/base.py) lines 48–57 vs sales YAML lines 36–38 |
| `cleanup_steps`, `on_failure`, composite adapter | Missing (fields/enum only) | [scenario.py](src/bc_ai_testing/models/scenario.py) lines 29, 82, 105; engine lines 85–95 and 111–116 |
| BC API read/write client with permit | Implemented, not live-verified | [client.py](src/bc_ai_testing/adapters/bc_api/client.py) lines 60–146; [adapter.py](src/bc_ai_testing/adapters/bc_api/adapter.py) lines 60–97 |
| Execution-path token audience validation | Partial | Discovery uses [entra_auth.py](src/bc_ai_testing/core/entra_auth.py); execution client does not |
| Read-only sandbox discovery (GET, host/path allowlists, redaction) | Implemented (unit-tested; not live-called here) | [sandbox_discovery.py](src/bc_ai_testing/core/sandbox_discovery.py) lines 80–116; [readonly_transport.py](src/bc_ai_testing/core/readonly_transport.py) lines 29–98 |
| AL compile, test discovery, AL test runner | Missing | No compiler or codeunit catalog in `src/` |
| AL HTTP bridge | Partial | POST path [al_test/adapter.py](src/bc_ai_testing/adapters/al_test/adapter.py) lines 68–90; empty host allowlist fails closed |
| AL missing-endpoint “planned” success | Experimental stub | [al_test/adapter.py](src/bc_ai_testing/adapters/al_test/adapter.py) lines 56–66 |
| Playwright launch, click/fill/press/wait/screenshot/expect_text | Partial | [playwright/adapter.py](src/bc_ai_testing/adapters/playwright/adapter.py) lines 65–150 |
| Playwright context persistence, auth reuse, accessibility tree, Computer Use | Missing | Same file; no such calls |
| Delivery Batch YAML as executable UI tests | Experimental | Param shape does not match adapter; [delivery_batch_db_f_inspect.yaml](scenarios/purchase/delivery_batch_db_f_inspect.yaml) lines 24–42 |
| SafetyGate, write permits, interactive approval, CAS, posting switch | Implemented | [safety_gate.py](src/bc_ai_testing/core/safety_gate.py) lines 73–160; [write_permit.py](src/bc_ai_testing/core/write_permit.py); tests `test_safety_p0.py` through `test_safety_p04.py` |
| `TEST_ALLOW_POSTING` default false | Implemented | [settings.py](src/bc_ai_testing/config/settings.py) lines 78–80; gate lines 87–92. Does not cover `release` |
| Production / tenant / company write block | Implemented | [environment_guard.py](src/bc_ai_testing/core/environment_guard.py) lines 49–147; [environment_type.py](src/bc_ai_testing/core/environment_type.py) lines 119–262 |
| SQLite plans/approvals/runs and MD/JSON reports | Implemented | [database.py](src/bc_ai_testing/storage/database.py) lines 7–56; [generator.py](src/bc_ai_testing/reporting/generator.py) lines 18–40 |
| BC-side idempotency and outcome read-back | Partial / missing probe | Local key only [approval_manager.py](src/bc_ai_testing/core/approval_manager.py) line 469; oracle always UNKNOWN [outcome_oracle.py](src/bc_ai_testing/core/outcome_oracle.py) lines 95–117; CLI installs that oracle [cli.py](src/bc_ai_testing/cli.py) lines 250–251 |
| Desktop approval UI | Missing | [desktop/README.md](desktop/README.md) lines 1–17 |
| FastAPI companion | Missing | Optional extra only, [pyproject.toml](pyproject.toml) lines 55–58 |
| DB-A13 / 26KPO0491 as a framework test | Historical evidence only | Script and `data/reports` / `data/screenshots` filenames; no scenario id; not re-run |

### Inferences
- The strongest implemented surface is the safety and orchestration core. Adapters are real clients with large unfinished edges (stub AL success, non-persistent browser, unused YAML config, no LLM).
- Docs should not be treated as the feature list where they disagree with code: MCP `decide_approval` is disabled; `default.yaml` screenshot-on-failure and report output dir are not applied; desktop approval is not implemented.

### Gaps
- Classification of “implemented” for discovery and safety is from static reading and test names, not a fresh pytest run or a live sandbox call.
- `docs/admin-center-permissions.md` and `CONTRIBUTING.md` were not fully line-audited; permission guidance may add operational steps that this inventory does not repeat.
