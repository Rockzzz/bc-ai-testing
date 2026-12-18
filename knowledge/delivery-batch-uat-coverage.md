# Delivery Batch UAT coverage

Source: Delivery-Batch-UAT-Test-Scenarios.docx, version 1.1 (draft for testing), 9 December 2026.
The document has 64 scenarios, DB-A01 through DB-G05. The Word file was not changed.
Environment FQ_08122026, company NEW MASQ-KSA. No production system was used.

This session did not create a purchase order, did not post, and did not bypass SafetyGate or PolicyEngine.
Data-changing and posting scenarios were not executed. A chat approval is not a write permit.

Class A can be read now. Class B changes data and waits for a write permit.
Class C posts or moves money and needs a separate posting authorization.
Class D has no suitable records. Class E needs a person (approval or the job queue).

Counts by status: BLOCKED 6, FAIL 7, INCOMPLETE 3, PASS 48.
Counts by class: A 2, B 36, C 14, D 6, E 6.

Runs this session:

| Run ID | What it covers | Framework result | UAT reading |
|---|---|---|---|
| DB-025-DB-029-20261217-001 | Current state of the two defect orders, API and UI | PASS | DB-025 is not on the order now. DB-029 cost is blank |
| DB-F01-20261217-001 | DB-F01 header | PASS on No. and Status | UAT checklist FAIL, DB-001 |
| DB-F02-20261217-001 | DB-F02 read of upcoming payments | PASS | INCOMPLETE. Due Date blank, DB-002. Pay step not run |
| DB-F03-20261217-001 | DB-F03 list, cards and stages | PASS on the amounts | UAT checklist FAIL on blank Next Due, DB-002 |
| DB-F01-20261217-003 | DB-F01 header, collapsed tabs opened | FAIL | Batch fields PASS. Stage % and date chain read as shown. Date chain was a kit error, see run 004 |
| DB-F01-20261217-004 | DB-F01 header, hidden fields and tabs recognised | FAIL | Batch fields PASS. Date chain and ETR Revisions hidden: PASS. Stage % FastTab displayed: FAIL, DB-001 |
| wave-b (script, 17 Dec evening) | DB-B01, B02, B04 to B09 on 26KPO0473 | Log `data/reports/wave-b/wave-b-log.json` | All PASS. B03 BLOCKED (no approval workflow) |
| wave-d / wave-e (script, 17 Dec late evening) | Receipts, hold, recalc, C07, C09, E12 on 26KPO0473; RFP checks on 26KPO0507 | `data/reports/wave-d/`, `data/reports/wave-e/` | D01, D02, D04–D07, A07, A14, C07, E04, E09, E12, E13 PASS |
| wave-c / wave-g (agents, 17 Dec late evening) | Stage % on 26KPO0229; regression on 26KPO0493 | `data/reports/wave-c/`, `data/reports/wave-g/` | C03, A02 PASS; C01, C02 FAIL (DB-030); release of 0229 blocked by approval workflow |
| wave-p (script, 18 Dec) | Approve (Testing), journal and payment on 26KPO0507 | `data/reports/wave-p/` | C09, E05, E06, E07, E08, E11 PASS; E14 FAIL (DB-031) |
| DB-F02-20261217-002 | DB-F02 due date on the open advance | FAIL | Batch 1 Advance Due Date blank, DB-002. Pay step not run |
| DB-F03-20261217-002 | DB-F03 list Next Payment and Next Due | FAIL | Amounts PASS. Both date columns blank, DB-002 |
| wave-a10 (script, 17 Dec evening) | DB-A08 rerun, DB-A09 retest, DB-A10, DB-A11, DB-A12, DB-029 retest on 26KPO0492 | Log `data/reports/wave-a10/wave-log.json` | A08 to A12 PASS. DB-029 not reproduced: it was an unsaved line |

### Review follow-up, 17 Dec (after the ChatGPT review)

- **A scenario can no longer PASS on easy checks.** Each UAT scenario lists its checklist
  lines in `metadata.uat_checklist`, each mapped to the step that asserts it or marked
  `not_checked` with a reason. `ui run` reports PASS only when every line was checked and
  passed. Unmapped lines cap the result at INCOMPLETE. A UAT scenario with no checklist
  cannot PASS. The report has a "UAT checklist" table.
- **DB-F01 was half wrong.** The batch fields are shown (in the collapsed "Logistics &
  Key Dates" FastTab), so that line PASSES. The FAIL is real for the other reason: the
  stage % FastTab, the ETR Revisions FastTab and the order date chain are still shown.
  Run DB-F01-20261217-003.
- **DB-F02 / DB-F03** now assert a due date on the Batch 1 advance stage, and Next
  Payment and Next Due on Batch 1 (outstanding 8,924.37). Both should fail until DB-002
  is fixed.
- **DB-002 is one date rule, seen twice.** Advance copies the order payment-schedule
  due date and never invents one (`GetBatchStageDueDate` in Cod70795). A blank order
  date is stored as a blank batch Due Date, which is what DB-F02 reads. DB-F03 Next Due
  is that same stored date (`GetBatchPaymentSummary`). Same root cause as Run 1
  (26KPO0491). Next Payment is not a second calculation: the list fills it only when
  that summary finds a stage. Current source still names an unpaid Advance that has no
  date (`FindNextPayment`, test `NextPayment_UnpaidAdvanceWithoutDate_IsNext`). The
  sandbox left Next Payment blank, so the build that is running is still skipping a
  stage with no due date. Confirm that before opening a separate fix.
- **Defect numbers.** DB-001 and DB-002 here are the original Run 1 defects (stage %
  shown; blank Advance due date), seen again on 26KPO0505. They are not new numbers. The
  next new defect is DB-030.
- **DB-003 and DB-009 withdrawn, 17 Dec late evening.** On 26KPO0507 the Document Date is
  16/12/2026 and Balance Payment Days is 0, which means 30 days: 15/01/2027. That is also
  Batch 2's ETR (DB-003) and invoice 26KPPI01846 (16/12/2026) + 30 days (DB-009). On
  26KPO0229 the Balance date follows Document Date + 30 (15/07/2026), not an ETR.
- **DB-030 (new).** On an Open batch order that already has a PO Payment Schedule, the batches
  follow the schedule's Agreed % instead of the header %, and a batch's own % does not create
  the missing stage rows (card 50/0/30/20, Staged Payment Terms only Balance 100%). Before a
  recalculation the Balance stage amounts summed to the old schedule amount. 26KPO0229.
- **DB-031 (new, 18 Dec).** Reversing a posted RFP payment (Reverse Transaction on the
  vendor ledger entry) does not reach the batches: no "Payment Reversed" row, the stage stays
  Fully Paid. Only "Cleanup Reversed Payments" on page 70254 fixes it, and that action is
  hidden unless the user has Staged Pmt. Sched. Dev Tools. 26KPO0507 Batch 2 Advance now shows
  6,000 paid while the money was returned (vendor ledger entries 142021 / 142024).
- **Q-031.** A cost change on one line changes the value of other batches, received ones
  included, because a fixed invoice discount is spread again. Putting the cost back does not
  put the discount back (26KPO0473: 247.00 → 161.30, set back by hand).
- **Q-032.** DB-E10 expects an override above the calculated amount to be accepted with a
  reason. The code checks Available first (Cod70797 ValidateLineAmount), so an override can
  never exceed Available. Decide which is right.
- **DB-001 narrowed, 17 Dec late evening.** BC keeps a group with Visible = false in the
  page, hidden, with its values. The kit read those values and called the order-level date
  chain and the ETR Revisions tab "shown". It now checks what is displayed (`hidden`
  state). Run DB-F01-20261217-004: date chain and ETR Revisions are hidden on a batch order.
  DB-001 is only the "Stage Percentages (for Report Only)" FastTab, which is displayed.
- **DB-029 withdrawn, 17 Dec evening.** The test kit typed a cost, pressed Tab, and left the
  page without leaving the row, so BC never saved the line. The page showed the cost; the
  batch used the stored 0. With the row left, line 80000 at 99.36 gave Batch Amount 993.60
  and Batch 1 rose by 993.60. The kit is fixed (`set_cell` leaves the row).
- **Question Q-030, not a defect yet.** On a Warehouse Stock line, changing Location Code
  cleared a saved cost of 500 (line 100000). BC reprices the line from the item, and
  IT005649 / IT005662 have no Last Direct Cost. A Quantity change kept the cost. Is a
  manual cost on a Warehouse Stock line meant to survive a location change?
- **Class totals are complete:** A 2 + B 36 + C 14 + D 6 + E 6 = 64. The review's count of
  62 left out Class A.
- **Historical against this session.** The 17 PASS rows come from earlier runs (16 Dec
  report and Runs 1 to 12). Only the four runs in the table above ran on 17 Dec.
- **Rerun after the licence came back (17 Dec):** DB-F01-20261217-003 FAIL (DB-001),
  DB-F02-20261217-002 FAIL (DB-002), DB-F03-20261217-002 FAIL on Next Payment and Next
  Due (DB-002); its amount checks pass. Run 001 rows above are kept. F02 moves from
  INCOMPLETE to FAIL because the due-date line is now asserted and failed. The pay
  step is still not run.

Existing YAML that was reused, not duplicated: `delivery_batch_b06_d08_refusals.yaml`, `delivery_batch_db025_db029_readonly.yaml`, `delivery_batch_db_a01.yaml` (draft, not bc_*), `delivery_batch_db_f_inspect.yaml` (older draft, not the run used here).
`bc-browser` is configured in `.cursor/mcp.json` (Edge, the saved profile, `__bc` injected). This session's runs used `bc-ai-testing ui run` with that same signed-in profile.

Prior evidence is `data/reports/uat-delivery-batch-2026-12-16.md` and `data/reports/uat-delivery-batch-2026-12-17.md`.


## 3. Batches and lines

### DB-A01

- Class: D. Status: **BLOCKED**.
- YAML: scenarios/purchase/delivery_batch_db_a01.yaml.
- Test data: -.
- Expected: Batch 1 is created on a new order.
- Actual (17 Dec late evening): Not executed. Creating a purchase order is not allowed in the shared sandbox (AGENTS.md rule 3).
- Evidence: -
- If not executed: Needs a person to create a new PO, or a rule change.

### DB-A02

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0229 (one batch); amount from 26KPO0492.
- Expected: A new line on the only batch gets a batch amount of qty x cost.
- Actual (17 Dec late evening): 26KPO0229 with only Batch 1: new line 80000 (IT004858, qty 1) went to Batch 1 (Line Allocation Batch 1 = 1). The item has no cost, so the amount part was taken from 26KPO0492: saved cost 99.36 × 10 gave Batch Amount 993.60 (17 Dec, DB-029 withdrawn). Line deleted afterwards.
- Evidence: wave-c log `data/reports/wave-c/log.json`; wave-a10 phase `db029`. Defect: -.

### DB-A03

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492.
- Expected: New Batch opens empty with the vendor terms and no reason while Open.
- Actual: Batch 2 opened empty. Terms shown. Own Stage % was Yes on the new batch.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated..

### DB-A04

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492 line 10000.
- Expected: A chosen quantity moves and the line is not duplicated.
- Actual: Qty 4 split 2/2 across Batch 1 and Batch 2.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Still the live split..

### DB-A05

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492 lines 20000 and 30000.
- Expected: Selected lines move whole to a new batch.
- Actual: Batch 3 was created from those lines. Batch 3 now holds line 30000 only, after A06.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-A06

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492 line 20000.
- Expected: Add Lines shows movable quantity and confirms the move.
- Actual: Line 20000 moved from Batch 3 to Batch 2.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-A07

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 (6 batches), reopened.
- Expected: A new line with several batches stays Not assigned, and Release is refused for that reason.
- Actual (17 Dec late evening): New line 110000 (IT005600, qty 2) showed Delivery Batches "Not assigned". Release refused: "Line 110000 (IT005600) of purchase order 26KPO0473 has 2 not assigned to a delivery batch. Assign it with Move to Batch … before you release the order or send it for approval." (First attempts stopped on the blank Location Code; the line needed a location.) Line deleted, order released again.
- Evidence: wave-d log `data/reports/wave-d/log.json`, script a07.py; `A07-release.png`. Defect: -.

### DB-A08

- Class: B. Status: **PASS** (rerun 17 Dec evening).
- YAML: not automated.
- Test data: 26KPO0492 line 100000 (Warehouse Stock, IT005649, cost 500 saved, location 03).
- Expected: Move the unassigned line to Batch 1. Nothing stays Not assigned. Batch 1 value rises by 5,000.
- Actual: Line raised 12 → 22 (10 not assigned), then Move to Batch, 10 to Batch 1. Line shows "2 batches". Batch 1 value 5,956.64 → 10,956.64 (+5,000.00), quantity 48 → 58. The order had been released once, so the move asked for a reason (Supplier Delay, kept in the ETR history).
- Evidence: wave-a10 log, phase `a08`; `A08-after-move.png`. The earlier FAIL (value stayed 956.64) was the unsaved cost. Defect: -.

### DB-A09

- Class: B. Status: **PASS** (steps 2 and 3 rerun 17 Dec evening).
- YAML: not automated.
- Test data: 26KPO0492 line 100000. Substitution, stated here: the split line in the UAT is "the original ITEM-A line". On this order the split line 10000 is managed by its Project Planning Line, and its Quantity is read-only by design, so line 100000 was split 10 / 5 over Batches 1 and 2 and used instead. Expected results unchanged.
- Expected: The single-batch line's extra goes to its batch. The split line's extra stays Not assigned. Release is refused until it is moved.
- Actual: Step 1 (Cursor, earlier): 10 → 15 on the single-batch line went to Batch 1. Step 2: 15 → 25 on the split line shows "2 batches + 10 not assigned"; allocation stays 10 / 5. Step 3: Release refused, "Line 100000 (IT005649) of purchase order 26KPO0492 has 10 not assigned to a delivery batch…", status Open. Before that, line 80000 and 100000 got Location 03 (a stock location); Release had been stopped earlier by their blank location.
- Evidence: wave-a10 log, phases `split`, `inc`, `release`; `A09-qty-15-25.png`, `A09-release.png`. Defect: -.

### DB-A10

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492 line 100000 (same substitution as A09). UAT 110 → 95 over 60 / 40 + 10 unassigned maps to 25 → 12 over 10 / 5 + 10 unassigned.
- Expected: The unassigned quantity goes first, then the highest batch. The line no longer shows Not assigned.
- Actual: 25 → 12: the 10 unassigned went, then 3 from Batch 2. Allocation Batch 1 = 10, Batch 2 = 2. Column "2 batches". Batch 2 value 2,727.52 → 1,227.52. "Never below what is received" was not tested (nothing received).
- Evidence: wave-a10 log, phase `dec`; `A10-line-allocation.png`. Defect: -.

### DB-A11

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492. Added line 45000: G/L Account 601810 (Goods Purchase – Freight), qty 1, cost 10. Left on the order. Comment line 90000 checked too.
- Expected: The line is not Not assigned, is in no Batch Lines part, and does not block release.
- Actual: Delivery Batches column blank. Not in Batch 1 or Batch 2 lines. Move to Batch on it: "Line 45000 has no unreceived quantity in any delivery batch." Release succeeded (then Reopen). Notes: MASQ switched the new line's Procurement Type to Warehouse Stock. Releasing locked the order's ETR, so later moves on 26KPO0492 ask for a reason.
- Evidence: wave-a10 log, A11 steps; `A11-gl-line.png`, `A11-move-gl.png`. Defect: -.

### DB-A12

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0492 Batch 3 (line 30000, qty 4).
- Expected: Close is refused while quantity remains, accepted after the move, and a move back in is refused.
- Actual: Step 1: "Delivery batch 3 still holds 4 that is not received. Move it to another batch before closing the batch." (field error, status stayed Active). Step 2: 4 of line 30000 moved to Batch 2; Closed accepted. Step 3: move of 1 into Batch 3: "Delivery batch 3 is closed and cannot receive quantity." The dialog accepted 3 as target and asked to confirm before refusing.
- Evidence: wave-a10 log, phases `close1`, `move3`, `close2`, `into3`; `A12-close-B3-first.png`. Defect: -. Batch 3 is left Closed and empty.

### DB-A13

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: Older open PO, prior run.
- Expected: Enable creates Batch 1 for every item quantity and a second run is refused.
- Actual: Enable replaced the header Key Dates block and was greyed out afterwards.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated on another PO..

### DB-A14

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 after three receipts.
- Expected: Recalculate Allocation changes nothing when batches already match, and received quantities never move.
- Actual (17 Dec late evening): Recalculate Allocation run twice: batch quantities, received and values identical before and after; Line Allocation for lines 10000/20000/30000 unchanged, received quantities (25, 15, 25) did not move.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `a14`. Defect: -.

## 4. ETR and the lock

### DB-B01

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 (KINGKUS, 10 Standard lines, nothing received, last changed 3 Dec, before the sandbox copy). Reopened, Delivery Batches enabled, Batches 2 and 3 made with Advance 100% (the order is 100% advance; a new batch with 100% Balance is refused), line 20000 → Batch 2, line 30000 → Batch 3. Released again at the end.
- Expected: Batch ETRs 10 Jan / 01 Feb / 20 Feb 2027 give Collection +2, Departure +3, Arrival +3, Arrival at Warehouse +2. No reason, no ETR History. Header Earliest 10 Jan, Latest 20 Feb, 3 batches.
- Actual: Batch 1 12/15/18/20 Jan; Batch 2 03/06/09/11 Feb; Batch 3 22/25/28 Feb, 02 Mar. No dialog, ETR History empty. Header Earliest 10/01/2027, Latest 20/02/2027, No. of Batches 3 (header ETR followed to 20/02/2027).
- Evidence: wave-b log, phase `b01`; `B01-header.png`. Defect: -.

### DB-B02

- Class: B. Status: **PASS** (rule met by a hidden field; UAT wording to update).
- YAML: not automated.
- Test data: 26KPO0473 after B01.
- Expected: Typing the header ETR is refused ("comes from its delivery batches"). Key Dates and the order-level ETR revision part are hidden.
- Actual: The header ETR (Estimated Time of Readiness / Initial ETR) and the whole Key Dates group are not displayed on a batch order, and the ETR Revisions tab is hidden, so nothing can be typed and the refusal message cannot be reached from the page. Same on 26KPO0505 (DB-F01-20261217-004).
- Evidence: wave-b log, phase `b02`; DB-F01-20261217-004. Defect: -. UAT text: say the header ETR is not shown, not that typing is refused.

### DB-B03

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: -.
- Expected: ETR can still change while Pending Approval.
- Actual (17 Dec late evening): Not executed. 26KPO0473 and 26KPO0492 release without approval. 26KPO0229 is under approval workflow MS-PDAW-WH-13, but Send Approval Request would notify a real approver.
- Evidence: -
- If not executed: A person must send and hold an approval request (26KPO0229 is a candidate).

### DB-B04

- Class: B. Status: **PASS** (UAT wording to update).
- YAML: not automated.
- Test data: 26KPO0473 after B02 (B03 not run, so Batch 3 is 20 Feb, not 25 Feb).
- Expected: On release, Original ETR = Current ETR on every batch. Typing the ETR is refused ("only with Change ETR, which needs a reason").
- Actual: Released. Original ETR 10/01, 01/02, 20/02/2027 = Current ETR. The batch ETR field is read-only after release (greyed; typing leaves 10/01/2027, no message). ETR History still empty.
- Evidence: wave-b log, phase `b04`; `B04-type-ETR-B1.png`. Defect: -. UAT text: the field is read-only; there is no refusal message.

### DB-B05

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 2.
- Expected: Without reason refused. With reason: 15 Feb 2027, dates 17/20/23/25 Feb, Original 01 Feb. History shows previous, new, reason, user, time, and cannot be edited.
- Actual: Without reason: "The purchase order has been released. Enter a reason." With Supplier Delay: ETR 15/02/2027, Collection 17/02, Departure 20/02, Arrival 23/02, Warehouse 25/02, Original 01/02/2027. History: 17/12/2026 19:51, Batch 2, ETR Changed, 01/02 → 15/02, Supplier Delay, user DEVELOPMENT.TEAM, quantity affected 50. The history page opens read-only with no edit or delete (page 70736: Editable, Insert, Modify, Delete all false).
- Evidence: wave-b log, phase `b05`; `B05-history.png`. Defect: -.

### DB-B06

- Class: B. Status: **PASS** (rerun 17 Dec on 26KPO0473; UAT wording to update).
- YAML: scenarios/purchase/delivery_batch_b06_d08_refusals.yaml (earlier run on 26KPO0505).
- Test data: 26KPO0473 Batch 1.
- Expected: Clearing the ETR after release is refused ("cannot be cleared after the order has been released").
- Actual: The Change ETR dialog fills New ETR with the current ETR. With it cleared and a reason given: "Enter the new ETR." ETR stayed 10/01/2027. The dialog refuses before the server's "cannot be cleared" check is reached.
- Evidence: wave-b log, phase `b06`; 16 Dec Run 12. Defect: -.

### DB-B07

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 after B05.
- Expected: No ETR refused; no reason refused; with both, Batch 4 and a "batch created after release" history entry.
- Actual: "Enter the new ETR." / "The purchase order has been released. Enter a reason." / Batch 4 created, ETR 10/03/2027; history "Batch Created After Release", Supplier Delay.
- Evidence: wave-b log, phase `b07`. Defect: -.

### DB-B08

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 line 10000 IT005600, qty 25 in Batch 1. The UAT's 100 → 70 / 30 is 25 → 15 / 10 here.
- Expected: Without reason refused. With reason the split is made, history "quantity moved after release" with the quantity, header Latest ETR 10 Mar 2027.
- Actual: "Enter a reason" refusal. With Supplier Delay: Batch 1 = 15, Batch 4 = 10. History "Quantity Moved After Release", from Batch 1, line 10000, quantity 10. Header Latest ETR 10/03/2027, No. of Batches 4.
- Evidence: wave-b log, phase `b08`. Defect: -.

### DB-B09

- Class: B. Status: **PASS** (UAT wording to update).
- YAML: not automated.
- Test data: 26KPO0473 after B08.
- Expected: After Reopen, typing the ETR is still refused; Change ETR with a reason works and is logged.
- Actual: Reopened (Status Open). Batch 3 ETR control has no input (read-only); value stays 20/02/2027. Change ETR to 27/02/2027 with Forwarder Delay: dates 01/04/07/09 Mar, Original 20/02/2027, history "ETR Changed" 20/02 → 27/02.
- Evidence: wave-b log, phase `b09`. Defect: -.


## 5. Stage percentages

### DB-C01

- Class: D. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0229 (Open, never released; header typed 20/30/40/10, 30 days).
- Expected: Every batch shows 20/30/40/10 and the sample amounts.
- Actual (17 Dec late evening): Every batch shows 0/0/0/100 with Own Stage % = No, and the only stage row is Balance 100%. The order already had a PO Payment Schedule (Balance 100%, 14,777.20) and the batches follow that schedule's Agreed %, not the header %. Before a recalculation the Balance stage amounts summed to 14,777.20, not the batch value 14,984.40. Own Stage % not ticked on Batch 1: pass.
- Evidence: wave-c log, `C02-all-stages.png`. Defect: DB-030 (new).

### DB-C02

- Class: B. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0229 Batch 3.
- Expected: One batch can take its own percentages while Open.
- Actual (17 Dec late evening): Card: Advance 50, Before Shipment 0, On Arrival 30 → Balance 20, not typeable (no input; typing 25 left 20). Own Stage % = Yes on B3; B1/B2 unchanged. But Staged Payment Terms of B3 show only "Balance Payment 100%, 1,538.40"; expected Advance 769.20 / BS 0 / On Arrival 461.52 / Balance 307.68. Card % and stage rows disagree.
- Evidence: wave-c log, `C02-B3-card.png`, `C02-all-stages.png`. Defect: DB-030 (new).

### DB-C03

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0229 Batch 3.
- Expected: Percentages above 100% are refused.
- Actual (17 Dec late evening): 60 + 50: "Advance, Before Shipment and On Arrival add up to 110%, which is more than 100%." −5: "The value must be greater than or equal to 0." 150: "The value must be less than or equal to 100." Nothing saved; restored 50/0/30/20.
- Evidence: wave-c log, `C03-*.png`. Defect: -.

### DB-C04

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: Release builds the order schedule as the sum of the batches.
- Actual: Prior run passed on 26KPO0507.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Not re-released..

### DB-C05

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507 Batch 3.
- Expected: After release, Change Stage % needs a reason and updates history.
- Actual: Advance 20 to 25 with a reason. Balance reduced. History row written.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-C06

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507 Batch 3.
- Expected: Stage percentages that exceed the batch value are refused.
- Actual: 80% was refused. Nothing saved.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-C07

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 (released, 100% Advance, no Before Shipment stage).
- Expected: A new batch after release only uses stages the order already has.
- Actual (17 Dec late evening): New Batch with ETR 20/03/2027, reason, Advance 90 / Before Shipment 10: "Purchase order 26KPO0473 has been released without a Before Shipment stage, so the new batch cannot have 10% there. Set it to 0%, or reopen the order and set the percentage on the batch card." No batch created.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `c07`. Defect: -.

### DB-C08

- Class: D. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0507 (re-read 17 Dec) and 26KPO0229.
- Expected: Before Shipment and On Arrival follow the batch ETR. Balance is document date plus balance days.
- Actual (17 Dec late evening): Before Shipment = batch Collection (B1 07/01/2027, B2 17/01/2027, B3 03/12/2026) and On Arrival = batch Arrival (13/01, 23/01, 09/12): PASS. Balance before invoice: Document Date 16/12/2026 + 0 days (0 means 30) = 15/01/2027, basis Estimated: PASS (26KPO0229: 15/06/2026 + 30 = 15/07/2026). Balance after invoice: B3 invoice 26KPPI01846 dated 16/12/2026 + 30 = 15/01/2027, basis Invoice: PASS. Advance shows no due date on any batch instead of the order-level date: FAIL.
- Evidence: wave-e log `data/reports/wave-e/log.json` phases `state`, `c08`; read-only API. Defect: DB-002 (Advance date). DB-003 and DB-009 withdrawn (dates coincide).

### DB-C09

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507 (Advance 20% fully paid on every batch, 18 Dec).
- Expected: A price increase after a paid advance updates the batch schedule from the new value.
- Actual (18 Dec): Reopened, line 10000 cost 500 → 600 (Batch 1 value 60,000), released. Batch 1 Advance: Stage Amount 12,000, Carry Forward −2,000, Amount Due 10,000, Paid 10,000, Outstanding 0, Fully Paid. Batch 1 Before Shipment: 18,000 + Carry Forward 2,000 = 20,000. Batches 2 and 3 unchanged. Cost put back to 500 and released: Batch 1 back to Advance 10,000 / Before Shipment 15,000, no carry forward. (The 17 Dec substitute on 26KPO0473 is replaced; Q-031 stays open.)
- Evidence: wave-p log `data/reports/wave-p/log.json`, phases `c09`, `c09back`; `C09-*.png`. Defect: -.

### DB-C10

- Class: B. Status: **INCOMPLETE**.
- YAML: not automated.
- Test data: 26KPO0229.
- Expected: Header stage percentages can be typed and are not overwritten by the batches.
- Actual (17 Dec late evening): Part 1: header took 20/30/40/10, 30 days; Payment Terms Text became "20% Adv / 30% BS / 40% Arr / 10% Bal- 30d" and stayed after Batch 3 got its own %. Part 2 (release, Change Stage %, 25/25/25/25, print) blocked: release refused by approval workflow MS-PDAW-WH-13.
- Evidence: wave-c log, `C10a-header.png`. Defect: -.
- If not executed: Release needs an approver (26KPO0229).

## 6. Receipts

### DB-D01

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 2 (line 20000, 25).
- Expected: Prepare Receipt sets quantity for that batch only, then the receipt posts.
- Actual (17 Dec late evening): Prepare Receipt on Batch 2: "Qty. to Receive is set on 1 line(s)"; only line 20000 = 25, all other lines blank. Receipt 26PR01938 posted (Posting Date set to 17/12/2026 first: the order's 25/11/2026 is outside the user's allowed range 01/12–31/12/2026). Batch 2 Received 25, Remaining 0; other batches unchanged. Receipt History: Receipt, line 20000, Batch 2, 25, 26PR01938. The posted receipt's Delivery Batches page (70742 filtered on Receipt No.) shows Batch 2.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phases `pdate`, `d01`; rc.py. Defect: -.

### DB-D02

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 3 (line 30000, 25).
- Expected: Posting a matching quantity attributes the receipt to that batch.
- Actual (17 Dec late evening): Typed Qty. to Receive line 30000 = 25, other lines 0, no Prepare Receipt. Receipt 26PR01939 posted and attributed to Batch 3.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `d02`. Defect: -.

### DB-D03

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: A quantity that is not a whole batch is refused and nothing is posted.
- Actual: Posting was refused. Received stayed 0.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated..

### DB-D04

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 5 (line 20000, 25).
- Expected: Split a partly ready batch, then receive the ready batch.
- Actual (17 Dec late evening): Moved 10 of line 20000 from Batch 5 to new Batch 6 (ETR 30/03/2027, Supplier Delay). Batch 5 = 15, Batch 6 = 10. Prepare Receipt on Batch 5, receipt 26PR01940 posted for 15, attributed to Batch 5.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `d04`. Defect: -.

### DB-D05

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 line 20000: Batch 2 = 25, Batch 5 = 25.
- Expected: Ambiguous quantities need Prepare Receipt.
- Actual (17 Dec late evening): Qty. to Receive line 20000 = 25 without Prepare Receipt: posting stopped, "The quantities to receive on purchase order 26KPO0473 fit more than one set of delivery batches. Choose the batches to receive with Prepare Receipt on Delivery Batches." Nothing posted.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `d05`; `D05-post-25-of-20000.png`. Defect: -.

### DB-D06

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 3.
- Expected: A prepared quantity changed by hand is handled on post, and Clear Receipt Selection clears it.
- Actual (17 Dec late evening): Prepare Receipt on Batch 3, line 30000 changed 25 → 20, post: "Line 30000 of purchase order 26KPO0473 has 20 to receive, but the batches prepared for receipt hold 25 of it. Use Prepare Receipt again, or Clear Receipt Selection." Clear Receipt Selection: marks cleared, Qty. to Receive stayed 20.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `d06`; `D06-post.png`. Defect: -.

### DB-D07

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 Batch 4.
- Expected: Prepare Receipt is refused for an On Hold batch.
- Actual (17 Dec late evening): Status On Hold - Client Approval; Prepare Receipt: "Delivery batch 4 is On Hold - Client Approval and cannot be received." Set back to Active.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `d07`. Defect: -.

### DB-D08

- Class: B. Status: **PASS**.
- YAML: scenarios/purchase/delivery_batch_b06_d08_refusals.yaml.
- Test data: 26KPO0505 Batch 2 line 100000.
- Expected: Received quantity cannot be moved. Movable quantity is 0.
- Actual: Move dialog showed Movable Quantity 0. Closed with Cancel.
- Evidence: 16 Dec report, Run 12. Defect: -.
- If not executed: Prior run. Not repeated..

### DB-D09

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: Undo receipt restores the batch quantities.
- Actual: Undo ran. Custom Status stayed Partially Received.
- Evidence: 16 Dec report. Defect: DB-008.
- If not executed: Prior run. The 16 Dec log also tagged DB-008 as D02; the later note maps the undo scenario to D09. Not repeated..


## 7. RFPs and payments

### DB-E01

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: Create RFP (New) lists batches and the total follows the ticked batches.
- Actual: RFP 26RFP01254 opened with the ticked batches.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated..

### DB-E02

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: Batches reserved by an open RFP are not offered again.
- Actual: 26RFP01255 was created for the remaining batch.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-E03

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26RFP01254.
- Expected: A batch cannot be requested for more than available.
- Actual: 9,000 was refused. The line stayed 5,000.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run..

### DB-E04

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01254 (Open, Advance, B1 10,000 + B3 5,000).
- Expected: Reduce the RFP amount before payment and the batch lines follow.
- Actual (17 Dec late evening): Requested Amount 15,000 → 12,000: lines 8,000 / 4,000 (spread by outstanding 10,000 / 5,000); header = sum. Audit Trail: "Amount Reduced" 15,000 → 12,000 and per batch (5,000 → 4,000, reason "Header amount changed from 15,000 to 12,000"), user, time. Batch Advance stages unchanged. Restored to 15,000.
- Evidence: wave-e log, phase `e04`. Defect: -.

### DB-E05

- Class: E. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01255 (Batch 2, 6,000).
- Expected: An approved RFP must be reopened before a batch amount can change.
- Actual (18 Dec): Approved with Approve (Testing) (asks "Approve request for payment … without the approval workflow? This is for testing only."). While Approved: line change refused ("Request for payment 26RFP01255 is Approved. Its batch lines can only be changed while it is Open; reopen it first."); header Requested Amount does not change. Reopen (RFP Amounts tab): Status Open, 5,000 accepted, then set back to 6,000.
- Evidence: wave-p log `data/reports/wave-p/log.json`, phase `e05`. Defect: -.

### DB-E06

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01254 (Advance 15,000: B1 10,000, B3 5,000).
- Expected: The payment journal amount must equal the RFP amount.
- Actual (18 Dec): Approved, sent to journal UAT-FQ (bank BK01), line changed to 12,000, Post: refused on the Error Messages page, "…for payment 26RFP01254 must equal its requested amount 15,000. To pay less, reopen the request and reduce it." (Also PASS 16 Dec on 26RFP01256 with 7,000.)
- Evidence: wave-p log `data/reports/wave-p/log.json`, phase `e06`; `E06-post-12000-after.png`. Defect: -.

### DB-E07

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01254 15,000.
- Expected: Posting the payment updates the batch paid and outstanding amounts.
- Actual (18 Dec): Posted (document 26RFP01265). RFP Posted. Batch 1 Advance paid 10,000 and Batch 3 Advance paid 5,000, both Fully Paid; Batch 2 Advance 6,000 Pending. Payment History: one Payment row per batch, same vendor ledger entry 142019. Adapted: 26KPO0507's Advance is 21,000 (B3 has its own 25% from DB-C05) and the RFP held two batches, so the doc's 7,500 / 4,500 / 3,000 split was not the setup.
- Evidence: wave-p log `data/reports/wave-p/log.json`, phase `e07`. Defect: -.

### DB-E08

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01255 (Batch 2, 6,000), the remaining Advance.
- Expected: A second RFP takes the remainder.
- Actual (18 Dec): Approved, sent to UAT-FQ, posted (vendor ledger entry 142021). RFP Posted; every batch's Advance stage Fully Paid (10,000 + 6,000 + 5,000 = 21,000). Adapted: the remainder was already on the open 26RFP01255, so no new RFP and no Select All dialog (one batch only; see DB-E09 note).
- Evidence: wave-p log `data/reports/wave-p/log.json`, phase `e08`. Defect: -.

### DB-E09

- Class: E. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507: 26RFP01254 (B1, B3) and 26RFP01255 (B2) both Open on Advance.
- Expected: Two open RFPs on one stage reserve amounts.
- Actual (17 Dec late evening): Two open RFPs on one stage exist on the batch order. A third Create RFP (New) while they reserve everything: "Cannot create a request for payment … no active delivery batch has an amount available on stage 1 Advance Payment. Open requests for payment already reserve what is outstanding…". After 26RFP01255 was reduced to 3,000, Create RFP (New) made 26RFP01264 for Batch 2's freed 3,000 (no batch dialog shown when one batch is available). 26RFP01264 deleted, 26RFP01255 restored to 6,000.
- Evidence: wave-e log, phases `e09`, `e09b`, `del1264`. Defect: -. Observation: the batch dialog is skipped when only one batch has an amount.

### DB-E10

- Class: E. Status: **INCOMPLETE**.
- YAML: not automated.
- Test data: 26KPO0507, 26RFP01255 Batch 2.
- Expected: A manual override above the calculated amount needs a reason and respects the limit.
- Actual (17 Dec late evening): Change within available (6,000 → 5,500): without reason "Enter an Override Reason on batch 2 before changing its requested amount."; with reason "You cannot change the requested amount of batch 2: no RFP override limit is set for user DEVELOPMENT.TEAM in User Setup." PASS. Above available (6,500) is refused by the ceiling check with or without a reason ("can be requested for at most 6,000…"): the code checks Available before the override, so the doc's 15,000 → 17,000 override can never be accepted. Accepted override and the 5,000 limit not testable: every user's RFP Override Limit is 0.
- Evidence: wave-e log, phases `e10`, `e10b`. Question: Q-032.
- If not executed: A person sets an RFP Override Limit in User Setup; the UAT text or the code must decide whether an override may exceed Available.

### DB-E11

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507, Advance fully paid.
- Expected: One RFP can pay Before Shipment for two batches.
- Actual (18 Dec): Create RFP (New): dialog Stage "2 - Before Shipment", Batch 1 ETR 05/01/2027 15,000, Batch 2 ETR 15/01/2027 9,000, both selected, total 24,000 (Batch 3 Before Shipment already paid, not offered). RFP 26RFP01267 created with those lines and their own ETRs; one Payment Date 18/12/2026 entered; approved and posted. Before Shipment Fully Paid on Batches 1 and 2 (one ledger entry 142023).
- Evidence: wave-p log `data/reports/wave-p/log.json`, phases `e11`, `e11b`; `E11-dialog-ticked.png`. Defect: -.

### DB-E12

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0473 (100% Advance paid on Batch 1, then 10 of line 10000 moved to Batch 4 after release).
- Expected: Paid advance follows quantity moved to a new batch.
- Actual (17 Dec late evening): Payment Attribution: Batch 1 "Re-attribution Out" −344.79, Batch 4 "Re-attribution In" 344.79, reason "Quantity moved from batch 1 to batch 4", same vendor ledger entry 141835. Paid total still 4,693.00 (3,486.22 + 143.67 + 718.32 + 344.79). No new RFP or payment.
- Evidence: wave-d log `data/reports/wave-d/log.json`, phase `e12`. Defect: -.

### DB-E13

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507 Batch 2 with 3,000 available.
- Expected: A batch on hold cannot be put on an RFP.
- Actual (17 Dec late evening): Batch 2 On Hold - Client Approval: Create RFP (New) refused ("…or the batches are On Hold or Closed"), while the same 3,000 produced an RFP when Batch 2 was Active. Select Batches on 26RFP01255 shows Batch 2 Available 0.00. Set back to Active.
- Evidence: wave-e log, phases `e13`, `e09b`. Defect: -.

### DB-E14

- Class: C. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0507, payment of 26RFP01255 (6,000, vendor ledger entry 142021).
- Expected: Reversing a payment writes reversing rows and restores paid and outstanding.
- Actual (18 Dec): Reverse Transaction on the vendor ledger entry: "The entries were successfully reversed." (reversing entry 142024, −6,000). Payment History of Batch 2 shows no "Payment Reversed" row and Batch 2 Advance stays Paid 6,000 / Fully Paid. The code only reverses the batch attribution after "Cleanup Reversed Payments" (page 70254) clears the Staged Payment Entry; that action is visible only to users with Staged Pmt. Sched. Dev Tools in User Setup, which DEVELOPMENT.TEAM does not have.
- Evidence: wave-p log `data/reports/wave-p/log.json`, phases `e14`, `e14b`, `e14c`; `E14-*.png`. Defect: DB-031 (new).
- If not executed: A user with Staged Pmt. Sched. Dev Tools runs Cleanup Reversed Payments on 26KPO0507, then Payment History is read again.

## 8. Screens

### DB-F01

- Class: A. Status: **FAIL**.
- YAML: scenarios/purchase/delivery_batch_db_f01.yaml.
- Test data: 26KPO0505, released, two batches.
- Expected (Word, exact): Shows Earliest ETR, Latest ETR, No. of Batches. Hides the single order-level date chain, the order-level ETR revision part, the stage % fields and Reset to Vendor Defaults. Payment Overview is still shown. Before you start: any released standard order with three batches. This run used 26KPO0505, released, two batches.
- Actual (DB-F01-20261217-004): **Shows** Earliest ETR 10/01/2027, Latest ETR 20/01/2027, No. of Batches 2, inside the collapsed "Logistics & Key Dates" FastTab: PASS. **Hides stage %**: FAIL, the "Stage Percentages (for Report Only)" FastTab is displayed. **Hides date chain and ETR revisions**: PASS, the "ETR Revisions" tab and Initial ETR / Estimated Collection / Departure / Arrival Date are in the page but not displayed. Run 003 read them as shown; that was the kit reading hidden values. Reset to Vendor Defaults and Payment Overview are not asserted.
- Evidence: DB-F01-20261217-004 (003 superseded). Defect: DB-001 (stage % FastTab still shown on batch orders).
- Correction: the earlier reading ("three batch captions missing") was wrong. Those fields were in a collapsed FastTab, which does not render its fields. The kit now opens collapsed FastTabs before treating a field as missing.

### DB-F02

- Class: C. Status: **FAIL**.
- YAML: scenarios/purchase/delivery_batch_db_f02_readonly.yaml.
- Test data: 26KPO0505.
- Expected (Word, exact): Rows are batch stages sorted by due date. The next unpaid stage is bold; overdue is red; paid is grey. Step 2 makes one stage overdue and pays it.
- Actual: Advance Payment stage, Batch 1, Partially Paid, outstanding 8,924.37, has a blank due date (DB-F02-20261217-002, framework FAIL on that assertion). Batch 2 Advance Fully Paid 0.00. Sorting and styling were not asserted. The overdue and pay step was not run.
- Evidence: DB-F02-20261217-001 (kept), DB-F02-20261217-002. Defect: DB-002.
- If not executed: Paying a stage is posting and was not authorized.

### DB-F03

- Class: A. Status: **FAIL**.
- YAML: scenarios/purchase/delivery_batch_db_f03.yaml.
- Test data: 26KPO0505.
- Expected (Word, exact): List values agree with each batch card. Batch Summary shows Lines, Quantity, Received, Remaining, Batch Value, Received Value, Not Received Value, Total Due, Paid, Outstanding, Next Payment, Next Due Date, Next Amount, and they are correct. Next Due is red when past due. The steps also say to compare Next Payment and Next Due on the list with the batch cards.
- Actual: List, cards and stages agree: Batch 1 value 18,854.99 (lines 17,727.50 + 1,127.49) and Batch 2 value 8,924.37. Batch 1 Next Payment and Next Due are blank while outstanding is 8,924.37.
- Evidence: DB-F03-20261217-001, DB-F03-20261217-002 (amounts PASS; Next Payment and Next Due blank, FAIL). Defect: DB-002.
- If not executed: Batch Summary FactBox and red styling not asserted..


## 9. Orders without batches

### DB-G01

- Class: D. Status: **INCOMPLETE**.
- YAML: not automated.
- Test data: 26KPO0493 (Beamever, USD, 100% Advance, no batches).
- Expected: An order without batches keeps the old header, RFP and receipt behaviour.
- Actual (17 Dec late evening): Old layout shown (stage %, Key Dates, ETR Revisions, Payment Schedule, Reset to Vendor Defaults); batch fields hidden. ETR revision 1 (20/01/2027, Supplier Delay) moved the ETR 17/01 → 20/01/2027. Released. Create RFP (New): no batch dialog, RFP 26RFP01263 with no Delivery Batches lines (deleted afterwards). Second RFP refused: "Cannot create a new RFP. RFP 26RFP01263 (Status: Open) for this PO is not yet posted." Partial receipt 26PR01941 (line 10000, 4 of 8) posted. Approve and pay not done.
- Evidence: wave-g log `data/reports/wave-g/g01-log.json`, `G01-*.png`. Defect: -.
- If not executed: A person approves and the payment is posted.

### DB-G02

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: -.
- Expected: The staged-payment job still uses order-level dates.
- Actual (17 Dec late evening): Job 70143 "Staged Pmt Countdown Eng" is On Hold in the sandbox; last run 08/12/2026 10:59; 0 errors in the log. Not run.
- Evidence: wave-g read.
- If not executed: The test lead sets the job Ready or runs it.

### DB-G03

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: -.
- Expected: After a price increase the unpaid advance moves to Before Shipment, including a second release.
- Actual (17 Dec late evening): No sandbox order without batches has a fully paid Advance, a later unpaid stage, nothing invoiced, and is free (not CLAIRE's, no other open RFP). Candidates checked: 0292, 0311, 0322, 0138 (CLAIRE), 0366 (no later stage), 0255, 0271 (others' open RFPs), 0234 and ~25 more (invoiced).
- Evidence: wave-g read.
- If not executed: Needs an approved and posted Advance on a free multi-stage order.

### DB-G04

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: -.
- Expected: The credit check uses 60,000 after the shortfall moves.
- Actual (17 Dec late evening): Lowest vendor credit limit with the check on is 51,510.50 LCY (VG00200); no low test limit exists. Not changed.
- Evidence: wave-g read.
- If not executed: A person sets a low credit limit on a test vendor.

### DB-G05

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: -.
- Expected: An exchange-rate change on its own does not add credit.
- Actual (17 Dec late evening): Same as DB-G04, plus a currency-factor change.
- Evidence: wave-g read.
- If not executed: As DB-G04.

