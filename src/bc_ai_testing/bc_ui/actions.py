"""``bc_*`` action types for Playwright scenario steps.

YAML (inside a playwright step's ``params.actions``)::

    - {type: bc_open, page: payment_stages, filter: {Document No.: "{{po}}"}}
    - {type: bc_read_grid, cols: [Batch No., Paid Amount, Status], save_as: stages,
       expect: [{where: {Batch No.: "1"}, values: {Status: Fully Paid, Outstanding: 0}}]}
    - {type: bc_read_fields, fields: [Status, Vendor Invoice No.], expect: {Status: Released}}
    - {type: bc_set_cell, grid: Lines, key: {Line No.: 20000},
       column: Direct Unit Cost Excl. VAT, value: 20}
    - {type: bc_set_field, field: Vendor Invoice No., value: UAT-0505-B2}
    - {type: bc_action, name: Release}                       # or menu: [Order], name: Dimensions
    - {type: bc_dialog, button: "Yes", expect_text: "post the journal lines"}
    - {type: bc_expect_dialog, contains: "lower than already paid"}
    - {type: bc_screenshot, name: stages-after-increase}

Read-only types never change BC data; the policy engine lets them run without a write
permit. Every other bc_* type is mutating and goes through the safety gate.
"""

from __future__ import annotations

import asyncio
import re
import time
from pathlib import Path
from typing import Any

from bc_ai_testing.bc_ui.client import BCPage, BCUIError
from bc_ai_testing.bc_ui.registry import resolve_page

BC_READONLY_ACTIONS = frozenset(
    {
        "bc_open",
        "bc_page_info",
        "bc_read_grid",
        "bc_read_fields",
        "bc_expect_dialog",
        "bc_screenshot",
        # UI-only: open a collapsed section / select a row. No BC data changes.
        "bc_expand",
        "bc_select_row",
        "bc_read_fasttabs",
    }
)
BC_MUTATING_ACTIONS = frozenset({"bc_action", "bc_set_field", "bc_set_cell", "bc_dialog"})
BC_ACTIONS = BC_READONLY_ACTIONS | BC_MUTATING_ACTIONS

_NUM = re.compile(r"^-?[\d,]*\.?\d+$")
_POSTING = re.compile(r"\bpost(\b|\.{3}|ing)|receive and invoice|\binvoice\b", re.I)


def posting_actions(actions: list[Any]) -> list[str]:
    """Names of actions that post ledger entries (need TEST_ALLOW_POSTING=true).

    Matches action names, menu items, dialog buttons and dialog options such as
    "Post...", "Post", "Post and Print", "Receive and Invoice".
    """
    hits: list[str] = []
    for action in actions or []:
        if not isinstance(action, dict):
            continue
        kind = str(action.get("type", "")).lower()
        if kind == "bc_action":
            names = [str(action.get("name", "")), *map(str, action.get("menu") or [])]
        elif kind == "bc_dialog":
            names = [str(action.get("button", "")), str(action.get("choose") or "")]
        else:
            continue
        hits.extend(n for n in names if n and _POSTING.search(n))
    return hits


def _as_number(value: object) -> float | None:
    text = str(value).strip()
    if not _NUM.match(text):
        return None
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


PRESENT, ABSENT = "<present>", "<absent>"


def values_match(actual: object, expected: object) -> bool:
    """BC shows "18,854.99"; YAML may say 18854.99. Numbers compare as numbers (0.005).

    ``<present>``: the field is on the page and not blank. ``<absent>``: the field is not
    on the page (the reader returned null). Use these for "shows X" / "hides X" checks.
    """
    if expected == PRESENT:
        return actual is not None and str(actual).strip() != ""
    if expected == ABSENT:
        return actual is None
    if actual is None:
        return False
    a, e = _as_number(actual), _as_number(expected)
    if a is not None and e is not None:
        return abs(a - e) < 0.005
    return str(actual).strip().lower() == str(expected).strip().lower()


class ExpectationFailed(AssertionError):
    """A bc_* expectation did not hold. ``checks`` keeps expected vs actual for the report."""

    def __init__(self, message: str, checks: list[dict[str, Any]]) -> None:
        super().__init__(message)
        self.checks = checks


def grid_checks(
    rows: list[dict[str, Any]], expectations: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """One record per checked value: {check, expected, actual, ok}.

    Each expectation: {where: {col: val}, values: {col: val}, count?: n}.
    """
    out: list[dict[str, Any]] = []
    for exp in expectations:
        where = exp.get("where") or {}
        label = ", ".join(f"{k}={v}" for k, v in where.items()) or "any row"
        hits = [r for r in rows if all(values_match(r.get(k, ""), v) for k, v in where.items())]
        if "count" in exp:
            ok = len(hits) == int(exp["count"])
            out.append(
                {
                    "check": f"{label}: row count",
                    "expected": int(exp["count"]),
                    "actual": len(hits),
                    "ok": ok,
                }
            )
            if not ok:
                continue
        if not hits:
            out.append(
                {
                    "check": f"{label}: row exists",
                    "expected": "a matching row",
                    "actual": "no row",
                    "ok": False,
                }
            )
            continue
        for col, want in (exp.get("values") or {}).items():
            got = hits[0].get(col)
            out.append(
                {
                    "check": f"{label}: {col}",
                    "expected": want,
                    "actual": got,
                    "ok": values_match(got, want),
                }
            )
    return out


def field_checks(
    values: dict[str, Any],
    expected: dict[str, Any],
    states: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """One record per field. ``outcome`` is absent, collapsed, not_loaded, hidden or visible.

    ``hidden`` (a value in the page data that is not displayed) passes ``<absent>`` and
    fails ``<present>``.

    ``not_loaded`` fails both ``<present>`` and ``<absent>``: the page had not drawn the
    value, so neither "shown" nor "hidden" is known. A value found only after a FastTab
    was opened is ``collapsed`` (the field is on the page). A value already showing is
    ``visible``, so ``<absent>`` fails: visible when it should be hidden.
    """
    states = states or {}
    out: list[dict[str, Any]] = []
    for name, want in expected.items():
        actual = values.get(name)
        state = states.get(name)
        if state == "not_loaded":
            ok = False
            shown: Any = "not loaded"
        elif state == "hidden" and want in (PRESENT, ABSENT):
            # In the page data but not displayed: hidden from the user.
            ok = want == ABSENT
            shown = f"hidden (value {actual!r} not displayed)"
        else:
            ok = values_match(actual, want)
            shown = actual
        if state is None:
            state = "absent" if actual is None else "visible"
        out.append(
            {
                "check": name,
                "expected": want,
                "actual": shown,
                "ok": ok,
                "outcome": state,
            }
        )
    return out


def _failures(checks: list[dict[str, Any]]) -> list[str]:
    msgs = []
    for c in checks:
        if c["ok"]:
            continue
        if c["actual"] == "no row":
            msgs.append(f"no row matches {c['check'].rsplit(':', 1)[0]}")
        else:
            msgs.append(f"{c['check']}: expected {c['expected']!r}, got {c['actual']!r}")
    return msgs


def check_grid(rows: list[dict[str, Any]], expectations: list[dict[str, Any]]) -> list[str]:
    """Failure messages only (see grid_checks for the full record)."""
    return _failures(grid_checks(rows, expectations))


def check_fields(values: dict[str, Any], expected: dict[str, Any]) -> list[str]:
    return _failures(field_checks(values, expected))


def _check_value_taken(result: dict[str, Any], wanted: object, label: str) -> None:
    """A read-only control ignores typing without any message (26KPO0492 line 10000, Quantity
    of a planning-line-managed line, 2026-12-17). If a dialog explains a refusal, the normal
    error check reports it; otherwise an unchanged value is an error, not a silent pass."""
    after = result.get("after")
    page = result.get("page") or {}
    if after is None or page.get("dialogs") or page.get("errors"):
        return
    if str(wanted).strip() == "" and str(after).strip() == "":
        return
    if not values_match(after, wanted):
        raise BCUIError(
            f"{label}: typed {wanted!r} but the page shows {after!r}. The field may be "
            "read-only here (e.g. a line managed by Project Planning Lines) or BC changed it."
        )


async def run_bc_action(
    bc: BCPage,
    action: dict[str, Any],
    *,
    screenshot_dir: Path,
    step_id: str,
    index: int,
    saved: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run one bc_* action.

    Raises AssertionError on a failed expectation and BCUIError on UI trouble.
    """
    kind = str(action.get("type", "")).lower()
    result: dict[str, Any] = {"type": kind}

    if kind == "bc_open":
        info = await bc.open(resolve_page(action["page"]), action.get("filter"))
        result.update(title=info.get("title"), grids=info.get("grids"))
    elif kind == "bc_page_info":
        result["page"] = await bc.info()
    elif kind == "bc_read_grid":
        data = await bc.read_grid(
            action.get("grid"),
            action.get("cols"),
            action.get("where"),
            int(action.get("limit", 50)),
        )
        result["rows"] = data["rows"]
        if data.get("missingColumns"):
            result["missing_columns"] = data["missingColumns"]
        checks = grid_checks(data["rows"], list(action.get("expect") or []))
        result["checks"] = checks
        if not all(c["ok"] for c in checks):
            raise ExpectationFailed("; ".join(_failures(checks)), checks)
    elif kind == "bc_read_fields":
        values = await bc.read_fields(list(action["fields"]))
        result["fields"] = values
        states = getattr(bc, "field_states", None)
        if states:
            result["field_states"] = states
        checks = field_checks(values, dict(action.get("expect") or {}), states)
        result["checks"] = checks
        if not all(c["ok"] for c in checks):
            raise ExpectationFailed("; ".join(_failures(checks)), checks)
    elif kind == "bc_expect_dialog":
        # Dialogs open a moment after the click that causes them: poll, don't check once.
        want = str(action.get("contains", ""))
        deadline = time.monotonic() + int(action.get("timeout_ms", 5000)) / 1000
        while True:
            dialogs = await bc.dialogs()
            text = " | ".join(d.get("text", "") for d in dialogs)
            if dialogs and want.lower() in text.lower():
                break
            if time.monotonic() >= deadline:
                check = {
                    "check": "dialog contains",
                    "expected": want,
                    "actual": text[:200] or "no dialog",
                    "ok": False,
                }
                raise ExpectationFailed(
                    f"expected a dialog containing {want!r}, got {text!r}", [check]
                )
            await asyncio.sleep(0.25)
        result["dialog"] = text
        result["checks"] = [
            {"check": "dialog contains", "expected": want, "actual": "found", "ok": True}
        ]
    elif kind == "bc_screenshot":
        name = re.sub(r"[^A-Za-z0-9_-]+", "-", str(action.get("name") or f"{step_id}_{index}"))
        result["screenshot"] = await bc.screenshot(
            screenshot_dir / f"{step_id}_{index:02d}_{name}.png",
            full_page=bool(action.get("full_page", False)),
        )
    elif kind == "bc_expand":
        result["expanded"] = await bc.expand(str(action["section"]))
    elif kind == "bc_read_fasttabs":
        # expect: {present: [caption, ...], absent: [caption, ...]}; captions match exactly
        # A tab BC keeps in the page but hides (visible false) is not shown to the user.
        tabs = await bc.fasttabs()
        result["fasttabs"] = [t["caption"] for t in tabs if t.get("visible", True)]
        result["hidden_fasttabs"] = [t["caption"] for t in tabs if not t.get("visible", True)]
        names = {t["caption"].lower() for t in tabs if t.get("visible", True)}
        hidden = {t["caption"].lower() for t in tabs if not t.get("visible", True)}

        def seen(c: str) -> str:
            if c.lower() in names:
                return "shown"
            return "hidden" if c.lower() in hidden else "not on page"

        want = action.get("expect") or {}
        checks = [
            {"check": f"FastTab {c}", "expected": "<present>", "actual": seen(c),
             "ok": c.lower() in names}
            for c in want.get("present") or []
        ] + [
            {"check": f"FastTab {c}", "expected": "<absent>", "actual": seen(c),
             "ok": c.lower() not in names}
            for c in want.get("absent") or []
        ]
        result["checks"] = checks
        if not all(c["ok"] for c in checks):
            raise ExpectationFailed("; ".join(_failures(checks)), checks)
    elif kind == "bc_select_row":
        key = dict(action["key"])
        if len(key) != 1:
            raise ValueError("bc_select_row key must have exactly one column")
        ((key_col, key_val),) = key.items()
        result.update(await bc.select_row(action.get("grid"), key_col, key_val))
    elif kind == "bc_action":
        info = await bc.click_action(str(action["name"]), list(action.get("menu") or []))
        result.update(dialogs=info.get("dialogs"), errors=info.get("errors"))
    elif kind == "bc_set_field":
        result.update(await bc.set_field(str(action["field"]), action["value"]))
        if action.get("check_value", True):
            _check_value_taken(result, action["value"], str(action["field"]))
    elif kind == "bc_set_cell":
        key = dict(action["key"])
        if len(key) != 1:
            raise ValueError("bc_set_cell key must have exactly one column, e.g. {Line No.: 20000}")
        ((key_col, key_val),) = key.items()
        result.update(
            await bc.set_cell(
                action.get("grid"), key_col, key_val, str(action["column"]), action["value"]
            )
        )
        if action.get("check_value", True):
            _check_value_taken(result, action["value"], f"{key_col}={key_val} {action['column']}")
    elif kind == "bc_dialog":
        result.update(
            await bc.answer_dialog(
                str(action["button"]), action.get("expect_text"), action.get("choose")
            )
        )
    else:
        raise ValueError(f"unknown bc action {kind!r}; known: {sorted(BC_ACTIONS)}")

    if saved is not None and action.get("save_as"):
        saved[str(action["save_as"])] = {k: v for k, v in result.items() if k != "type"}
    # Surface BC errors raised by the step so a run never silently continues past one.
    if kind in BC_MUTATING_ACTIONS:
        page_info = result.get("page")
        page: dict[str, Any] = page_info if isinstance(page_info, dict) else {}
        errs = result.get("errors") or page.get("errors") or []
        if errs and not action.get("allow_errors"):
            raise BCUIError(f"BC reported an error after {kind}: {errs}")
    return result


__all__ = [
    "BC_ACTIONS",
    "BC_MUTATING_ACTIONS",
    "BC_READONLY_ACTIONS",
    "BCUIError",
    "check_fields",
    "check_grid",
    "posting_actions",
    "run_bc_action",
    "values_match",
]
