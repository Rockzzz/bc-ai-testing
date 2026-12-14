"""Read-only search for Delivery Batch UAT alternate vendor/items in sandbox."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient


async def get_json(client, headers, url, params=None):
    response = await client.get(url, headers=headers, params=params or {})
    payload = response.json() if response.content else {}
    return response.status_code, payload


async def main() -> None:
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.bc_environment_id == "FQ_08122026"
    assert settings.bc_company_id == "9dc65ada-0f4a-ee11-be6d-6045bd14467b"
    assert settings.test_allow_posting is False

    auth = EntraClientCredentialsAuth(settings)
    token, _ = await auth.acquire_token()
    base = (
        f"{settings.bc_base_url.rstrip('/')}/v2.0/{settings.bc_tenant_id}/"
        f"{settings.bc_environment_id}/api/{settings.bc_api_version}/"
        f"companies({settings.bc_company_id})"
    )
    client = ReadOnlyHttpClient(
        allowed_hosts=list(settings.allowed_api_hosts),
        path_validator=lambda url: (
            None
            if url.startswith(base)
            else (_ for _ in ()).throw(PermissionError("URL outside company base"))
        ),
    )
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    out: dict = {
        "read_only": True,
        "writes_executed": False,
        "environment_id": settings.bc_environment_id,
        "company_id": settings.bc_company_id,
        "purpose": "Find alternate master data for Delivery Batch UAT (V-DB-TEST / ITEM-A/B/C missing)",
        "vendors_sample": None,
        "items_inventory_sample": None,
        "payment_terms": None,
        "recommendation": None,
    }

    # Sample vendors (standard API fields — payment terms detail may be limited)
    code, data = await get_json(
        client,
        headers,
        f"{base}/vendors",
        {
            "$top": 15,
            "$select": "id,number,displayName,blocked,currencyCode,paymentTermsId",
            "$orderby": "number",
        },
    )
    out["vendors_sample"] = {
        "http": code,
        "count": len(data.get("value") or []) if isinstance(data, dict) else 0,
        "value": data.get("value") if isinstance(data, dict) else None,
        "error": None if code < 400 else str(data)[:400],
    }

    # Inventory items
    code, data = await get_json(
        client,
        headers,
        f"{base}/items",
        {
            "$top": 20,
            "$filter": "type eq 'Inventory'",
            "$select": "id,number,displayName,type,blocked,unitPrice",
            "$orderby": "number",
        },
    )
    out["items_inventory_sample"] = {
        "http": code,
        "count": len(data.get("value") or []) if isinstance(data, dict) else 0,
        "value": data.get("value") if isinstance(data, dict) else None,
        "error": None if code < 400 else str(data)[:400],
    }

    # Payment terms if exposed
    for path in ("paymentTerms", "paymentTerm"):
        code, data = await get_json(
            client,
            headers,
            f"{base}/{path}",
            {"$top": 20, "$select": "id,code,displayName"},
        )
        if code < 400:
            out["payment_terms"] = {
                "entity": path,
                "http": code,
                "value": data.get("value") if isinstance(data, dict) else None,
            }
            break
        out.setdefault("payment_terms_attempts", []).append(
            {"entity": path, "http": code, "error": str(data)[:200]}
        )

    vendors = (out["vendors_sample"] or {}).get("value") or []
    items = (out["items_inventory_sample"] or {}).get("value") or []
    if not vendors or not items:
        out["recommendation"] = (
            "Cannot propose substitutes from API samples. Create V-DB-TEST and "
            "ITEM-A/B/C in FQ_08122026 / NEW MASQ-KSA per UAT §2.3, or provide "
            "alternate codes used in this company."
        )
    else:
        out["recommendation"] = {
            "preferred": "Create dedicated V-DB-TEST + ITEM-A/B/C so UAT amounts match the doc",
            "temporary_substitute_if_authorized": {
                "vendor_candidate": vendors[0],
                "item_candidates": items[:3],
                "caveat": (
                    "Substitutes will NOT match staged 20/30/40/10 terms or the "
                    "100,000 amount table unless configured. Prefer creating UAT master data."
                ),
            },
        }

    path = Path("data/reports/p1.3b-delivery-batch-uat-alternates.json")
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(json.dumps(out, indent=2, default=str)[:6000])
    print(f"wrote {path}")


if __name__ == "__main__":
    asyncio.run(main())
