"""Page content from a Business Central web client accessibility tree.

Freefall's Windows client still reads the UI Automation control view. On Brave
that view is the browser chrome, so this reader uses a different input: the
raw view of the render widget, already walked by ``uia_walk``. Values sit in
the Name of Text, Button, Group and DataItem elements ("Inventory: 0.").

The 150-element cap is applied after that role filter, not before, and it is
not raised. A walk that stops early is truncated and cannot pass.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

USEFUL_ROLES = frozenset({"text", "button", "group", "dataitem"})
ELEMENT_LIMIT = 150
NAME_LIMIT = 200

# Exact captions. "Maximum Inventory" and "Inventory Posting Group" are not Inventory.
_CANONICAL = {
    "no.": "item_no",
    "item no.": "item_no",
    "description": "description",
    "inventory": "inventory",
    "buy-from vendor name": "vendor_name",
    "vendor name": "vendor_name",
}
_ITEM_NO_BARE = re.compile(r"^item no\.\s+(\S+)$", re.IGNORECASE)
# Purchase Order heading: "26KPO0491 ∙ Zhongshan SUFN Lighting Technology Co., Ltd"
_DOC_HEADING = re.compile(r"^([A-Za-z0-9][A-Za-z0-9./-]*)\s+[∙·•]\s+\S")
_VENDOR_NAME = re.compile(r"^vendor name\s+(.+)$", re.IGNORECASE)


@dataclass(frozen=True)
class PageNode:
    role: str
    name: str


@dataclass
class PageExtract:
    elements: list[PageNode]
    fields: dict[str, str]
    duplicates: dict[str, list[str]]
    truncated: bool
    limited: bool
    useful_count: int


@dataclass(frozen=True)
class FieldExpect:
    key: str
    expected: Any
    numeric: bool = False


def collect(nodes: list[PageNode], *, truncated: bool = False) -> PageExtract:
    """Keep useful named elements, then apply the 150 cap."""
    useful: list[PageNode] = []
    for node in nodes:
        role = node.role.strip().lower()
        name = " ".join(node.name.split())
        if role not in USEFUL_ROLES or not name:
            continue
        if len(name) > NAME_LIMIT:
            name = name[:NAME_LIMIT]
        useful.append(PageNode(role, name))
    limited = len(useful) > ELEMENT_LIMIT
    kept = useful[:ELEMENT_LIMIT]
    found: dict[str, list[str]] = defaultdict(list)
    for node in kept:
        parsed = _labeled(node.name)
        if parsed is None:
            continue
        key, value = parsed
        if value not in found[key]:
            found[key].append(value)
    fields = {key: values[0] for key, values in found.items() if len(values) == 1}
    duplicates = {key: values for key, values in found.items() if len(values) > 1}
    return PageExtract(
        elements=kept,
        fields=fields,
        duplicates=duplicates,
        truncated=truncated,
        limited=limited,
        useful_count=len(useful),
    )


def judge(
    extract: PageExtract,
    expects: list[FieldExpect],
    *,
    record: str | None = None,
) -> list[dict[str, Any]]:
    """Compare extracted names with API values. A truncated tree does not pass."""
    if extract.truncated:
        return [
            {
                "name": "page_tree",
                "outcome": "fail",
                "reason": "truncated",
                "derived_from_api": True,
                "decided_by": "framework",
            }
        ]
    checks: list[dict[str, Any]] = []
    if record is not None:
        checks.append(_record_check(extract, str(record)))
    for spec in expects:
        checks.append(_field_check(extract, spec))
    return checks


def _record_check(extract: PageExtract, record: str) -> dict[str, Any]:
    check: dict[str, Any] = {
        "name": "record",
        "field": "item_no",
        "expected": record,
        "derived_from_api": True,
        "decided_by": "framework",
    }
    if "item_no" in extract.duplicates:
        check["outcome"] = "fail"
        check["reason"] = "duplicate"
        check["actual"] = extract.duplicates["item_no"]
        return check
    actual = extract.fields.get("item_no")
    check["actual"] = actual
    if actual is None:
        check["outcome"] = "fail"
        check["reason"] = "missing"
    elif actual != record:
        check["outcome"] = "mismatch"
        check["reason"] = "record"
    else:
        check["outcome"] = "pass"
    return check


def _field_check(extract: PageExtract, spec: FieldExpect) -> dict[str, Any]:
    check: dict[str, Any] = {
        "name": spec.key,
        "field": spec.key,
        "expected": spec.expected,
        "derived_from_api": True,
        "decided_by": "framework",
        "numeric": spec.numeric,
    }
    if spec.key in extract.duplicates:
        check["outcome"] = "fail"
        check["reason"] = "duplicate"
        check["actual"] = extract.duplicates[spec.key]
        return check
    actual = extract.fields.get(spec.key)
    check["actual"] = actual
    if actual is None:
        check["outcome"] = "fail"
        check["reason"] = "missing"
        return check
    if spec.numeric:
        got = _number(actual)
        want = _number(spec.expected)
        check["parsed"] = None if got is None else str(got)
        if got is None or want is None or got != want:
            check["outcome"] = "mismatch"
        else:
            check["outcome"] = "pass"
        return check
    if _text(actual) != _text(spec.expected):
        check["outcome"] = "mismatch"
    else:
        check["outcome"] = "pass"
    return check


def _labeled(name: str) -> tuple[str, str] | None:
    bare = _ITEM_NO_BARE.match(name)
    if bare:
        return "item_no", _strip_period(bare.group(1))
    heading = _DOC_HEADING.match(name)
    if heading and any(char.isdigit() for char in heading.group(1)):
        return "item_no", heading.group(1)
    vendor = _VENDOR_NAME.match(name) if ":" not in name else None
    if vendor and vendor.group(1).strip():
        return "vendor_name", _strip_period(vendor.group(1))
    if ":" not in name:
        return None
    label, value = name.split(":", 1)
    key = _CANONICAL.get(label.strip().lower())
    value = value.strip()
    if key is None or not value:
        return None
    # A list row name is one string: "No.: IT005662. Description: ... Inventory: 0."
    # The number is the first token. Descriptions and vendor names keep their spaces.
    if key == "item_no":
        value = value.split()[0]
    return key, _strip_period(value)


def _strip_period(value: str) -> str:
    value = " ".join(value.split())
    if value.endswith("."):
        value = value[:-1].rstrip()
    return value


def _text(value: Any) -> str:
    return _strip_period(str(value))


def _number(value: Any) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip().replace(" ", "")
    if not text:
        return None
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def failed(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [c for c in checks if c.get("outcome") != "pass"]
