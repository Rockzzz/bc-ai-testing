# Architecture

## Overview

`bc-ai-testing` is a standalone Python framework that exposes Business Central
customization testing to MCP-compatible AI clients. The AI proposes tests; humans
approve every data-changing operation; adapters execute against BC; verification
and reporting close the loop.

```text
AI Client (Claude / Cursor / …)
        │  MCP stdio
        ▼
┌───────────────────┐
│  MCP Server       │  discover / plan / approve / execute / report tools
└─────────┬─────────┘
          │
          ▼
┌───────────────────┐
│  TestOrchestrator │
│  ├ PolicyEngine   │
│  ├ ApprovalMgr    │
│  ├ ExecutionEngine│
│  └ Verification   │
└─────────┬─────────┘
          │
    ┌─────┴──────┬────────────┐
    ▼            ▼            ▼
 BC API      AL Test      Playwright
 Adapter     Adapter       Adapter
    │            │            │
    └─────┬──────┴────────────┘
          ▼
   SQLite history + Markdown/JSON reports
```

## Human-in-the-loop

1. `create_test_plan` builds structured steps from scenarios.
2. `submit_test_plan_for_approval` opens approval requests for mutating ops.
3. A human records the decision in an interactive CLI session. MCP `decide_approval` always refuses, including after an agent is told the user consented.
4. `execute_test_plan` refuses any step that still lacks approval.

Approval mode (`require` | `auto_readonly` | `auto_all`) is a policy setting.
`auto_all` is intended only for disposable sandboxes.

## Extensibility

| Extension point | How |
| --- | --- |
| New scenario | Add YAML/JSON under `scenarios/<area>/` |
| New adapter | Implement `BaseAdapter`, register in `ExecutionEngine` |
| New MCP tool | Register in `mcp_server/tools/registry.py` |
| Custom assertions | Extend `AssertionOperator` + `VerificationEngine` |

## Discovery (P1 / P1.1)

- `bc-ai-testing discover` runs **read-only** sandbox discovery (GET only).
- Entra client-credentials from Credential Manager; token audience/tenant validated.
- Admin Center must confirm exact `Sandbox` for the configured environment ID.
- Companies listed via GET; allowlists validated; report redacts all secrets.
- `ReadOnlyHttpClient` rejects POST/PUT/PATCH/DELETE and redirects.
- **P1.1:** exact host + API path allowlists (`discovery_endpoints`) bind Entra,
  Admin Center, and companies URLs to the configured tenant/environment; unintended
  hosts/paths fail closed. Transport exceptions use redacted messages with
  `from None` so secrets cannot leak via `__cause__`. See
  `docs/admin-center-permissions.md` for Entra permission guidance (keep
  `AdminCenter.ReadWrite.All` for Admin Center S2S; dedicated app + GET-only
  framework controls). Live Entra/sandbox discovery remains blocked until
  explicitly authorized.

## Security (P0 + P0.1 + P0.2 + P0.3 + P0.4)

- Client secrets live in Windows Credential Manager via `keyring`.
- Every mutating adapter call uses `SafetyGate.write_session` (BC API, AL, Playwright).
- Writes require: ID allowlists, local sandbox allowlist, **live Microsoft Admin Center
  environment type = Sandbox**, session-bound interactive approval (registered
  single-use session nonce + gate secret + challenge; TTY alone is not identity),
  `TEST_ALLOW_POSTING=true` only for financial or inventory posting,
  `TEST_ALLOW_IRREVERSIBLE=true` only for hard-to-reverse status changes such as Release,
  and `TEST_ALLOW_DESTRUCTIVE=true` only for record deletion. The three switches do not
  authorize each other.
- `source_channel` / `decided_by` are audit labels only; MCP/`decide_approval` is
  disabled for agents and never exposes the gate secret.
- Mutating `BusinessCentralClient` HTTP requires a context write permit.
- Interrupted writes stay `in_flight` until an **outcome oracle** confirms EXECUTED
  (→ consumed) or ABSENT (→ release only with a fresh interactive session proof).
  Unrestricted `--release` is not available. Auto-release requires typed
  `WriteTransportError` proving the request was never sent.
- Keep `TEST_ALLOW_POSTING`, `TEST_ALLOW_IRREVERSIBLE`, and `TEST_ALLOW_DESTRUCTIVE` false.
- Admin Center type checks validate response identity/`type`, fail closed on
  401/403/404/5xx/timeouts; see `docs/admin-center-permissions.md`.
- Write permits are bound to operation fingerprint + adapter + tenant/env/company.
- Approval decide/begin/complete/resolve use SQLite `BEGIN IMMEDIATE` CAS transitions.
- No env-based approval bypass: tests use `ApprovalManager(enable_test_harness=True)`
  only; CLI/MCP/production never enable it.
