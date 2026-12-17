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
| 26KPO0492 | 17 Dec read-only, still Open (API status Draft). Linea Light. Nothing received. Line 10000 qty 4 split 2/2 across batches 1 and 2; 20000 in batch 2; 30000 in batch 3; 40000–70000 in batch 1. Line 80000 IT005662 qty 10, cost blank, location blank, Batch 1, Batch Amount 0.00. Line 100000 IT005649 qty 2, cost blank, Not assigned. Batch values 956.64 + 227.52 + 95.76 = 1,279.92 | Wave 1 in progress (DB-A08 next). Do not use for a clean enable again |

Full results and defects: `data/reports/uat-delivery-batch-2026-12-16.md` (git-ignored, local).
