# Cursor prompt: Freefall Scenario C (inventory, screen vs API), read-only

Paste everything below the line into Cursor.

---

Run the Freefall read-only test, Scenario C, against the BC sandbox. Keep token use low: run the
commands below and don't read source files unless a command fails. Repo:
`D:\AL development\bc-ai-testing`.

**Rules (never bend):**
- Read-only. No clicks, typing or scrolling in BC. Don't change BC records, post, release or delete.
- Don't edit code, `.env` or config. Don't commit or push.
- Don't add cloud API keys. Freefall's model egress stays `none` (the script forces it).
- If a step says `BLOCKED` or `REFUSED`, stop and report the message. Don't work around it.

**1. Unit tests** (one line of output is enough):
```powershell
.venv\Scripts\python -m pytest -q 2>&1 | Select-Object -Last 2
```
Expected: 1 failed, all others passed. The one failure is the baseline
`tests/integration/test_mcp_server_boots.py::test_create_server` (a version string; it predates
this work). Report it by name every time. Any other failure is a regression: stop and report it.

**2. Freefall connection:**
```powershell
$env:FREEFALL_MCP_COMMAND = "$env:USERPROFILE\tools\freefall\.venv\Scripts\freefall.exe"
.venv\Scripts\python scripts\freefall_live_readonly.py smoke
```
Expected: 9 `tool:` lines and `observe: {'mode': 'dry-run', ...}`.

**3. Scenario run** (API read, then the Item List opened in view mode and captured):
```powershell
.venv\Scripts\python scripts\freefall_live_readonly.py run --observe-only
```
Expected: `read_item_api: passed`, `item_card_visual: passed`,
`verdict: ['UI CAPTURED (value not verified)', 'API PASS']`. Note the `report:` JSON path.
Brave opens a tab. That is expected; don't touch it while the run is going.

**4. Read the screen blind.** Open only
`data\screenshots\freefall\item_card_visual_03_final_evidence.jpg`. Don't open the report yet.
Check:
- the environment badge shows FQ_08122026 and NEW MKS;
- the item is IT005662;
- the number on the item tile at the right, above "PCS", is the Inventory value.

Write down that number exactly as shown.

**5. Let the framework compare** (put your number in `<value>` and the report path in `<id>`):
```powershell
.venv\Scripts\python scripts\freefall_live_readonly.py compare --report data\reports\run_<id>.json --evidence data\screenshots\freefall\item_card_visual_03_final_evidence.jpg --screen-text "<value>" --read-by claude --note "Cursor blind reading from the Item List tile"
```
Expected: `outcome: pass | UI VALUE PASS (read by claude)`. A `mismatch` or `unreadable` outcome
is a real result: report it, don't retry with a different number.

**Report back in this shape (short):**

| Check | Result |
|---|---|
| Unit tests | N passed, 1 failed (baseline `test_create_server`), regressions: none / list |
| Freefall smoke | ok / error |
| API layer | API PASS / … |
| UI capture | UI CAPTURED / BLOCKED (message) |
| Screen value vs API | UI VALUE PASS / MISMATCH / UNREADABLE (screen text, API value) |
| Report | path |
