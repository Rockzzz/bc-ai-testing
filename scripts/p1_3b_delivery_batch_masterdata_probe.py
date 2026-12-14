"""Read-only master-data check for Delivery Batch UAT prerequisites."""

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
    token, _info = await auth.acquire_token()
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
        "checks": {},
    }

    code, data = await get_json(
        client,
        headers,
        f"{base}/vendors",
        {
            "$filter": "number eq 'V-DB-TEST'",
            "$select": "id,number,displayName,blocked",
            "$top": 5,
        },
    )
    out["checks"]["vendor_V-DB-TEST"] = {
        "http": code,
        "value": data.get("value") if isinstance(data, dict) else None,
    }

    for item in ("ITEM-A", "ITEM-B", "ITEM-C"):
        code, data = await get_json(
            client,
            headers,
            f"{base}/items",
            {
                "$filter": f"number eq '{item}'",
                "$select": "id,number,displayName,type,blocked",
                "$top": 5,
            },
        )
        out["checks"][f"item_{item}"] = {
            "http": code,
            "value": data.get("value") if isinstance(data, dict) else None,
        }

    code, data = await get_json(
        client,
        headers,
        f"{base}/vendors",
        {
            "$filter": "contains(number,'DB') or contains(displayName,'Delivery')",
            "$select": "id,number,displayName",
            "$top": 15,
        },
    )
    out["checks"]["vendors_DB_search"] = {
        "http": code,
        "value": data.get("value") if isinstance(data, dict) else None,
    }

    code, data = await get_json(
        client,
        headers,
        f"{base}/items",
        {
            "$filter": "startswith(number,'ITEM-')",
            "$select": "id,number,displayName",
            "$top": 20,
        },
    )
    out["checks"]["items_ITEM_prefix"] = {
        "http": code,
        "value": data.get("value") if isinstance(data, dict) else None,
    }

    path = Path("data/reports/p1.3b-delivery-batch-masterdata-probe.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2)[:5000])
    print(f"wrote {path}")


if __name__ == "__main__":
    asyncio.run(main())
