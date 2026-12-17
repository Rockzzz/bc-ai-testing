# Delivery Batch UAT coverage

Source: Delivery-Batch-UAT-Test-Scenarios.docx, version 1.1 (draft for testing), 9 December 2026.
The document has 64 scenarios, DB-A01 through DB-G05. The Word file was not changed.
Environment FQ_08122026, company NEW MASQ-KSA. No production system was used.

This session did not create a purchase order, did not post, and did not bypass SafetyGate or PolicyEngine.
Data-changing and posting scenarios were not executed. A chat approval is not a write permit.

Class A can be read now. Class B changes data and waits for a write permit.
Class C posts or moves money and needs a separate posting authorization.
Class D has no suitable records. Class E needs a person (approval or the job queue).

Counts by status: BLOCKED 13, FAIL 4, INCOMPLETE 3, NOT RUN 27, PASS 17.
Counts by class: A 2, B 36, C 14, D 6, E 6.

Runs this session:

| Run ID | What it covers | Framework result | UAT reading |
|---|---|---|---|
| DB-025-DB-029-20261217-001 | Current state of the two defect orders, API and UI | PASS | DB-025 is not on the order now. DB-029 cost is blank |
| DB-F01-20261217-001 | DB-F01 header | PASS on No. and Status | UAT checklist FAIL, DB-001 |
| DB-F02-20261217-001 | DB-F02 read of upcoming payments | PASS | INCOMPLETE. Due Date blank, DB-002. Pay step not run |
| DB-F03-20261217-001 | DB-F03 list, cards and stages | PASS on the amounts | UAT checklist FAIL on blank Next Due, DB-002 |

Existing YAML that was reused, not duplicated: `delivery_batch_b06_d08_refusals.yaml`, `delivery_batch_db025_db029_readonly.yaml`, `delivery_batch_db_a01.yaml` (draft, not bc_*), `delivery_batch_db_f_inspect.yaml` (older draft, not the run used here).
`bc-browser` is configured in `.cursor/mcp.json` (Edge, the saved profile, `__bc` injected). This session's runs used `bc-ai-testing ui run` with that same signed-in profile.

Prior evidence is `data/reports/uat-delivery-batch-2026-12-16.md` and `data/reports/uat-delivery-batch-2026-12-17.md`.


## 3. Batches and lines

### DB-A01

- Class: D. Status: **NOT RUN**.
- YAML: scenarios/purchase/delivery_batch_db_a01.yaml.
- Test data: New PO for V-DB-TEST.
- Expected: Batch 1 is created on a new order.
- Actual: No new PO was created.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Needs a new purchase order. The existing YAML is an out-of-scope draft and is not a bc_* scenario..

### DB-A02

- Class: B. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0492 line 80000.
- Expected: A new line on the only batch gets a batch amount of qty x cost.
- Actual: Line is in Batch 1. Cost is now blank and Batch Amount is 0.00. On 16 Dec the cost was 99.36 and the amount stayed 0.00.
- Evidence: 16 Dec report; DB-025-DB-029-20261217-001. Defect: DB-029.
- If not executed: Not re-run. Restoring the cost needs a write permit. Recovery is in the 17 Dec report..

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

- Class: B. Status: **INCOMPLETE**.
- YAML: not automated.
- Test data: 26KPO0492 line 100000.
- Expected: A new line with several batches stays Not assigned, and Release is refused for that reason.
- Actual: Line 100000 is still Not assigned. Release stopped on the blank location of line 80000, so the batch message was not reached.
- Evidence: 16 Dec report; DB-025-DB-029-20261217-001. Defect: -.
- If not executed: Not re-run. Location and cost on 80000 are still blank..

### DB-A08

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492 line 100000.
- Expected: Move the unassigned line to Batch 1 and increase the batch value by qty x cost.
- Actual: Line 100000 qty 2, cost blank, Not assigned. A value increase would be 0.00 at the current cost.
- Evidence: 17 Dec report, reproduction section. Defect: -.
- If not executed: Write permit required. Recovery: move the quantity back out..

### DB-A09

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492 lines 80000 and 10000.
- Expected: Extra quantity on a single-batch line joins that batch. Extra quantity on a split line stays unassigned.
- Actual: Line 80000 qty 10 is only in Batch 1. Line 10000 qty 4 is split 2/2. The document's 10 and 100 quantities are not this order.
- Evidence: 17 Dec report. Defect: -.
- If not executed: Depends on A08. Write permit required..

### DB-A10

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492 line 10000.
- Expected: A decrease consumes unassigned quantity first, then the highest batch.
- Actual: There is no unassigned remainder on line 10000 today.
- Evidence: 17 Dec report. Defect: -.
- If not executed: Depends on A09. Write permit required..

### DB-A11

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492.
- Expected: A G/L, service or charge line is not in a batch and does not block release.
- Actual: No such line was added.
- Evidence: 17 Dec report. Defect: -.
- If not executed: Needs an existing G/L account. Write permit required. Recovery: delete the line..

### DB-A12

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492 Batch 3.
- Expected: Close is refused while quantity remains, then accepted after the move, and a move back in is refused.
- Actual: Batch 3 holds line 30000, qty 4, value 95.76, received 0.
- Evidence: 17 Dec report. Defect: -.
- If not executed: Write permit required. Recovery: set Batch 3 Active and move the quantity back..

### DB-A13

- Class: B. Status: **PASS**.
- YAML: not automated.
- Test data: Older open PO, prior run.
- Expected: Enable creates Batch 1 for every item quantity and a second run is refused.
- Actual: Enable replaced the header Key Dates block and was greyed out afterwards.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated on another PO..

### DB-A14

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0492.
- Expected: Recalculate Allocation changes nothing when batches already match, and received quantities never move.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Recalculate is a write. Permit required..


## 4. ETR and the lock

### DB-B01

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Open batch order.
- Expected: Set three batch ETRs and the date chain follows ETR + 2 / +3 / +3 / +2.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Sets dates. Write permit required. The document chain starts from a new standard order..

### DB-B02

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Batch order.
- Expected: Changing the header ETR is refused, and the order-level date chain is hidden.
- Actual: On 26KPO0505 the words Key Dates are still in the page text. Earliest ETR is not.
- Evidence: DB-F01-20261217-001 and the page-text read. Defect: DB-001.
- If not executed: The change attempt needs a write permit. The hidden-field check is the F01 result..

### DB-B03

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Order pending approval.
- Expected: ETR can still change while Pending Approval.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs Send for Approval and a person to hold the order in Pending Approval..

### DB-B04

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: Release copies Current ETR to Original ETR and typing the ETR is refused.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Release is a write. Permit required..

### DB-B05

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released batch.
- Expected: Change ETR after release requires a reason and writes history.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Write permit required..

### DB-B06

- Class: B. Status: **PASS**.
- YAML: scenarios/purchase/delivery_batch_b06_d08_refusals.yaml.
- Test data: 26KPO0505 Batch 1.
- Expected: Clearing the ETR after release is refused.
- Actual: Refused with Enter the new ETR. ETR stayed 10/01/2027.
- Evidence: 16 Dec report, Run 12. Defect: -.
- If not executed: Prior run. Not repeated. ui run would skip the dialog step until a write permit exists..

### DB-B07

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: A new batch after release needs an ETR and a reason.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Creates a batch. Write permit required..

### DB-B08

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: Moving quantity after release needs a reason.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Write permit required..

### DB-B09

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: After Reopen, typing the ETR is still refused and Change ETR with a reason works.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Reopen and Change ETR need a write permit..


## 5. Stage percentages

### DB-C01

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Standard order at 20/30/40/10.
- Expected: Every batch shows 20/30/40/10 and the sample amounts.
- Actual: 26KPO0505 is 100% Advance. That order is not the standard 100,000 order.
- Evidence: DB-F02-20261217-001. Defect: -.
- If not executed: The required payment terms are not on an order we may use..

### DB-C02

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Open order, one batch.
- Expected: One batch can take its own percentages while Open.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Write permit required..

### DB-C03

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Open batch.
- Expected: Percentages above 100% are refused.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Write permit required..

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

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: A new batch after release only uses stages the order already has.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Creates a batch. Write permit required..

### DB-C08

- Class: D. Status: **FAIL**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: Before Shipment and On Arrival follow the batch ETR. Balance is document date plus balance days.
- Actual: Balance on 26KPO0507 was 15/01/2027 on all batches, not document date plus days. Advance due dates were blank.
- Evidence: 16 Dec report. Defect: DB-002, DB-003.
- If not executed: Not re-run on 26KPO0507. 26KPO0505 advance Due Date is still blank (DB-F02-20261217-001)..

### DB-C09

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: 26KPO0505 line 100000.
- Expected: A price increase after a paid advance updates the batch schedule from the new value.
- Actual: Cost is 19.11, matching paid invoice 26KPPI01847. The 16 Dec change to 25.00 is not on the line.
- Evidence: DB-025-DB-029-20261217-001. Defect: DB-025.
- If not executed: Do not repeat the price change without the recovery plan in the 17 Dec report. Write permit required..

### DB-C10

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: Header stage percentages can be typed and are not overwritten by the batches.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Reopen and edit. Write permit required..


## 6. Receipts

### DB-D01

- Class: C. Status: **INCOMPLETE**.
- YAML: not automated.
- Test data: 26KPO0507 Batch 3.
- Expected: Prepare Receipt sets quantity for that batch only, then the receipt posts.
- Actual: Prepare Receipt passed. Posting stopped: Inventory Account missing for location 26PRK00072.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Posting is not authorized. The inventory posting setup is still a sandbox block..

### DB-D02

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Order with a quantity that matches one batch.
- Expected: Posting a matching quantity attributes the receipt to that batch.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Posts a receipt. Separate posting authorization required..

### DB-D03

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26KPO0507.
- Expected: A quantity that is not a whole batch is refused and nothing is posted.
- Actual: Posting was refused. Received stayed 0.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior run. Not repeated..

### DB-D04

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order, two batches.
- Expected: Split a partly ready batch, then receive the ready batch.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Moves quantity and posts. Permit and posting authorization required..

### DB-D05

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: Ambiguous quantities need Prepare Receipt.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Posts. Not authorized..

### DB-D06

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Released order.
- Expected: A prepared quantity changed by hand is handled on post, and Clear Receipt Selection clears it.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Posts. Not authorized..

### DB-D07

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Batch on hold.
- Expected: Prepare Receipt is refused for an On Hold batch.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Changes batch status. Write permit required. Posting is not part of the refusal itself, but the scenario sits in the receipt wave..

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

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Open RFP.
- Expected: Reduce the RFP amount before payment and the batch lines follow.
- Actual: Not executed. Send to journal was deliberately not done on 16 Dec.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Changes an RFP. Write permit required..

### DB-E05

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Approved RFP.
- Expected: An approved RFP must be reopened before a batch amount can change.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs a person to approve, then a reopen..

### DB-E06

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: 26RFP01256.
- Expected: The payment journal amount must equal the RFP amount.
- Actual: 7,000 against a 6,000 request was refused.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Prior preview. Not repeated. Posting stays off..

### DB-E07

- Class: C. Status: **PASS**.
- YAML: not automated.
- Test data: Payment journal UAT-FQ.
- Expected: Posting the payment updates the batch paid and outstanding amounts.
- Actual: A single-batch payment was posted in the 16 Dec runs.
- Evidence: 16 Dec report. Defect: -.
- If not executed: Not posted again..

### DB-E08

- Class: C. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Partly paid stage.
- Expected: A second RFP takes the remainder.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs the same order's remaining stage and an approval..

### DB-E09

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Two open RFPs.
- Expected: Two open RFPs on one stage reserve amounts.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs two open RFPs and a person for any approval..

### DB-E10

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: RFP above the calculated amount.
- Expected: A manual override above the calculated amount needs a reason and respects the limit.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs an approver and a limit setup..

### DB-E11

- Class: C. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Two batches, Before Shipment.
- Expected: One RFP can pay Before Shipment for two batches.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Posts a payment. Not authorized..

### DB-E12

- Class: B. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Paid advance, then a move.
- Expected: Paid advance follows quantity moved to a new batch.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Moves quantity on a paid batch and needs the payment history from the standard order..

### DB-E13

- Class: B. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Batch on hold.
- Expected: A batch on hold cannot be put on an RFP.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Changes batch status. Write permit required..

### DB-E14

- Class: C. Status: **NOT RUN**.
- YAML: not automated.
- Test data: Posted payment.
- Expected: Reversing a payment writes reversing rows and restores paid and outstanding.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Reverses a vendor ledger entry. Posting authorization required..


## 8. Screens

### DB-F01

- Class: A. Status: **FAIL**.
- YAML: scenarios/purchase/delivery_batch_db_f01.yaml.
- Test data: 26KPO0505, released, two batches.
- Expected: Header shows Earliest ETR, Latest ETR and No. of Batches, and hides the order-level date chain and stage percentages.
- Actual: No., Status Released. Those three captions are null and are not in the page text. Stage Percentages and Key Dates are still in the page text. The framework identity check passed; the UAT checklist did not.
- Evidence: DB-F01-20261217-001. Defect: DB-001.
- If not executed: The document asked for three batches. This order has two. Payment Overview is on the page, collapsed..

### DB-F02

- Class: C. Status: **INCOMPLETE**.
- YAML: scenarios/purchase/delivery_batch_db_f02_readonly.yaml.
- Test data: 26KPO0505.
- Expected: Upcoming payments are batch stages in due-date order, with overdue and paid styling.
- Actual: The order FactBox returned Batch 1 Partially Paid 8,924.37 and Batch 2 Fully Paid 0.00. Payment-stage Due Date is blank on both advance rows. The overdue and pay step was not run.
- Evidence: DB-F02-20261217-001. Defect: DB-002.
- If not executed: Paying a stage is posting and was not authorized..

### DB-F03

- Class: A. Status: **FAIL**.
- YAML: scenarios/purchase/delivery_batch_db_f03.yaml.
- Test data: 26KPO0505.
- Expected: List batch values agree with the batch cards and payment stages. Next Due is shown.
- Actual: List, cards and stages agree: Batch 1 value 18,854.99 (lines 17,727.50 + 1,127.49) and Batch 2 value 8,924.37. Batch 1 Next Payment and Next Due are blank while outstanding is 8,924.37.
- Evidence: DB-F03-20261217-001. Defect: DB-002.
- If not executed: Amount cross-check passed. The blank Next Due is the open defect..


## 9. Orders without batches

### DB-G01

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Older order without batches.
- Expected: An order without batches keeps the old header, RFP and receipt behaviour.
- Actual: No order without batches was selected for this.
- Evidence: -. Defect: -.
- If not executed: The steps also release, create an RFP, and post a receipt. No such order was approved..

### DB-G02

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: A batch order and a non-batch order with due stages.
- Expected: The staged-payment job still uses order-level dates.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: A person has to run the job queue..

### DB-G03

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Non-batch order, advance 20,000 paid.
- Expected: After a price increase the unpaid advance moves to Before Shipment, including a second release.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: That order and those paid amounts are not available. The change also needs a write permit..

### DB-G04

- Class: E. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Vendor credit limit set low, non-batch order.
- Expected: The credit check uses 60,000 after the shortfall moves.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs the credit-limit setup and, if workflow is on, a person for approval..

### DB-G05

- Class: D. Status: **BLOCKED**.
- YAML: not automated.
- Test data: Foreign-currency order, same as G04.
- Expected: An exchange-rate change on its own does not add credit.
- Actual: Not executed.
- Evidence: -. Defect: -.
- If not executed: Needs a foreign-currency order matching G04. Not selected..
