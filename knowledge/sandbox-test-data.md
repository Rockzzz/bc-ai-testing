# Sandbox test data

The tenant GUID and URLs are in `.env` (BC_WEB_CLIENT_URL). They never go in tracked files.

| Item | Value | Note |
|---|---|---|
| Environment | FQ_08122026 (sandbox) | The only place UI tests may change data |
| Company | NEW MASQ-KSA | Shown as `(NEWMKS)` in page titles |
| Production | never | The BC MCP connector points at Production: read-only at most, never writes |
| Payment journal batch | PAYMENTS / **UAT-FQ** | Ours. GLENDA RFP and DEFAULT belong to colleagues |
| Bank account | BK12 (SAR) | Used for RFP payments in the UAT runs |
| Project dimension | PROJECT 26PRK00058 | Needed on documents for location 26PRK00058 |

## Choosing a PO to change

No new POs. Any existing PO may be changed, Released ones included (Reopen first). Real
vendor names are fine: the sandbox is a production copy. Pick in this order:

1. Our UAT POs below. Reopen them as needed.
2. A production-copy PO from the list (page 9307) with 3+ item lines and nothing received
   or invoiced. Released POs qualify: Reopen, then enable Delivery Batches (DB-A13). Record
   its starting state in the report.
3. Skip documents a colleague is working on: assigned to or created by someone else in the
   sandbox (26KPO0496, CLAIRE, empty) and journal batches with other people's lines.

When a PO is used up (fully received or invoiced), pick the next one the same way and
add it to the table below.

## Existing POs used by the Delivery Batch UAT

Reuse these. Do not create new POs in the shared sandbox.

| PO | State | Good for |
|---|---|---|
| 26KPO0505 | 17 Dec read-only (`DB-025-DB-029-20261217-001`). UI Released. Batch 1 value 18,854.99, advance partially paid (paid 9,930.62, outstanding 8,924.37). Batch 2 value 8,924.37, advance fully paid. Line 100000 IT005216 qty 467, cost 19.11, received and invoiced 467. Posted invoice 26KPPI01847, 2026-12-08, 8,924.37, Paid. The 16 Dec trial price of 25.00 is not on the line | DB-025 baseline. Do not change the invoiced price without the recovery plan in `data/reports/uat-delivery-batch-2026-12-17.md` |
| 26KPO0507 | 3-batch setup from sections 5–7 | Receipt / undo-receipt checks |
| 26KPO0491 | Inspected read-only | `delivery_batch_db_f_inspect.yaml` |
| 26KPO0496 | Open, empty, assigned to CLAIRE | **Do not use** (colleague's) |
| 26KPO0492 | 17 Dec evening, after DB-A08 to A12: Open, but **released once**, so the ETR is locked and every Move to Batch asks for a reason. Nothing received. Lines 10000–70000 are Project lines (Quantity read-only, owned by the planning line). Line 30000 moved to Batch 2. Line 45000 G/L 601810 qty 1, cost 10 (added for A11, Procurement Type Warehouse Stock). Line 80000 IT005662 qty 10, cost 99.36, location 03, Batch 1. Line 100000 IT005649 qty 22, cost 500, location 03, Batch 1 = 20, Batch 2 = 2. Batches: 1 Active 58 / 11,950.24; 2 Active 12 / 1,323.28; 3 **Closed**, empty | Wave A done. Warehouse Stock lines 80000 and 100000 can be edited; set Location before cost (a location change reprices) |
| 26KPO0473 | 17 Dec late evening (DB-B, D, C07, C09, E12): KINGKUS, USD, 10 Standard lines, advance fully paid (4,693.00), Released, ETR locked. Batches: 1 = 327 (ETR 10/01/2027); 2 = 25 of line 20000, received (26PR01938); 3 = line 30000 25, received (26PR01939); 4 = 10 of line 10000 (10/03/2027); 5 = 15 of line 20000, received (26PR01940); 6 = 10 of line 20000, open. Posting Date 17/12/2026. Invoice Discount Amount 247.00 (set back by hand after the C09 test). New batches need Advance Payment % = 100 | Wave B and D done. Batches 1, 4 and 6 still open for receipts |

Full results and defects: `data/reports/uat-delivery-batch-2026-12-16.md` (git-ignored, local).
| 26KPO0507 | 18 Dec: all three RFPs posted. 26RFP01254 Advance 15,000 (B1 10,000, B3 5,000), 26RFP01255 Advance 6,000 (B2), 26RFP01267 Before Shipment 24,000 (B1 15,000, B2 9,000), all through journal batch UAT-FQ, bank BK01. Payment of 26RFP01255 then reversed (vendor ledger entries 142021 / 142024): Batch 2 Advance still shows paid until Cleanup Reversed Payments is run (DB-031). Line 10000 cost 500 → 600 → 500. Released. Next stage to pay: On Arrival (and Batch 2 Advance again after the cleanup) | DB-E/C09 done |
| 26KPO0229 | 17 Dec late evening (agent): Open, never released, release needs approval (workflow MS-PDAW-WH-13). Header terms typed 20/30/40/10, 30 days; Delivery Batches enabled: B1 line 10000, B2 line 20000, B3 lines 30000–70000 with own % 50/0/30/20 | DB-030 reproduction |
| 26KPO0493 | 17 Dec late evening (agent): no batches. ETR revision 1 (20/01/2027) added, receipt 26PR01941 (line 10000, 4). Released | Regression (section 9) |
