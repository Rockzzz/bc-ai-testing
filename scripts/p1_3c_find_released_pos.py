"""Read-only: search for Released / Pending Approval POs beyond default top sample."""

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
    s = get_settings()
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
    out = {"read_only": True, "queries": []}
    for status in ("Released", "Pending Approval", "Open"):
        # Try quoted enum filter variants
        for filt in (
            f"status eq '{status}'",
            f"status eq {status}",
        ):
            code, data = await get_json(
                client,
                headers,
                f"{base}/purchaseOrders",
                {
                    "$top": 10,
                    "$filter": filt,
                    "$select": "id,number,status,vendorNumber,vendorName,fullyReceived",
                    "$orderby": "number desc",
                },
            )
            out["queries"].append(
                {
                    "filter": filt,
                    "http": code,
                    "count": len(data.get("value") or []) if isinstance(data, dict) else 0,
                    "value": data.get("value") if code < 400 and isinstance(data, dict) else None,
                    "error": data if code >= 400 else None,
                }
            )
            if code < 400:
                break
    path = Path("data/reports/p1.3c-po-status-search.json")
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(json.dumps(out, indent=2, default=str)[:4000])
    print("wrote", path)


if __name__ == "__main__":
    asyncio.run(main())
