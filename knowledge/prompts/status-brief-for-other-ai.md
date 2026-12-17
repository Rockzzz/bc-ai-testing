# Status brief for another AI (ChatGPT, Cursor, Copilot)

Paste everything below the line. It has no secrets: tenant IDs and URLs stay in `.env`.

---

Context: I test a Microsoft Dynamics 365 Business Central (BC) customization ("MASQ Delivery Batch": a purchase order split into delivery batches, each with its own ETR, payment stages, RFPs and receipts). The work happens in a shared BC online **sandbox** (FQ_08122026, company NEW MASQ-KSA), never Production. The repo is `bc-ai-testing` (Python 3.12, pytest, Playwright). The UAT plan is a Word document with 62 scenarios (DB-A01 … DB-G05).

What we built so far (as of 17 Dec 2026):

1. **Agent rules and knowledge.** `AGENTS.md` is the entry point for any AI. The rules: sandbox only; no passwords typed by AI; no new POs (existing ones may be reopened and changed); never post shared journal batches (ours is UAT-FQ); approvals and posting stay gated. `knowledge/` holds the UI playbook, a lessons log of every BC quirk that cost a retry (about 30 rows), and the sandbox test data.
2. **One DOM helper, `window.__bc`** (`src/bc_ai_testing/bc_ui/bc_helpers.js`). BC renders inside an iframe. The helper reads grids, card fields, dialogs and errors as small JSON instead of screenshots, using about 200 tokens where a screenshot costs about 1,500.
3. **Playwright kit.** `BCPage` opens records by URL plus filter and reads through `__bc`. It changes values with real typing plus Tab, handles dialogs, collapsed sections and loading placeholders, and needs no coordinates. Tests are written as YAML using `bc_*` actions (open, read_grid, read_fields, expect_dialog, expand, select_row, set_field, set_cell, action, dialog, screenshot):
   - read-only actions run freely;
   - changing actions need approval;
   - posting needs `TEST_ALLOW_POSTING=true`.
4. **One-time sign-in.** `bc-ai-testing ui login` opens Edge and a person signs in. The saved profile is reused by Playwright and by the MCP server.
5. **Playwright MCP server `bc-browser`** for Claude Code (`.mcp.json`) and Cursor (`.cursor/mcp.json`). It runs Edge with that profile and injects `__bc` on every page.
6. **`bc-ai-testing ui run <scenario>`** replays a scenario's read-only steps headless, with no AI, and prints timings.

Tools compared: DeskDive and Freefall are screenshot-plus-vision desktop agents. They are slower (1–3 s of model time per step) and send screens to cloud models, and Freefall cannot click on Windows. We chose Playwright MCP plus our helper. Microsoft's Page Scripting / bc-replay is an official no-AI option, but it does not support MFA.

Test results so far:
- Earlier UAT runs (Runs 1–9) covered A13, C04–C06, C08, D01–D03, D09, E01–E04, E06, E07, F01–F03, and a 100% Advance value-change study on PO 26KPO0505. Defects DB-001 … DB-028 were logged, including critical **DB-025**: a price change on an invoiced line is accepted.
- Cursor (Run 11, PO 26KPO0492): A02–A07 done, defect **DB-029** (a line added to Batch 1 is not counted in the batch value).
- Run 12 (17 Dec, our Playwright kit, PO 26KPO0505):
  - **DB-B06 PASS**: clearing the ETR after release is refused with "Enter the new ETR." (wording note).
  - **DB-D08 PASS**: Move to Batch on a fully received line shows Movable Quantity 0.

  Both are saved as `scenarios/purchase/delivery_batch_b06_d08_refusals.yaml` and replay in about 25 s. No data changed.
- Timing: a read-only check takes about 13 s headless. BC page loads take 2–5 s each; reads take milliseconds.
- Unit tests: 339 passing. One known old failure: `test_create_server`, a version string.

Still pending: about 37 scenarios (rest of waves 1–6: A08–A12, A14, B01–B05, B07–B09, C01–C03, C07, C09, C10, D04–D07, E05, E08–E14, G01–G05). DB-A01 needs a new PO, so it waits on a decision. RFP approvals need a person.

What I want from you: <write your question here>
