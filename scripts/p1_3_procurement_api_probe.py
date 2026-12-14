"""P1.3 read-only Procurement API probe — GET only, no writes.

Uses Entra + ReadOnlyHttpClient directly to avoid adapter import cycles and to
keep every data-plane call on the hardened GET-only path.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from urllib.parse import quote

from bc_ai_testing.config.settings import get_settings
from bc_ai_testing.core.entra_auth import EntraClientCredentialsAuth
from bc_ai_testing.core.readonly_transport import ReadOnlyHttpClient

CANDIDATES = [
    "purchaseOrders",
    "purchaseOrderLines",
    "purchaseInvoices",
    "purchaseInvoiceLines",
    "purchaseReceipts",
    "purchaseCreditMemos",
    "vendors",
    "vendorPurchases",
    "items",
    "itemLedgerEntries",
    "generalLedgerEntries",
]

SELECT = {
    "purchaseOrders": "id,number,status,vendorNumber,vendorName",
    "vendors": "id,number,displayName,blocked",
    "items": "id,number,displayName,type,blocked",
}


def company_base(settings) -> str:
    return (
        f"{settings.bc_base_url.rstrip('/')}/v2.0/{settings.bc_tenant_id}/"
        f"{settings.bc_environment_id}/api/{settings.bc_api_version}/"
        f"companies({settings.bc_company_id})"
    )


async def probe() -> dict:
    get_settings.cache_clear()
    settings = get_settings()
    if settings.bc_company_id != "9dc65ada-0f4a-ee11-be6d-6045bd14467b":
        raise SystemExit("Company must be pinned to NEW MASQ-KSA before probing")
    if settings.bc_environment_id != "FQ_08122026":
        raise SystemExit("Environment must remain FQ_08122026")
    if settings.test_allow_posting:
        raise SystemExit("TEST_ALLOW_POSTING must be false for P1.3 probe")

    auth = EntraClientCredentialsAuth(settings)
    token, _info = await auth.acquire_token()
    base = company_base(settings)
    hosts = list(settings.allowed_api_hosts) or ["api.businesscentral.dynamics.com"]
    # Company-scoped GETs: host allowlist + GET-only; path must stay under company base.
    client = ReadOnlyHttpClient(
        allowed_hosts=hosts,
        path_validator=lambda url: _assert_under_company_base(url, base),
    )
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    results: list[dict] = []

    for name in CANDIDATES:
        url = f"{base}/{name}"
        try:
            response = await client.get(url, headers=headers, params={"$top": 1})
            if response.status_code >= 400:
                results.append(
                    {
                        "entity": name,
                        "status": "unavailable",
                        "http": response.status_code,
                        "error": response.text[:300],
                    }
                )
                print(f"FAIL {name} http={response.status_code}")
                continue
            data = response.json()
            values = data.get("value") if isinstance(data, dict) else None
            count = len(values) if isinstance(values, list) else None
            sample_keys = sorted(values[0].keys()) if values else []
            detail = None
            if name in SELECT:
                fuller = await client.get(
                    url,
                    headers=headers,
                    params={"$top": 5, "$select": SELECT[name]},
                )
                detail = fuller.json().get("value") if fuller.status_code < 400 else None
                if name == "purchaseOrders":
                    openish = await client.get(
                        url,
                        headers=headers,
                        params={
                            "$top": 5,
                            "$filter": "status eq 'Open' or status eq 'Released'",
                            "$select": SELECT[name],
                        },
                    )
                    detail = {
                        "any_top5": detail,
                        "open_or_released_top5": (
                            openish.json().get("value") if openish.status_code < 400 else None
                        ),
                        "open_or_released_http": openish.status_code,
                    }
            results.append(
                {
                    "entity": name,
                    "status": "available",
                    "http": 200,
                    "sample_count_top1": count,
                    "sample_keys": sample_keys,
                    "samples": detail,
                }
            )
            print(f"OK  {name} top1={count}")
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            match = re.search(r"\((\d{3})\)", msg)
            results.append(
                {
                    "entity": name,
                    "status": "unavailable",
                    "http": int(match.group(1)) if match else None,
                    "error": msg[:400],
                }
            )
            print(f"FAIL {name}: {msg[:120]}")

    return {
        "read_only": True,
        "writes_executed": False,
        "tenant_id": settings.bc_tenant_id,
        "environment_id": settings.bc_environment_id,
        "company_id": settings.bc_company_id,
        "company_name": settings.bc_company_name,
        "company_base": base,
        "test_allow_posting": settings.test_allow_posting,
        "entities": results,
    }


def _assert_under_company_base(url: str, base: str) -> None:
    if not url.startswith(base):
        raise PermissionError(
            "P1.3 probe refused URL outside pinned company base "
            f"(expected prefix companies({quote(base.split('companies(')[-1][:36])}…))"
        )


def main() -> None:
    out = asyncio.run(probe())
    path = Path("data/reports/p1.3-procurement-api-probe.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
