"""Read-only capture of PO 26KPO0491 state in sandbox FQ_08122026."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.environment_type import AdminCenterEnvironmentTypeVerifier
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient

PO_NUMBER = "26KPO0491"


async def capture(label: str) -> dict:
    s = get_settings()
    if s.test_allow_posting:
        raise SystemExit("TEST_ALLOW_POSTING must be false")
    if s.bc_environment_id != "FQ_08122026":
        raise SystemExit(f"Wrong environment: {s.bc_environment_id}")
    if str(s.bc_company_id) != "9dc65ada-0f4a-ee11-be6d-6045bd14467b":
        raise SystemExit(f"Wrong company id: {s.bc_company_id}")
    if s.bc_company_name != "NEW MASQ-KSA":
        raise SystemExit(f"Wrong company name: {s.bc_company_name}")

    verifier = AdminCenterEnvironmentTypeVerifier(s)
    et = await verifier.verify(s.bc_environment_id)
    if et.type_name != "Sandbox" or et.environment_name != "FQ_08122026":
        raise SystemExit(f"Not Sandbox FQ_08122026: {et}")
    if et.aad_tenant_id != s.bc_tenant_id:
        raise SystemExit("Admin Center tenant mismatch")

    auth = EntraClientCredentialsAuth(s)
    token = await auth.get_token()
    client = ReadOnlyHttpClient(s, token=token)
    base = f"{s.bc_base_url}/v2.0/{s.bc_tenant_id}/{s.bc_environment_id}/api/v2.0"
    companies = await client.get(f"{base}/companies")
    match = [
        c
        for c in companies.get("value", [])
        if c.get("id") == str(s.bc_company_id) or c.get("name") == s.bc_company_name
    ]
    if not match:
        raise SystemExit("Pinned company not found in sandbox companies list")

    cid = s.bc_company_id
    po = await client.get(
        f"{base}/companies({cid})/purchaseOrders",
        params={
            "$filter": f"number eq '{PO_NUMBER}'",
            "$expand": "purchaseOrderLines",
        },
    )
    rows = po.get("value", [])
    if len(rows) != 1:
        raise SystemExit(f"Expected 1 PO, got {len(rows)}")
    header = rows[0]
    lines = header.get("purchaseOrderLines") or []
    item_lines = [
        l for l in lines if l.get("lineType") == "Item" and (l.get("quantity") or 0) > 0
    ]
    payload = {
        "label": label,
        "identity": {
            "tenant": s.bc_tenant_id,
            "environment": s.bc_environment_id,
            "environment_type": et.type_name,
            "company_id": str(s.bc_company_id),
            "company_name": s.bc_company_name,
            "company_api_name": match[0].get("name"),
            "TEST_ALLOW_POSTING": s.test_allow_posting,
            "web_client": s.bc_web_client_url,
        },
        "purchase_order": {
            "number": header.get("number"),
            "id": header.get("id"),
            "status": header.get("status"),
            "vendorNumber": header.get("vendorNumber"),
            "vendorName": header.get("vendorName"),
            "orderDate": header.get("orderDate"),
            "totalAmountIncludingTax": header.get("totalAmountIncludingTax"),
            "currencyCode": header.get("currencyCode"),
            "fullyReceived": header.get("fullyReceived"),
            "lastModifiedDateTime": header.get("lastModifiedDateTime"),
        },
        "item_lines": [
            {
                "sequence": l.get("sequence"),
                "item": l.get("lineObjectNumber"),
                "description": l.get("description"),
                "quantity": l.get("quantity"),
                "receivedQuantity": l.get("receivedQuantity"),
                "amountIncludingTax": l.get("amountIncludingTax"),
                "expectedReceiptDate": l.get("expectedReceiptDate"),
            }
            for l in item_lines
        ],
        "item_line_count": len(item_lines),
        "total_qty": sum((l.get("quantity") or 0) for l in item_lines),
        "total_received": sum((l.get("receivedQuantity") or 0) for l in item_lines),
        "all_line_count": len(lines),
    }
    out = Path(f"data/reports/db-a13-26KPO0491-{label}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(json.dumps({"wrote": str(out), "status": payload["purchase_order"]["status"],
                      "item_lines": payload["item_line_count"],
                      "total_qty": payload["total_qty"],
                      "total_received": payload["total_received"],
                      "env_type": et.type_name}, indent=2))
    return payload


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="before")
    args = parser.parse_args()
    asyncio.run(capture(args.label))


if __name__ == "__main__":
    main()
