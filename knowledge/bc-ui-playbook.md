# Driving the Business Central web client

How to open, read, change and post in BC without wasting clicks or tokens. It applies
to any agent: Claude, Cursor, Copilot, Codex, or a person writing Playwright.

Read this once. Log every new quirk in [bc-lessons.md](bc-lessons.md).

## 1. Pick the cheapest way

| Goal | Use | Cost |
|---|---|---|
| Repeatable test, CI, regression | YAML scenario with `bc_*` actions, run by Playwright | No model tokens per run |
| Exploring a new feature by hand | Browser tool + `window.__bc` helper | Small JSON per read |
| Fact check only, no UI | BC API adapter / OData (`scenarios/*/..._readonly*.yaml`) | Cheapest |
| Evidence for a report | `bc_screenshot` / one scaled screenshot at each checkpoint | Use sparingly |

### One-time setup (Claude Code and Cursor)

1. `bc-ai-testing ui login`: an Edge window opens and you sign in to BC yourself. The
   profile is saved in `data/.pw-mcp-profile` (git-ignored). The Playwright runner and the
   `bc-browser` MCP server share it, so you sign in once.
2. Claude Code reads `.mcp.json` and Cursor reads `.cursor/mcp.json`. Both start the
   `bc-browser` server (Playwright MCP 0.0.87, Edge, that profile). Approve it when the
   tool asks, then restart the chat.
3. Every page the MCP opens loads `bc_helpers.js` on its own, so `__bc` is ready. In
   `browser_evaluate`, call `() => JSON.stringify(__bc.grid('Lines'))`. Nothing needs pasting.
4. A profile can be open in one browser only. Close the MCP browser before `ui login`.

Fast rerun with no AI: `bc-ai-testing ui run <scenario-id or file>` runs the scenario's
read-only steps headless and prints the time of each action. Steps that change data are
skipped; they go through `plan create` / `submit` / `run` with approval.

Screenshots are evidence, not a way to read data. A full screenshot costs about
1,500 tokens. `__bc.grid(...)` returns the same numbers in 100–300 tokens.

## 2. Open records by URL, never by searching

```
<BC_WEB_CLIENT_URL>&page=<id>&filter='<Field>' IS '<value>'
```

- `bc-ai-testing ui url purchase_order -f "No.=26KPO0505"` prints it (aliases are in
  `src/bc_ai_testing/bc_ui/pages.yaml`).
- Several filters: `'Document No.' IS 'X' AND 'Batch No.' IS '1'`.
- Lists accept the same filter and open already filtered.
- BC adds `&bookmark=` and the table name to the URL after it loads. Ignore them.
- After navigating, wait for the page: `__bc.page().ready && !busy`. "Getting ready..."
  takes 3–8 s.

## 3. Read with the helper, not with page text

The client renders inside an `<iframe>`. `get_page_text`, `find` and `read_page` in
browser tools mostly do **not** see inside it. Use JavaScript:

1. Get the helper: `bc-ai-testing ui js` (compact, ~9.5 KB), or read
   `src/bc_ai_testing/bc_ui/bc_helpers.js`.
2. Paste it into the browser tool's "run JavaScript" once per page load. A navigation
   clears it, so paste it again. Playwright injects it on every page for you.
3. Call it and return JSON:

```js
JSON.stringify({
  page:   __bc.page(),                                  // title, ready, busy, editMode, grids, dialogs, errors
  head:   __bc.fields(['No.', 'Status', 'Vendor Invoice No.']),
  lines:  __bc.grid('Lines', {cols: ['Line No.', 'No.', 'Quantity', 'Direct Unit Cost Excl. VAT']}),
  stages: __bc.grid(null, {where: {'Batch No.': '1'}}),  // null = first visible grid
})
```

| Function | Returns |
|---|---|
| `page()` | title, ready, busy, editMode, visible grids with row counts, open dialogs, errors |
| `grids()` | every grid caption and its row count |
| `grid(caption, {cols, where, limit})` | `{caption, columns, rows:[{col: value}]}`; unknown columns come back in `missingColumns` |
| `field(name)`, `fields([...])` | card field values, by AL control name or caption; main page before FactBox |
| `allFields()` | every visible, non-empty card field (skips FactBoxes) |
| `dialogs()` | open dialogs: text and button names |
| `errors()` | inline errors and the error bar |
| `actions(filter)` | visible action and button names, for when a click "does nothing" |
| `cell(grid, keyCol, keyVal, col)` | row and column indexes plus the current value |
| `cellPoint(..., shotWidth)` / `fieldPoint(name, shotWidth)` | click point in screenshot pixels plus `onScreen` |

Grid captions on cards are the part names (`Lines`, `Upcoming Payments`). On list pages
the caption is the table name (Payment Stages: `MASQ Dlv. Batch Pmt. Stages`). Pass `null`
for "the only grid".

## 4. Change data

The order of operations matters:

1. **Released document?** Click **Reopen** first. Lines are read-only while Released, and
   an edit in the empty new-line row fails with "Status must be equal to 'Open'".
2. **Card in view mode?** `__bc.page().editMode === false` means click the pencil (button
   title "Make changes on the page"). Clicking it scrolls the page to the top, so take a
   new screenshot before the next coordinate click.
3. **Type, then Tab.** BC validates on leaving the field. Without Tab or Enter the value is
   not saved. Then wait for `busy=false`. **In a grid, also leave the row** (Up or Down
   arrow, or click another row): BC writes a list line only when focus leaves it. A value
   that was typed and tabbed, followed by navigation, shows on the page and is then gone
   (26KPO0492 line 100000). `set_cell` leaves the row for you.
4. **Read back** the field or cell with the helper, and after a fresh open when it matters.
   Do not trust the typing. A read-only cell (Quantity on a line managed by Project Planning
   Lines) ignores typing without any message. `bc_set_cell` / `bc_set_field` fail when the
   value did not stick and no dialog or error explains it. On a Warehouse Stock line,
   changing Location Code reprices the line from the item, so set the location before the
   cost.
5. **Collapsed sections** ("Batch Lines >") hold rows and actions you cannot click.
   Expand first: `bc_expand` / `BCPage.expand("Batch Lines")`. `bc_select_row` and
   `bc_set_cell` do it for you. Option fields (Reason Code) take the option's label.
   Collapsed **card FastTabs** ("Logistics & Key Dates") don't render their fields at all,
   so a read returns null. `bc_read_fields` opens every collapsed FastTab before trusting
   a null, and only when the page is idle. The four results are different: still missing
   after the open (`absent`), found only after the open (`collapsed`), null while the page
   is busy (`not_loaded`, which fails both `<present>` and `<absent>`), and already on
   the page (`visible`, so `<absent>` fails). A fifth: `hidden`. BC keeps a group or tab
   with Visible = false in the page, not displayed but with its values, so a value alone
   does not mean "shown". `hidden` passes `<absent>` and fails `<present>`; "Show more" is
   opened first so an Additional field is not taken for hidden. For "the header shows /
   hides tab X", use `bc_read_fasttabs` with `expect: {present: [...], absent: [...]}`; a
   hidden tab counts as not shown.
6. **Check `__bc.dialogs()` and `__bc.errors()`**. A confirm such as "update lines?" or
   "post?" may be waiting. A refused field value shows no dialog: it is a callout under the
   field plus a red "The page has an error" bar, which `errors()` reads. Error dialogs also
   carry "Was this information helpful? Yes / No"; `dialogs()` lists only the dialog's own
   buttons, so never answer an error with "Yes".

In Playwright (`BCPage`) this is `set_field` / `set_cell`. They find the cell by column
caption and key value, mark it with `data-bc-target`, then click, select all, type, Tab and
read back. No coordinates are involved.

With a screenshot-and-click tool:
- Screenshot frame ≠ CSS pixels. `k = screenshotWidth / innerWidth` (800 / 1443 here).
  `cellPoint(..., 800)` does the maths.
- Wide grids (page 50 Lines has 150+ columns): moving the grid from JS changes the
  element positions but not the picture. If `onScreen` is false or the screenshot
  disagrees, **drag the grid's horizontal scrollbar**. On page 50 it is at y≈498–530,
  track x 72–518 in the 800 px frame.
- After any navigation or dialog, take a new screenshot before clicking by coordinate.

## 5. Dialogs and errors

- Every Yes/No, OK or option dialog is `[role=dialog]`. Read it with `__bc.dialogs()`, then
  click the exact button name. In YAML: `{type: bc_dialog, button: "Yes", expect_text: "..."}`.
- The Post dialog on a PO has options (Receive / Invoice / Receive and Invoice): `choose:`.
- A failed post opens **Error Messages** (page 700). Read its grid, fix the first error,
  go back and post again.
- "The page is not up to date" / "another user has modified": reload the URL, then redo the
  last step.
- An action that seems to do nothing is usually a split button (shown twice), a hidden
  menu (Home / Prepare / Order / Related / Actions) or a disabled action. Call
  `__bc.actions('name')` to see what is clickable.

## 6. Flows that tripped us before

**Dimension "Same Code" blocks posting** (PROJECT on location 26PRK00058):
- PO: Order › Dimensions (header) → PROJECT = 26PRK00058 → answer **Yes** to "update
  lines?". The line Project Code column ignores input, and Line › Dimensions is disabled.
- Payment journal: set **Project Code** on the journal line. Scroll the grid right
  first, and check you are not in External Document No.

**PO receive + invoice:** Vendor Invoice No. and Invoice Received Date must be set. Then
Post... → Receive and Invoice → Yes. For delivery batches, run "Prepare Receipt" on the
batch first. It fills Qty. to Receive for that batch only.

**RFP to payment** (MASQ):
1. PO › Create RFP (New) → pick stage and tick batches.
2. RFP card (70251): Payment Date, Payment Method and Description are required before Send for Approval.
3. The approver approves. A person does this, not the agent.
4. Send to Payment Journal → journal template PAYMENTS, **our own batch** (UAT-FQ).
   Never post a shared batch with other people's lines.
5. Set Project Code if asked → Post → Yes. Check Vendor Ledger Entries and the Payment
   Stages page afterwards.

**Payment Stages (70743)**: Recalculate refreshes the amounts. Payment Attribution (70721)
explains which payment went to which batch.

## 7. Writing a new test scenario

1. Copy `scenarios/purchase/delivery_batch_adv100_value_change.yaml`.
2. Put read-only checks first, in their own step with `requires_approval: false`. They run
   with no write permit: `bc_open`, `bc_read_grid`, `bc_read_fields`, `bc_expect_dialog`,
   `bc_screenshot`, `bc_page_info`.
3. Put changes in steps with `requires_approval: true`: `bc_action`, `bc_set_field`,
   `bc_set_cell`, `bc_dialog`. Steps that post (`Post...`, `Receive and Invoice`) are refused
   unless `TEST_ALLOW_POSTING=true`.
4. Express each expectation as data:
   `expect: [{where: {Batch No.: 1}, values: {Status: Fully Paid, Outstanding: 0}}]`. Numbers
   compare as numbers, so "18,854.99" equals 18854.99.
5. Use existing records. Name them in `preconditions`.
6. New page? Add it to `src/bc_ai_testing/bc_ui/pages.yaml`. New quirk? Add it to `bc-lessons.md`.

Action reference: the docstring at the top of `src/bc_ai_testing/bc_ui/actions.py`.
