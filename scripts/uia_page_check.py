"""Read-only acceptance: raw-view page names against a Business Central API GET.

Opens existing sandbox records in the signed-in browser. Does not click, type,
start Freefall, capture a screenshot, or post.

    .venv\\Scripts\\python scripts\\uia_page_check.py
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import bc_ai_testing.core  # noqa: E402,F401  (load order: avoids a pre-existing circular import)
from bc_ai_testing.adapters.bc_api.client import BusinessCentralClient  # noqa: E402
from bc_ai_testing.adapters.freefall import guard  # noqa: E402
from bc_ai_testing.adapters.freefall.page_tree import (  # noqa: E402
    FieldExpect,
    collect,
    failed,
    judge,
)
from bc_ai_testing.adapters.freefall.uia_walk import WalkError, walk_render_widget  # noqa: E402
from bc_ai_testing.config.settings import get_settings  # noqa: E402

MARKER = "(NEWMKS)"
ITEM_PAGE = "item_list"
PO_PAGE = "purchase_order"
PO_NUMBER = "26KPO0491"
SELECT = "number,displayName,inventory"


def _safe(text: str) -> str:
    lowered = text.lower()
    if "http" in lowered or "dynamics.com" in lowered or "bearer" in lowered:
        return "details omitted"
    return text


def _brave() -> str:
    candidates = [
        os.path.expandvars(r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
        os.path.expandvars(
            r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser\Application\brave.exe"
        ),
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise SystemExit("Brave was not found. This check does not start another browser.")


def _open(url: str) -> None:
    subprocess.Popen(  # noqa: S603
        [_brave(), url],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


def _window(expect: list[str], timeout_s: float):
    deadline = time.monotonic() + timeout_s
    last = "the Business Central window was not verified"
    while time.monotonic() < deadline:
        try:
            window = guard.select_bc_window(guard.list_visible_windows(), MARKER, expect)
        except guard.Blocked as exc:
            last = str(exc)
            time.sleep(1)
            continue
        guard.bring_to_front(window)
        time.sleep(0.4)
        try:
            return guard.confirm_foreground(guard.read_foreground_window(), window, MARKER, expect)
        except guard.Blocked as exc:
            last = str(exc)
            time.sleep(0.5)
    raise RuntimeError(last)


def _read(hwnd: int, record: str, expects: list[FieldExpect], timeout_s: float):
    deadline = time.monotonic() + timeout_s
    last_checks = None
    last_extract = None
    last_raw = 0
    while time.monotonic() < deadline:
        walk = walk_render_widget(hwnd, prefer=record)
        if not walk.widget_found:
            if time.monotonic() >= deadline:
                raise RuntimeError("the browser render widget was not found")
            time.sleep(2)
            continue
        extract = collect(walk.nodes, truncated=walk.truncated)
        checks = judge(extract, expects, record=record)
        last_checks, last_extract, last_raw = checks, extract, walk.raw_nodes
        if not failed(checks):
            break
        # A truncated tree will not become complete by waiting.
        if extract.truncated:
            break
        time.sleep(2)
    return last_checks, last_extract, last_raw


def _report(label: str, checks, extract, raw_nodes: int) -> bool:
    bad = failed(checks or [])
    print(f"{label} RESULT {'FAIL' if bad else 'PASS'}")
    if extract is not None:
        print(
            f"  tree useful={extract.useful_count} kept={len(extract.elements)} "
            f"limited={extract.limited} truncated={extract.truncated} raw={raw_nodes}"
        )
    for check in checks or []:
        field = check.get("name") or check.get("field")
        reason = check.get("reason")
        extra = f" ({reason})" if reason and check.get("outcome") != "pass" else ""
        print(f"  {field} {str(check.get('outcome', 'fail')).upper()}{extra}")
        if check.get("outcome") != "pass":
            print(f"    expected {check.get('expected')!r}")
            print(f"    actual {check.get('actual')!r}")
    if extract is not None and extract.truncated and extract.fields:
        print(f"  parsed before cutoff: {extract.fields}")
    return not bad


async def _rows(client: BusinessCentralClient, path: str, params: dict) -> list[dict]:
    payload = await client.get(path, params=params)
    rows = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise RuntimeError(f"{path} GET did not return a list")
    return [row for row in rows if isinstance(row, dict)]


async def _items(client: BusinessCentralClient) -> list[dict]:
    primary = await _rows(
        client,
        "items",
        {"$select": SELECT, "$filter": "number eq 'IT005662'", "$top": "1"},
    )
    others = await _rows(
        client,
        "items",
        {"$select": SELECT, "$filter": "number ne 'IT005662'", "$orderby": "number", "$top": "2"},
    )
    rows = primary + others
    if not primary:
        raise RuntimeError("IT005662 was not returned by the sandbox API")
    return rows


def _expects_item(row: dict) -> list[FieldExpect]:
    return [
        FieldExpect("item_no", row.get("number")),
        FieldExpect("description", row.get("displayName")),
        FieldExpect("inventory", row.get("inventory"), numeric=True),
    ]


def _expects_po(row: dict) -> list[FieldExpect]:
    expects = [FieldExpect("item_no", row.get("number"))]
    if row.get("vendorName") is not None:
        expects.append(FieldExpect("vendor_name", row.get("vendorName")))
    return expects


async def main() -> int:
    settings = get_settings()
    posting = (
        settings.test_allow_posting
        or settings.test_allow_irreversible
        or settings.test_allow_destructive
    )
    if posting:
        raise SystemExit("posting, irreversible and destructive switches must stay false")
    print(
        f"sandbox environment {settings.bc_environment} company {settings.bc_company_name} "
        "read-only raw view"
    )
    client = BusinessCentralClient(settings)
    items = await _items(client)
    try:
        purchase = await _rows(
            client,
            "purchaseOrders",
            {
                "$select": "number,vendorName",
                "$filter": f"number eq '{PO_NUMBER}'",
                "$top": "1",
            },
        )
    except RuntimeError as exc:
        print(f"purchase order API {_safe(str(exc))}")
        purchase = await _rows(
            client,
            "purchaseOrders",
            {"$select": "number", "$filter": f"number eq '{PO_NUMBER}'", "$top": "1"},
        )

    passed = True
    for row in items:
        number = str(row.get("number") or "")
        print(f"item {number}")
        try:
            url = guard.sandbox_page_url(settings, ITEM_PAGE, {"No.": number})
            _open(url)
            window = _window(["Items"], 40)
            checks, extract, raw_nodes = _read(int(window.hwnd), number, _expects_item(row), 50)
        except (guard.Blocked, WalkError, RuntimeError, OSError, TimeoutError) as exc:
            print(f"{number} RESULT FAIL")
            print(f"  {_safe(str(exc))}")
            passed = False
            continue
        passed = _report(number, checks, extract, raw_nodes) and passed

    print(f"purchase order {PO_NUMBER}")
    if not purchase:
        print(f"{PO_NUMBER} RESULT FAIL")
        print("  the sandbox API did not return this existing order")
        return 1
    row = purchase[0]
    try:
        url = guard.sandbox_page_url(settings, PO_PAGE, {"No.": PO_NUMBER})
        _open(url)
        window = _window([PO_NUMBER], 40)
        checks, extract, raw_nodes = _read(int(window.hwnd), PO_NUMBER, _expects_po(row), 50)
    except (guard.Blocked, WalkError, RuntimeError, OSError, TimeoutError) as exc:
        message = str(exc)
        if "more than one" not in message and PO_NUMBER not in message:
            print(f"{PO_NUMBER} RESULT FAIL")
            print(f"  {_safe(message)}")
            return 1
        try:
            window = _window(["Purchase"], 15)
            checks, extract, raw_nodes = _read(int(window.hwnd), PO_NUMBER, _expects_po(row), 50)
        except (guard.Blocked, WalkError, RuntimeError, OSError, TimeoutError) as again:
            print(f"{PO_NUMBER} RESULT FAIL")
            print(f"  {_safe(str(again))}")
            return 1
    passed = _report(PO_NUMBER, checks, extract, raw_nodes) and passed
    print("ACCEPTANCE", "PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
