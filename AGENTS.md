# AGENTS.md: start here (Claude, Cursor, Copilot, Codex, any agent)

This repo is the team's source for testing Microsoft Dynamics 365 Business Central
(BC) with AI agents and Playwright. Keep this file short. Details live in `knowledge/`.

## Safety rules (never bend these)

1. **Sandbox only.** Changes go only to the sandbox in `.env` (BC_WEB_CLIENT_URL). Never to
   Production. The `mcp__businesscentral__*` connector points at Production, so never use
   it for writes.
2. **No credentials.** Never type passwords, tokens or MFA codes. A person signs in. For
   Playwright, run `bc-ai-testing ui login` once.
3. **Use existing records.** Don't create POs, vendors or items in the shared sandbox.
   Existing POs **may** be changed: Reopen, edit lines and batches, Release, receive,
   invoice, pay. That includes Released POs and real vendor names, because the sandbox is
   a copy of production. Leave alone only documents a colleague is working on (assigned
   to or created by someone else in the sandbox, e.g. 26KPO0496 / CLAIRE).
   How to pick one: `knowledge/sandbox-test-data.md`.
4. **Never post someone else's lines.** Use our own journal batch (UAT-FQ), never shared ones.
5. **Approvals and posting stay gated.** Read-only `bc_*` actions run freely. Every other
   action needs approval and a write permit. Posting also needs `TEST_ALLOW_POSTING=true`.
   Don't weaken `core/policy_engine.py` or `core/safety_gate.py` to make a test pass.
6. **No secrets in git.** Tenant GUIDs, URLs with tenant IDs, `.env`, `data/` (reports,
   screenshots, auth state) stay out of commits.

## Before you touch BC

Read `knowledge/bc-ui-playbook.md` (10 minutes once). It covers opening by URL, reading
with the `window.__bc` helper, edit mode, Tab to commit, dialogs, dimensions, posting and
the RFP flow. Then skim the table in `knowledge/bc-lessons.md`.

## Spend few tokens

- Drive BC with the `bc-browser` MCP server (`.mcp.json` / `.cursor/mcp.json`). It is
  signed in, and `__bc` is already loaded on every page. Prefer it to screenshot-based
  computer use (Freefall, DeskDive). Setup: playbook §1.
- Rerun saved read-only checks with `bc-ai-testing ui run <scenario>`. No model is involved.
  Each run writes a report (Markdown + JSON) to `data/reports/scenario-runs/`: a Run ID
  (`DB-B06-20261217-001`), UAT IDs, PO, sandbox, step timings, expected vs actual
  (including API assertions that actually ran), screenshots copied into that run's
  folder, defects, and PASS / FAIL / INCOMPLETE / NOT RUN. Put `uat_ids`, `po` and
  `defects_seen` in the scenario `metadata`, plus `uat_checklist`: each expected-result
  line of the UAT document, mapped to the step that asserts it or marked `not_checked`.
  PASS needs every line checked; otherwise the run is INCOMPLETE. Never let a run pass
  on identity checks (No., Status) while the business rule is unchecked.
- Open records by URL with a filter: `bc-ai-testing ui url <alias|page> -f "No.=X"`.
- Read data as JSON through the helper (`bc-ai-testing ui js`, paste once per page load).
  Don't read numbers off screenshots.
- Take screenshots only as evidence, scaled (0.5–0.6), or zoom on a region.
- Batch browser actions you can predict: navigate, then read, then act.
- A repeatable check belongs in a YAML scenario, where it costs no model tokens to rerun.

## Where things are

| Path | What |
|---|---|
| `knowledge/` | Playbook, lessons log, sandbox test data |
| `src/bc_ai_testing/bc_ui/bc_helpers.js` | The one DOM helper (`window.__bc`) for every tool |
| `src/bc_ai_testing/bc_ui/` | Playwright client `BCPage`, `bc_*` YAML actions, URL builder, page registry `pages.yaml`, `ui` CLI |
| `src/bc_ai_testing/adapters/playwright/` | Runs scenario UI steps (`bc_*` plus raw `click/fill/...`) |
| `scenarios/<area>/*.yaml` | Test scenarios. Example: `purchase/delivery_batch_adv100_value_change.yaml` |
| `data/` (git-ignored) | Reports, screenshots, `.auth/` state, SQLite |

## When you learn something

You finish a task by leaving the repo smarter:
- New BC quirk (missed click, hidden menu, dialog, error): add a row to
  `knowledge/bc-lessons.md`. If it changes how to work, fix the playbook or the helper too.
- New page: add it to `src/bc_ai_testing/bc_ui/pages.yaml` (id, filter fields, grids, actions).
- New reusable step: add a `bc_*` action in `bc_ui/actions.py`, list it as read-only or
  mutating, and add a unit test. A read-only type must also go in
  `READONLY_UI_ACTION_TYPES`. A test keeps the two lists equal.

## Checks before you say done

```powershell
.venv\Scripts\python -m pytest -q
```
```powershell
.venv\Scripts\python -m ruff check src tests
```

`tests/integration/test_mcp_server_boots.py::test_create_server` fails on a version string.
That failure predates this kit.
