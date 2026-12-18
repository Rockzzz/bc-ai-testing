# Prompt: fix the Delivery Batch defects found in UAT (for a Claude session in MASQ-Team)

Open a Claude Code session in the MASQ-Team repo
(`C:\Users\Faisal Qureshi\OneDrive - Moonlight\Documents\AL development\MASQ-Team`) and paste
everything below the line.

---

You are fixing defects in the MASQ Team AL extension's Delivery Batch feature. UAT ran from 16 to
18 Dec 2026 in the BC sandbox. Of 64 scenarios, 48 PASS, 7 FAIL, 3 INCOMPLETE and 6 BLOCKED. The
defects below come from that run. The evidence is in the testing kit repo
`D:\AL development\bc-ai-testing`:

- `knowledge/delivery-batch-uat-coverage.md`: one section per scenario (expected, actual, evidence, defect).
- `data/reports/uat-delivery-batch-2026-12-16.md` and `data/reports/uat-delivery-batch-2026-12-17.md`: run logs and defect tables.
- The UAT document: `docs/Delivery-Batch-UAT-Test-Scenarios.docx` in this repo.
- Design: `docs/delivery-batch-design.md` and `docs/delivery-batch-financial-reconciliation-design.md`.

Read this repo's CLAUDE.md first and follow it. That covers object IDs, AL tests in VS Code Test
Explorer only, no AL Runner, and lint.

## Ground rules

- **Work on a new branch from `main`.** Use a git worktree, because the main checkout is on
  `feature/manual-ppl-sorting` with someone else's uncommitted changes. Don't touch, stash or
  commit those changes. Commit only when Faisal asks. Never push or publish without his go-ahead.
- **One defect per commit**, with an AL test in the matching `src/Procurement/DeliveryBatch/test/`
  codeunit that fails before the fix and passes after it.
- **Confirm before you change anything.** Reproduce each defect by reading the code path first,
  then state the root cause in one or two sentences.
- **Some items are design questions, not bugs.** For those, write the question for Faisal and
  don't change code.
- **Don't change the UAT document.** Where the code is right and the document is wrong, list the
  wording change for Faisal instead.
- **Don't weaken a check to make a test pass.**
- **Report when done.** Give a table of defect → root cause → fix → test → commit, plus the open
  questions, and what to retest in the sandbox (scenario IDs).

## Defects to fix, in this order

1. **DB-025 (Critical).** You can change the price of a fully received and invoiced line, then
   release the order. The batch engine then raises that batch's advance entitlement from the new
   price (26KPO0505 B2: 11,675 against 8,924.37 invoiced), leaving 2,750.63 outstanding that a new
   RFP could request.
   Fix it in one of two ways: block price changes on invoiced quantity, or base invoiced batches
   on the posted invoice amount.

2. **DB-031 (High, new 18 Dec, scenario DB-E14).** Reverse Transaction on an RFP payment's vendor
   ledger entry doesn't reach the batches. No "Payment Reversed" attribution row is created and
   the stage stays Fully Paid.
   - Cod70795 `SyncPayments` / `TargetAmount` only reverses when the Staged Payment Entry has
     `Posted = false`.
   - Only "Cleanup Reversed Payments" on page 70254 does that, and it is hidden unless User Setup
     has Staged Pmt. Sched. Dev Tools.
   - Expected: a reversal automatically gives the amount back to the batches, with "Payment
     Reversed" rows of the opposite sign. For example, have `TargetAmount` treat a reversed vendor
     ledger entry as 0, or subscribe to the reversal.
   - Sandbox case: 26KPO0507 Batch 2 Advance, ledger entries 142021 and 142024.

3. **DB-030 (High, new, scenarios DB-C01 and DB-C02).** Reproduced on 26KPO0229 (Open, never
   released, with a PO Payment Schedule of Balance 100% from before batches were enabled). Two
   problems:
   - (a) The batches take the old schedule's Agreed % (0/0/0/100) instead of the header Stage
     Percentages (20/30/40/10, 30 days).
   - (b) A batch with its own % (Batch 3: 50/0/30/20, Own Stage % = Yes) shows only "Balance 100%"
     in Staged Payment Terms. The missing stage rows are never created.

   Also, before a recalculation the stage amounts summed to the old schedule amount (14,777.20)
   instead of the batch values (14,984.40).

4. **DB-002 (High, scenarios DB-C08, DB-F02 and DB-F03).**
   - The Advance stage of every batch has a blank Due Date, even when the order has an "Advance
     payment / Vendor confirmation" date (26KPO0491: 10/12/2026).
   - Because of that, Next Payment, Next Due and Next Amount skip the Advance, or show "None"
     while an amount is still outstanding (26KPO0505 B1: 8,924.37 outstanding; DB-024).
   - Expected: Advance takes the order-level date, and an unpaid stage with no date is still the
     next payment.

5. **DB-010 (Medium).** When the Advance stage is fully reserved by open RFPs, Create RFP (New)
   still creates an empty Advance RFP (26RFP01256: no lines, 0 requested). It should refuse, or
   offer the next stage.
   Note: on 17 Dec the same situation gave a correct refusal ("no active delivery batch has an
   amount available…"). Check whether this is already fixed, and add a test either way.

6. **DB-001 (Medium, scenario DB-F01).** On a batch order the header still shows the "Stage
   Percentages (for Report Only)" group, and it is editable after release. The order-level date
   chain and the ETR revision part are hidden correctly.
   - **Check with Faisal first:** DB-C10 says the header % are the printed terms and can be typed
     freely.
   - So either hide the group on batch orders (UAT DB-F01), or keep it and change the UAT text.
   - Write the question. Don't pick an answer yourself.

7. **DB-008 (Low).** After Undo Receipt on the only receipt, the PO Custom Status stays "Partially
   Received" although every line has Quantity Received 0. This is probably MASQ custom-status
   logic outside the batch feature; find where Custom Status is set on receipt, and recalculate
   it on undo.

## Check whether these are still open (from 16 Dec; status unknown)

Read the code, and fix only what is still wrong:

- **DB-020:** "PO value < paid" blocks Release with the old message "New stage percentage is lower
  than already paid amount". The design expects Excess Advance instead.
- **DB-021:** an excess advance stays as a negative Outstanding with status Fully Paid. There is no
  Excess Advance, Refund Required or attribution row.
- **DB-022:** the same "PO value < paid" release is refused before any invoice but allowed after one.
- **DB-023:** the PO FactBox Payment Overview shows Remaining 0.00 while a batch has 8,924.37
  outstanding.
- **DB-026:** a 100% Advance increase after payment shows "Partially Paid"; design 7.5 says
  "Additional Advance Required".

## Questions to write up, not code

- **Q-032 (DB-E10):** the UAT expects an override above the calculated amount to be accepted with a
  reason and an override limit. Cod70797 `ValidateLineAmount` checks Available
  (`TestLineFitsAvailable`) before the reason and authority checks, so an override can never
  exceed Available. Which is intended?
- **Q-031:** changing one line's cost re-spreads the order's fixed Invoice Discount Amount, which
  changes the value of other batches, received ones included. Restoring the cost doesn't restore
  the discount (26KPO0473: 247.00 → 161.30). Is that acceptable on batch orders?
- **DB-004:** Change Stage % on Advance silently lowers Balance (10 → 5).
- **DB-011:** a Before Shipment RFP includes every batch by default.
- **DB-013:** the partial-payment warning compares with the order-level stage instead of the
  selected batches.
- **DB-018:** you can pay a later stage before the Advance.
- **DB-019:** New Batch takes its default % from the vendor terms instead of the order header.
- **DB-027:** re-attribution sticks after a decrease and restore.
- **DB-015:** "Approve (Testing)" on the RFP card (page 70251, marked TEMPORARY 2026-12-14) must be
  removed or permission-restricted before production. UAT used it on 18 Dec; keep it until
  Faisal says testing is over.

## Not defects

Don't spend time on these:

- **Withdrawn:** DB-003, DB-009 and DB-029. Balance Payment Days 0 means 30, so 16/12/2026 + 30 =
  15/01/2027 is correct.
- **Sandbox setup only:** DB-005, DB-012, DB-017 and DB-028, and the approval workflow
  MS-PDAW-WH-13 that blocks the release of 26KPO0229.
