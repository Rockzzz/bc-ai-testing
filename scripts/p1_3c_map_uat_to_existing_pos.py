"""Map Delivery Batch UAT scenarios to existing sandbox POs (read-only planning)."""

from __future__ import annotations

import json
from pathlib import Path

DISCOVERY = Path("data/reports/p1.3c-existing-po-discovery.json")
CATALOG = Path("data/reports/p1.3b-delivery-batch-scenario-catalog.json")


def load_pos() -> list[dict]:
    data = json.loads(DISCOVERY.read_text(encoding="utf-8"))
    return data.get("purchase_orders") or []


def score_po(po: dict) -> tuple:
    ls = po.get("line_summary") or {}
    return (
        -int(ls.get("item_like_count") or 0),
        -float(ls.get("total_qty") or 0),
        po.get("number") or "",
    )


def pick(pos: list[dict], *, min_items: int = 1, status: set[str] | None = None) -> list[dict]:
    status = status or {"Open", "Draft", "Released"}
    out = []
    for po in pos:
        ls = po.get("line_summary") or {}
        if po.get("status") not in status:
            continue
        if int(ls.get("item_like_count") or 0) < min_items:
            continue
        if not po.get("vendorNumber"):
            continue
        out.append(po)
    return sorted(out, key=score_po)


def summarize(po: dict) -> dict:
    ls = po.get("line_summary") or {}
    items = [
        {
            "sequence": ln.get("sequence"),
            "item": ln.get("lineObjectNumber"),
            "description": (ln.get("description") or "")[:60],
            "qty": ln.get("quantity"),
            "received": ln.get("receivedQuantity"),
        }
        for ln in po.get("lines") or []
        if ln.get("lineType") == "Item"
    ]
    return {
        "number": po.get("number"),
        "id": po.get("id"),
        "status": po.get("status"),
        "vendorNumber": po.get("vendorNumber"),
        "vendorName": po.get("vendorName"),
        "item_lines": int(ls.get("item_like_count") or 0),
        "total_qty": ls.get("total_qty"),
        "total_received": ls.get("total_received"),
        "amountInclTax": po.get("totalAmountIncludingTax"),
        "items": items[:8],
    }


def main() -> None:
    pos = load_pos()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    scenarios = catalog.get("scenarios") or []

    multi = pick(pos, min_items=3, status={"Open"})
    dual = pick(pos, min_items=2, status={"Open"})
    single = pick(pos, min_items=1, status={"Open"})
    drafts_multi = pick(pos, min_items=3, status={"Draft"})
    open_with_recv = [
        p
        for p in single
        if float((p.get("line_summary") or {}).get("total_received") or 0) > 0
    ]
    released = [p for p in pos if p.get("status") == "Released"]

    # Primary working set for UI-first scenarios
    primary = multi[0] if multi else (dual[0] if dual else (single[0] if single else None))
    secondary = multi[1] if len(multi) > 1 else (dual[1] if len(dual) > 1 else None)
    header_only = next(
        (
            p
            for p in pos
            if p.get("status") in {"Open", "Draft"}
            and int((p.get("line_summary") or {}).get("line_count") or 0) == 0
            and p.get("vendorNumber")
        ),
        None,
    )

    # Mapping rules by section — adapted to EXISTING data (no create master/PO)
    # Delivery Batch field values cannot be confirmed via API (no published entity).
    mapping = []
    for sc in scenarios:
        sid = sc["id"]
        letter = sc.get("section_code") or sid.split("-")[1][0]
        entry = {
            "uat_id": sid,
            "title": sc.get("title"),
            "section": sc.get("section"),
            "original_assumes": "Dedicated V-DB-TEST / ITEM-A/B/C / new PO chain",
            "adapted_approach": None,
            "candidate_po": None,
            "testable_now": False,
            "blockers": [],
            "notes": [],
        }

        if letter == "A":
            if sid == "DB-A01":
                entry["adapted_approach"] = (
                    "REFRAME: Do not create a new PO. Open an existing Open/Draft PO and "
                    "inspect whether Batch 1 already exists (Enable Delivery Batches / list). "
                    "If feature auto-creates Batch 1 only on new POs, this scenario is "
                    "NOT executable without creating a PO — mark limited."
                )
                entry["candidate_po"] = summarize(header_only) if header_only else (
                    summarize(primary) if primary else None
                )
                entry["testable_now"] = False
                entry["blockers"] = [
                    "DB-A01 as written requires CREATE PO — user forbids new POs",
                    "Delivery Batch state not visible via standard API (UI inspect required)",
                ]
                entry["notes"] = [
                    "Closest read-only substitute: UI inspect existing PO for Batch 1 presence",
                    f"Header-only existing PO: {(header_only or {}).get('number')}",
                ]
            elif sid in {"DB-A02", "DB-A03", "DB-A04", "DB-A05", "DB-A06", "DB-A07", "DB-A08"}:
                entry["adapted_approach"] = (
                    "Use multi-item Open PO; perform batch UI actions on existing lines "
                    "(New Batch / Move / Allocation) after approval — quantities from real lines, "
                    "not ITEM-A/B/C script."
                )
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False  # mutating UI actions — data-ready only
                entry["data_ready"] = primary is not None
                if not primary:
                    entry["blockers"].append("No multi-item Open PO found")
                entry["blockers"].append(
                    "Batch current state unknown until Playwright/UI read-only inspect"
                )
                entry["blockers"].append(
                    "New Batch / Move / Allocation are mutating — need write authorization"
                )
                entry["notes"].append("Preserve expected rules; replace absolute amounts with observed line qty×cost")
            elif sid in {"DB-A09", "DB-A10"}:
                entry["adapted_approach"] = (
                    "Quantity increase/decrease on an existing Open PO item line "
                    "(mutating line qty) — requires write approval; use real item numbers."
                )
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["blockers"] = ["Mutating line quantity — needs write authorization"]
            elif sid == "DB-A11":
                entry["adapted_approach"] = (
                    "Find existing PO with Item + non-Item (Charge/GL/Resource) lines; "
                    "verify non-item lines excluded from batches."
                )
                mixed = next(
                    (
                        p
                        for p in single
                        if int((p.get("line_summary") or {}).get("item_like_count") or 0) >= 1
                        and int((p.get("line_summary") or {}).get("line_count") or 0)
                        > int((p.get("line_summary") or {}).get("item_like_count") or 0)
                    ),
                    None,
                )
                entry["candidate_po"] = summarize(mixed) if mixed else summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["data_ready"] = mixed is not None
                entry["blockers"].append("UI inspect + possibly Enable Batches — confirm non-item exclusion")
                if not mixed:
                    entry["blockers"].append("No Open PO with mixed Item + non-Item lines in sample")
            elif sid == "DB-A12":
                entry["adapted_approach"] = "Close an existing Active batch on a multi-batch PO (write)."
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["blockers"] = ["Requires existing multi-batch state + write approval"]
            elif sid == "DB-A13":
                entry["adapted_approach"] = (
                    "Enable Delivery Batches on an older existing order that has no batches yet."
                )
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["blockers"] = [
                    "Need UI confirmation which existing POs lack batches",
                    "Mutating enable action — needs write authorization",
                ]
            elif sid == "DB-A14":
                entry["adapted_approach"] = "Recalculate Allocation on existing batched PO (write)."
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["blockers"] = ["Needs batched PO + write authorization"]
            else:
                entry["adapted_approach"] = "Map to multi-item Open PO; UI actions after approval."
                entry["candidate_po"] = summarize(primary) if primary else None
                entry["testable_now"] = False
                entry["blockers"] = ["Needs UI batch-state inspect + write auth for actions"]

        elif letter == "B":
            entry["adapted_approach"] = (
                "ETR/lock scenarios need Open then Released lifecycle. Sample has "
                f"{len(released)} Released POs in top-40. Prefer Open multi-item PO for "
                "pre-release ETR (B01–B03); post-release scenarios need a Released PO or "
                "authorized release of an existing Open PO."
            )
            entry["candidate_po"] = summarize(primary) if primary else None
            entry["testable_now"] = False
            entry["blockers"] = [
                "No Released POs in discovered top-40 sample" if not released else None,
                "ETR fields not on standard purchaseOrders API — UI inspect required",
                "Release / Change ETR are mutating — need write authorization",
            ]
            entry["blockers"] = [b for b in entry["blockers"] if b]

        elif letter == "C":
            entry["adapted_approach"] = (
                "Stage % scenarios need vendor staged payment terms on the existing PO. "
                "Use Open multi-item PO; verify terms on PO/batch UI before changing %."
            )
            entry["candidate_po"] = summarize(primary) if primary else None
            entry["testable_now"] = False
            entry["blockers"] = [
                "Staged payment terms not confirmed via standard vendor API",
                "Mutating stage % — needs write authorization",
            ]

        elif letter == "D":
            entry["adapted_approach"] = (
                "Receiving scenarios use existing Open/Released PO with unreceived qty. "
                "USER SAFETY: do not post receipts in discovery; mark as post-approval only. "
                "Prefer PO with multiple item lines for split-batch receive tests."
            )
            entry["candidate_po"] = summarize(primary) if primary else None
            entry["testable_now"] = False
            entry["blockers"] = [
                "Receipt posting explicitly forbidden until separate authorization",
                "Prepare Receipt / receive are mutating",
                "TEST_ALLOW_POSTING must stay false",
            ]
            if open_with_recv:
                entry["notes"].append(
                    f"POs with partial receive in sample: "
                    f"{', '.join(p.get('number') for p in open_with_recv[:5])}"
                )

        elif letter == "E":
            entry["adapted_approach"] = (
                "RFP/payment scenarios need batched PO + finance permissions. "
                "Map to same primary PO after A/B/C setup on that document; "
                "no new vendor. Payment posting forbidden until authorized."
            )
            entry["candidate_po"] = summarize(primary) if primary else None
            entry["testable_now"] = False
            entry["blockers"] = [
                "Depends on prior batch setup on the chosen existing PO",
                "RFP create/post and journal post are mutating / posting",
            ]

        elif letter == "F":
            entry["adapted_approach"] = (
                "Read-only UI inspect on existing PO: header FactBoxes, Upcoming Payments, "
                "Delivery Batches list — first safe Playwright suite."
            )
            entry["candidate_po"] = summarize(primary) if primary else None
            entry["testable_now"] = primary is not None
            entry["notes"].append("Best first execution class after UI inspect approval (still may need BC login)")
            if not primary:
                entry["blockers"].append("No candidate PO")

        elif letter == "G":
            entry["adapted_approach"] = (
                "Regression without batches: find existing PO where Delivery Batches is "
                "not enabled / unused; verify classic receive/RFP paths. May require UI "
                "to confirm 'without batches'."
            )
            entry["candidate_po"] = summarize(secondary or primary) if (secondary or primary) else None
            entry["testable_now"] = False
            entry["blockers"] = [
                "Need UI confirmation of batch-disabled PO",
                "G02 may involve posting/reminders — high impact",
            ]

        mapping.append(entry)

    candidates = {
        "primary_multi_item_open": summarize(primary) if primary else None,
        "secondary_multi_item_open": summarize(secondary) if secondary else None,
        "header_only_existing": summarize(header_only) if header_only else None,
        "draft_multi_item": summarize(drafts_multi[0]) if drafts_multi else None,
        "open_with_partial_receive": [summarize(p) for p in open_with_recv[:5]],
        "released_in_sample": [summarize(p) for p in released],
        "top_multi_item_open": [summarize(p) for p in multi[:8]],
    }

    testable = [m for m in mapping if m["testable_now"]]
    blocked = [m for m in mapping if not m["testable_now"]]

    proposed_first = {
        "id": "DB-F01 / DB-F03 (read-only UI inspect)",
        "why": (
            "Acts like a procurement user opening an existing PO and inspecting "
            "Delivery Batch UI without creating master data or posting. "
            "Establishes actual batch state needed to unlock A/B mapping."
        ),
        "candidate_po": candidates["primary_multi_item_open"],
        "follow_up_after_inspect": (
            "If Batch 1 missing → candidate for DB-A13 Enable on that PO (write). "
            "If Batch 1 present with all qty assigned → candidate for DB-A03 New Batch (write). "
            "DB-A01 CREATE-PO path remains out of scope under no-new-PO rule."
        ),
        "not_proposed": "DB-A01 (requires creating a PO — forbidden by current approach)",
    }

    report = {
        "read_only": True,
        "writes_executed": False,
        "test_allow_posting": False,
        "approach": "existing_business_data_only",
        "limitations": [
            "No Delivery Batch OData/API entity published under standard company API — batch fields require UI inspect",
            "Top-40 PO sample: Open=34, Draft=6, Released=0 — post-release UAT (B04+) needs broader search or authorized release",
            "DeliveryBatch AL folder present but no .al files in this MASQ-Team checkout — feature deploy status in FQ_08122026 unverified via code",
            "Staged payment terms (20/30/40/10) not confirmed on existing vendors via API",
            "Absolute UAT amounts (100,000 / ITEM-A 100@500) will not match; preserve rules, adapt expected quantities to real lines",
            "DB-A01 as written cannot run without creating a PO",
        ],
        "candidates": candidates,
        "summary": {
            "uat_total": len(mapping),
            "marked_testable_now_without_write": len(testable),
            "require_write_or_more_data": len(blocked),
            "testable_ids": [m["uat_id"] for m in testable],
        },
        "proposed_first_test": proposed_first,
        "scenario_mapping": mapping,
    }

    out_json = Path("data/reports/p1.3c-delivery-batch-existing-po-mapping.json")
    out_json.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")

    # Human-readable markdown
    lines = [
        "# P1.3c — Delivery Batch UAT on existing sandbox POs",
        "",
        "**Approach:** real procurement-user testing on existing data. "
        "**No** new vendors/items/POs. **No** posts. Discovery read-only.",
        "",
        "## Environment",
        "",
        "- Tenant / Env / Company: configured `FQ_08122026` / NEW MASQ-KSA",
        "- `TEST_ALLOW_POSTING=false`",
        "- Sample: 40 most recent purchase orders via GET `purchaseOrders`",
        "",
        "## Existing PO candidates (API)",
        "",
    ]
    if primary:
        p = candidates["primary_multi_item_open"]
        lines += [
            "### Primary (multi-item Open)",
            "",
            f"- **PO** `{p['number']}` — {p['status']}",
            f"- **Vendor** `{p['vendorNumber']}` — {p['vendorName']}",
            f"- **Item lines** {p['item_lines']}, qty {p['total_qty']}, received {p['total_received']}",
            f"- **Amount incl. tax** {p['amountInclTax']}",
            "",
            "Items (sample):",
            "",
        ]
        for it in p.get("items") or []:
            lines.append(
                f"- seq {it['sequence']}: `{it['item']}` qty={it['qty']} recv={it['received']} — {it['description']}"
            )
        lines.append("")
    if candidates.get("top_multi_item_open"):
        lines += ["### Other multi-item Open POs", ""]
        for p in candidates["top_multi_item_open"]:
            lines.append(
                f"- `{p['number']}` vendor `{p['vendorNumber']}` "
                f"items={p['item_lines']} qty={p['total_qty']} recv={p['total_received']}"
            )
        lines.append("")
    if header_only:
        h = candidates["header_only_existing"]
        lines += [
            "### Header-only existing PO (no lines)",
            "",
            f"- `{h['number']}` vendor `{h['vendorNumber']}` — useful for Enable/inspect, not for line allocation",
            "",
        ]

    lines += [
        "## Delivery Batch field inspection",
        "",
        "Standard BC API has **no** `deliveryBatches` entity (all probes HTTP 404). "
        "Current batch count/status/ETR/allocation **cannot** be confirmed without a "
        "Playwright/UI read-only open of the PO. That UI inspect is the proposed first step.",
        "",
        "## Scenario mapping summary",
        "",
        f"- UAT scenarios: **{len(mapping)}**",
        f"- Potentially testable without write (UI inspect class, mainly F*): **{len(testable)}** → "
        + ", ".join(m["uat_id"] for m in testable),
        f"- Need write auth and/or batch-state UI inspect first: **{len(blocked)}**",
        "",
        "| UAT | Testable now? | Candidate PO | Main blocker |",
        "|-----|---------------|--------------|--------------|",
    ]
    for m in mapping:
        po = (m.get("candidate_po") or {}).get("number") or "—"
        blockers = "; ".join(m.get("blockers") or []) or "—"
        lines.append(
            f"| {m['uat_id']} | {'Yes' if m['testable_now'] else 'No'} | `{po}` | {blockers[:80]} |"
        )

    lines += [
        "",
        "## Proposed first test (for your approval — still no write)",
        "",
        "1. **DB-F01 / DB-F03 read-only UI inspect** on primary PO "
        f"`{(candidates['primary_multi_item_open'] or {}).get('number')}`:",
        "   - Open existing Purchase Order as a procurement user",
        "   - Inspect Delivery Batches list / Batch Summary / header No. of Batches",
        "   - Screenshot evidence; record actual vs expected UI presence",
        "2. From that evidence, choose the first **write** scenario:",
        "   - No batches → **DB-A13** Enable Delivery Batches (not DB-A01)",
        "   - Batch 1 only, lines assigned → **DB-A03** New Batch",
        "   - Unassigned qty → **DB-A08** Assign",
        "3. **DB-A01 remains out of scope** under no-new-PO rule",
        "",
        "## Draft execution plan status",
        "",
        "- Plan type: review-only draft",
        "- Submit/approve/run: **not** started",
        "- Waiting for separate authorization before any UI mutating action or posting",
        "",
        "## Artifacts",
        "",
        "- `data/reports/p1.3c-existing-po-discovery.json`",
        "- `data/reports/p1.3c-delivery-batch-existing-po-mapping.json`",
        "- this file",
        "",
    ]

    md = Path("data/reports/p1.3c-delivery-batch-existing-po-mapping.md")
    md.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {out_json}")
    print(f"wrote {md}")
    print("primary", (candidates["primary_multi_item_open"] or {}).get("number"))
    print("testable", [m["uat_id"] for m in testable])


if __name__ == "__main__":
    main()
