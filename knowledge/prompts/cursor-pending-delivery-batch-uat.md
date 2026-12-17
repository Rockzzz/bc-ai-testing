# Prompt: run the pending Delivery Batch UAT scenarios

Paste everything below the line into Cursor (Agent mode), Claude Code or any other agent
that has a browser tool. Open the `bc-ai-testing` repo first.

---

You are testing the MASQ Delivery Batch feature in Business Central. Run the UAT scenarios
listed below that have not been run yet, collect evidence, and log defects.

## Read first (in this order, before any browser action)

1. `AGENTS.md`: safety rules. They override anything else in this prompt.
2. `knowledge/bc-ui-playbook.md`: how to open, read, edit, post and handle dialogs in BC.
3. `knowledge/bc-lessons.md`: quirks that already cost retries. Do not repeat them.
4. `knowledge/sandbox-test-data.md`: environment, journal batch and the POs we reuse.
5. The scenario definitions: `C:\Users\Faisal Qureshi\OneDrive - Moonlight\Documents\AL development\MASQ-Team\docs\Delivery-Batch-UAT-Test-Scenarios.docx`.
   If Word has it locked, copy it to a temp folder first. Background on the feature:
   `delivery-batch-design.md` in the same folder.
6. The results so far: `data/reports/uat-delivery-batch-2026-12-16.md`. Continue its
   numbering: next run number, and defects from **DB-029** onward.

## Hard rules

- Sandbox only: the environment and company in `.env` `BC_WEB_CLIENT_URL`. Never Production. Never
  use the `businesscentral` MCP connector for writes. It points at Production.
- Never type a password or MFA code. If BC asks you to sign in, stop and ask me.
- Do **not** create new purchase orders, vendors or items. Reuse existing POs (see below).
- Payment journals: use batch **UAT-FQ** only. Never post GLENDA RFP, DEFAULT or any batch
  with someone else's lines.
- RFP approval is done by a person. When a scenario needs an approval, stop, tell me the
  RFP number, and wait.
- Don't change the safety code (`core/policy_engine.py`, `core/safety_gate.py`) to get past a block.

## How to work (keep token use low)

- Open every record by URL with a filter: `bc-ai-testing ui url <alias> -f "No.=<PO>"`.
  Aliases are in `src/bc_ai_testing/bc_ui/pages.yaml`.
- After each page load, paste the helper from `bc-ai-testing ui js` into your browser's
  JavaScript tool. Read data with `__bc.page()`, `__bc.grid(...)`, `__bc.fields([...])`,
  `__bc.dialogs()` and `__bc.errors()`. Do not read numbers from screenshots.
- Before and after each change, read the relevant grid (PO Lines, Delivery Batches,
  Payment Stages, Upcoming Payments) as JSON and compare.
- Released document: **Reopen** first. Card in view mode: click the edit pencil. Type a
  value, press **Tab**, wait until `busy` is false, then read it back.
- Screenshots are evidence only: one scaled screenshot (0.5) per checkpoint. Save it to
  `data/screenshots/uat-<today>/NN-<po>-<scenario>-<what>.png`.
- When a click lands wrong, a menu is hidden or a dialog surprises you, add a row to
  `knowledge/bc-lessons.md` straight away. If it changes how to work, fix the playbook or
  `bc_helpers.js` too.
- A new page you use goes into `pages.yaml`.

## Choosing a PO

Follow "Choosing a PO to change" in `knowledge/sandbox-test-data.md`. In short:
- **Released is not a blocker.** Reopen the PO, do the test, Release again. Real vendor
  names are not a blocker either: the sandbox is a production copy.
- Wave 1 needs a PO with 3+ item lines and nothing received or invoiced. Take a
  production-copy PO from the list (page 9307), Open or Released, and enable Delivery
  Batches on it (Reopen first if Released).
- Never use a colleague's in-progress document (26KPO0496 / CLAIRE) or create a new PO.
- Record in the report which PO you used and its state before the test.
- An older PO **without** delivery batches is needed for DB-G01–G05 (and a
  foreign-currency one for G05).

## Pending scenarios, in this order

Each wave needs the PO state the previous one leaves, so keep the order.

| Wave | Scenarios | Needs |
|---|---|---|
| 1. Batch setup (PO Open) | DB-A02, A03, A04, A05, A06, A07, A08, A09, A10, A11, A12, A14 | Open PO with Delivery Batches enabled, 3+ lines, incl. one service/charge/G/L line for A11 |
| 2. ETR and payment terms while Open | DB-B01, B02, B03, C01, C02, C03, C10 | Same PO; B03 needs Send for Approval, so stop for me if an approver is required |
| 3. After release | DB-B04, B05, B06, B07, B08, B09, C07 | Release the same PO; Reopen for B09 |
| 4. Receipts | DB-D04, D05, D06, D07, D08 | Released PO with 2+ batches; posting receipts in the sandbox is allowed |
| 5. RFP and payment | DB-C09, E05, E08, E09, E10, E11, E12, E13, E14 | Batches with their own stage % (C09), and approvals by me. Post payments only in UAT-FQ |
| 6. Orders without batches | DB-G01, G02, G03, G04, G05 | Existing PO without batches; G05 needs a foreign-currency PO |

**Skip DB-A01** (it needs a new PO). Mark it "Not run: needs a new PO, blocked by sandbox
rule", and I'll decide.

Already done, don't repeat: A13, C04, C05, C06, C08, D01, D02, D03, D09, E01–E04, E06, E07,
F01–F03, and Run 9 (100% Advance value change on 26KPO0505).

## For each scenario

1. Read its steps and expected result in the UAT document.
2. Record the starting state (JSON from the helper).
3. Do the steps.
4. Record the end state and screenshot(s).
5. Verdict: **PASS**, **FAIL** (log a defect), **BLOCKED** (say why) or **QUESTION** (behaviour
   differs from the design doc but may be intended).

## Output

1. Append to `data/reports/uat-delivery-batch-2026-12-16.md`, or start
   `data/reports/uat-delivery-batch-<today>.md` with a link back. For each run:
   - a setup table: PO, lines, batches, terms;
   - a scenario table: ID, steps done, expected, actual, verdict, screenshot file;
   - defects DB-029 onward, each with severity (Critical/High/Medium/Low), steps to
     reproduce, expected and actual;
   - test data left behind: which POs, RFPs and journals changed, and their final state.
2. Any scenario that passed and can be rerun without approvals: add it as a YAML file in
   `scenarios/purchase/` using `bc_*` actions. Copy
   `scenarios/purchase/delivery_batch_adv100_value_change.yaml`. Read-only checks go in a
   `requires_approval: false` step.
3. New lessons go in `knowledge/bc-lessons.md`.
4. Run the checks:
   `.venv\Scripts\python -m pytest -q` and `.venv\Scripts\python -m ruff check src tests`.
   The one known failure is `test_create_server`.
5. Don't commit. When you finish or get blocked, give me a short summary: counts by
   verdict, defects by severity, and what is waiting on me (approvals, A01, sign-in).
