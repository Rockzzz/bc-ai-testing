"""Read-only discovery of existing purchase orders for Delivery Batch UAT remapping."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient


async def get_json(client, headers, url, params=None):
    response = await client.get(url, headers=headers, params=params or {})
    payload = {}
    if response.content:
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001
            payload = {"_raw": response.text[:500]}
    return response.status_code, payload


async def main() -> None:
    get_settings.cache_clear()
    s = get_settings()
    assert s.bc_environment_id == "FQ_08122026"
    assert s.bc_company_id == "9dc65ada-0f4a-ee11-be6d-6045bd14467b"
    assert s.test_allow_posting is False

    auth = EntraClientCredentialsAuth(s)
    token, _ = await auth.acquire_token()
    base = (
        f"{s.bc_base_url.rstrip('/')}/v2.0/{s.bc_tenant_id}/"
        f"{s.bc_environment_id}/api/{s.bc_api_version}/"
        f"companies({s.bc_company_id})"
    )
    client = ReadOnlyHttpClient(
        allowed_hosts=list(s.allowed_api_hosts),
        path_validator=lambda url: (
            None
            if url.startswith(base)
            else (_ for _ in ()).throw(PermissionError("outside company base"))
        ),
    )
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    out: dict = {
        "read_only": True,
        "writes_executed": False,
        "test_allow_posting": s.test_allow_posting,
        "environment_id": s.bc_environment_id,
        "company_id": s.bc_company_id,
        "company_name": s.bc_company_name,
        "purchase_orders": [],
        "custom_api_probes": [],
    }

    # Broader PO sample across statuses
    code, data = await get_json(
        client,
        headers,
        f"{base}/purchaseOrders",
        {
            "$top": 40,
            "$select": (
                "id,number,status,vendorNumber,vendorName,orderDate,"
                "fullyReceived,totalAmountIncludingTax,currencyCode"
            ),
            "$orderby": "number desc",
        },
    )
    headers_list = data.get("value") if isinstance(data, dict) else []
    if code >= 400:
        out["purchase_orders_error"] = {"http": code, "body": data}
        Path("data/reports/p1.3c-existing-po-discovery.json").write_text(
            json.dumps(out, indent=2, default=str), encoding="utf-8"
        )
        print("PO list failed", code)
        return

    for po in headers_list or []:
        po_id = po.get("id")
        entry = {
            "id": po_id,
            "number": po.get("number"),
            "status": po.get("status"),
            "vendorNumber": po.get("vendorNumber"),
            "vendorName": po.get("vendorName"),
            "orderDate": po.get("orderDate"),
            "fullyReceived": po.get("fullyReceived"),
            "totalAmountIncludingTax": po.get("totalAmountIncludingTax"),
            "currencyCode": po.get("currencyCode"),
            "lines": [],
            "line_summary": {},
        }
        # Lines via nested navigation (preferred) then fallback filter
        lines_code, lines_data = await get_json(
            client,
            headers,
            f"{base}/purchaseOrders({po_id})/purchaseOrderLines",
            {
                "$top": 50,
                "$select": (
                    "id,sequence,lineType,lineObjectNumber,description,"
                    "quantity,receivedQuantity,invoicedQuantity,"
                    "directUnitCost,amountIncludingTax,expectedReceiptDate"
                ),
            },
        )
        if lines_code >= 400:
            lines_code, lines_data = await get_json(
                client,
                headers,
                f"{base}/purchaseOrderLines",
                {
                    "$top": 50,
                    "$filter": f"documentId eq {po_id}",
                    "$select": (
                        "id,documentId,sequence,lineType,lineObjectNumber,description,"
                        "quantity,receivedQuantity,invoicedQuantity,"
                        "directUnitCost,amountIncludingTax"
                    ),
                },
            )
        lines = lines_data.get("value") if isinstance(lines_data, dict) else []
        entry["lines_http"] = lines_code
        entry["lines"] = lines or []
        item_lines = [
            ln
            for ln in entry["lines"]
            if str(ln.get("lineType") or "").lower() in {"item", "inventory"}
            or (ln.get("lineObjectNumber") and str(ln.get("lineType", "")).lower() != "comment")
        ]
        # Classify line types loosely
        by_type: dict[str, int] = {}
        for ln in entry["lines"]:
            t = str(ln.get("lineType") or "unknown")
            by_type[t] = by_type.get(t, 0) + 1
        qty_remaining = []
        for ln in entry["lines"]:
            try:
                q = float(ln.get("quantity") or 0)
                r = float(ln.get("receivedQuantity") or 0)
                qty_remaining.append(q - r)
            except (TypeError, ValueError):
                pass
        entry["line_summary"] = {
            "line_count": len(entry["lines"]),
            "by_type": by_type,
            "item_like_count": len(
                [
                    ln
                    for ln in entry["lines"]
                    if str(ln.get("lineType") or "") == "Item"
                ]
            ),
            "total_qty": sum(float(ln.get("quantity") or 0) for ln in entry["lines"]),
            "total_received": sum(
                float(ln.get("receivedQuantity") or 0) for ln in entry["lines"]
            ),
            "has_unreceived_qty": any(x > 0 for x in qty_remaining),
        }
        # Suitability flags (standard API only — batch fields probed separately)
        entry["suitability"] = {
            "has_vendor": bool(po.get("vendorNumber")),
            "has_lines": entry["line_summary"]["line_count"] > 0,
            "has_item_lines": entry["line_summary"]["item_like_count"] > 0,
            "status": po.get("status"),
            "open_like": po.get("status") in {"Open", "Draft", "Released"},
            "not_fully_received": not bool(po.get("fullyReceived")),
            "multi_item_line": entry["line_summary"]["item_like_count"] >= 2,
            "candidate_for_batch_ui_inspect": (
                bool(po.get("vendorNumber"))
                and entry["line_summary"]["line_count"] > 0
                and po.get("status") in {"Open", "Released", "Draft", "Pending Approval"}
            ),
        }
        out["purchase_orders"].append(entry)
        print(
            f"PO {po.get('number')} status={po.get('status')} "
            f"lines={entry['line_summary']['line_count']} "
            f"items={entry['line_summary']['item_like_count']}"
        )

    # Probe possible custom API entity names for delivery batches
    custom_candidates = [
        "deliveryBatches",
        "purchaseDeliveryBatches",
        "msqDeliveryBatches",
        "masqDeliveryBatches",
        "deliveryBatchHeaders",
        "deliveryBatchLines",
        "pplDeliveryBatches",
    ]
    # Also try publisher paths commonly used in BC custom APIs
    for name in custom_candidates:
        code, data = await get_json(
            client, headers, f"{base}/{name}", {"$top": 1}
        )
        out["custom_api_probes"].append(
            {
                "path": name,
                "http": code,
                "available": code < 400,
                "error": None
                if code < 400
                else (data.get("error") if isinstance(data, dict) else str(data)[:200]),
            }
        )

    # API v2 publisher-style roots (best-effort)
    for pub_path in (
        "masq/procurement/v1.0/deliveryBatches",
        "masq/procurement/v2.0/deliveryBatches",
        "moonlight/procurement/v1.0/deliveryBatches",
    ):
        # These are NOT under companies() the same way — skip wrong shape; try company-relative
        code, data = await get_json(
            client, headers, f"{base}/{pub_path}", {"$top": 1}
        )
        out["custom_api_probes"].append(
            {
                "path": pub_path,
                "http": code,
                "available": code < 400,
            }
        )

    path = Path("data/reports/p1.3c-existing-po-discovery.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"wrote {path} pos={len(out['purchase_orders'])}")


if __name__ == "__main__":
    asyncio.run(main())
