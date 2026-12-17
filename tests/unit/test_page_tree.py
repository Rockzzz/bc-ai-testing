"""Raw-view page names. No desktop, browser, Freefall, network or model."""

from __future__ import annotations

import pytest

from bc_ai_testing.adapters.freefall import guard
from bc_ai_testing.adapters.freefall.page_tree import (
    ELEMENT_LIMIT,
    FieldExpect,
    PageNode,
    collect,
    failed,
    judge,
)
from bc_ai_testing.adapters.freefall.uia_walk import WalkResult
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.models.scenario import AdapterType, OperationKind
from bc_ai_testing.scenarios.loader import ScenarioLoader
from tests.unit.test_freefall_adapter import (
    BC_WINDOW,
    CU_READONLY_ACTIONS,
    REPO,
    Desktop,
    FakeTransport,
    _adapter,
    _context,
    _cu_settings,
    _settings,
    _step,
)


def _node(role: str, name: str) -> PageNode:
    return PageNode(role, name)


def _item_page() -> list[PageNode]:
    return [
        _node("button", "Address and search bar"),
        _node("group", "No.: IT005662."),
        _node("text", "IT005662"),
        _node("button", "Item No. IT005662"),
        _node("button", "Description: Recessed, Downlight, 1x6W, 139Lm, 3000K, ON-OFF, IP20."),
        _node("button", "Open menu for Description"),
        _node("group", "Inventory: 0."),
        _node("button", "Maximum Inventory"),
        _node("pane", "ignored"),
    ]


def test_labeled_names_match_the_api_and_ignore_chrome_and_similar_captions() -> None:
    extract = collect(_item_page())
    checks = judge(
        extract,
        [
            FieldExpect("item_no", "IT005662"),
            FieldExpect("description", "Recessed, Downlight, 1x6W, 139Lm, 3000K, ON-OFF, IP20"),
            FieldExpect("inventory", 0, numeric=True),
        ],
        record="IT005662",
    )
    assert failed(checks) == []
    assert extract.fields["inventory"] == "0"
    assert "Maximum Inventory" not in extract.fields.values()


def test_missing_field_fails() -> None:
    extract = collect([_node("group", "No.: IT005662.")])
    checks = judge(extract, [FieldExpect("inventory", 0, numeric=True)], record="IT005662")
    reasons = {c["field"]: c["reason"] for c in failed(checks)}
    assert reasons["inventory"] == "missing"
    assert "item_no" not in reasons


def test_duplicate_values_fail() -> None:
    extract = collect(
        [
            _node("group", "Inventory: 0."),
            _node("text", "Inventory: 4."),
            _node("group", "No.: IT005662."),
        ]
    )
    checks = judge(extract, [FieldExpect("inventory", 0, numeric=True)])
    (check,) = failed(checks)
    assert check["reason"] == "duplicate"
    assert check["actual"] == ["0", "4"]


def test_repeated_same_value_is_not_a_duplicate() -> None:
    extract = collect(
        [
            _node("group", "No.: IT005662."),
            _node("button", "Item No. IT005662"),
            _node("group", "Inventory: 0."),
        ]
    )
    assert extract.duplicates == {}
    outcome = judge(extract, [FieldExpect("item_no", "IT005662")], record="IT005662")[0]["outcome"]
    assert outcome == "pass"


def test_wrong_record_is_a_mismatch() -> None:
    extract = collect([_node("group", "No.: IT005661."), _node("group", "Inventory: 0.")])
    checks = judge(extract, [FieldExpect("item_no", "IT005662")], record="IT005662")
    assert any(c["reason"] == "record" and c["actual"] == "IT005661" for c in checks)


def test_truncated_tree_does_not_pass_even_when_names_match() -> None:
    extract = collect(_item_page(), truncated=True)
    checks = judge(extract, [FieldExpect("item_no", "IT005662")], record="IT005662")
    assert len(checks) == 1
    assert checks[0]["outcome"] == "fail"
    assert checks[0]["reason"] == "truncated"


def test_limit_is_applied_after_the_role_filter() -> None:
    chrome = [_node("button", f"tab {i}") for i in range(ELEMENT_LIMIT)]
    page = [_node("group", "No.: IT005662."), _node("group", "Inventory: 12.")]
    # Chrome buttons are useful roles, so they consume the cap when they come first.
    # A pane between them is not useful and must not consume a slot.
    nodes = [_node("pane", "toolbar")] + chrome + page
    extract = collect(nodes)
    assert extract.limited is True
    assert len(extract.elements) == ELEMENT_LIMIT
    assert extract.useful_count == ELEMENT_LIMIT + 2
    assert "item_no" not in extract.fields
    checks = judge(extract, [FieldExpect("item_no", "IT005662")])
    assert failed(checks)[0]["reason"] == "missing"


def test_page_fields_survive_when_chrome_roles_are_not_in_the_walk() -> None:
    filler = [_node("text", f"caption {i}") for i in range(40)]
    nodes = filler + [
        _node("group", "No.: IT009999."),
        _node("button", "Description: Lamp."),
        _node("group", "Inventory: 3."),
    ]
    extract = collect(nodes)
    assert extract.limited is False
    assert failed(judge(extract, [FieldExpect("description", "Lamp")], record="IT009999")) == []


def test_row_caption_does_not_turn_the_rest_of_the_row_into_a_second_number() -> None:
    extract = collect(
        [
            _node(
                "group",
                "No.: IT005662. Description: Recessed, Downlight. Inventory: 0. "
                "Unit Price: 0.00.",
            ),
            _node("button", "Item No. IT005662"),
            _node("button", "Description: Recessed, Downlight."),
            _node("group", "Inventory: 0."),
        ]
    )
    assert extract.duplicates == {}
    assert extract.fields["item_no"] == "IT005662"
    checks = judge(
        extract,
        [
            FieldExpect("item_no", "IT005662"),
            FieldExpect("description", "Recessed, Downlight"),
            FieldExpect("inventory", 0, numeric=True),
        ],
        record="IT005662",
    )
    assert failed(checks) == []


def test_purchase_order_heading_and_vendor_caption() -> None:
    extract = collect(
        [
            _node("text", "26KPO0491 ∙ Zhongshan SUFN Lighting Technology Co., Ltd"),
            _node("text", "26KPO0491 ∙ Zhongshan SUFN Lighting Technology Co., Ltd"),
            _node("button", "Vendor Name Zhongshan SUFN Lighting Technology Co., Ltd"),
            _node("text", "No.30th Industrial Avenue. Xiaolan Town"),
            _node("text", "Vendor No. VG00512"),
        ]
    )
    assert extract.duplicates == {}
    assert extract.fields["item_no"] == "26KPO0491"
    assert extract.fields["vendor_name"] == "Zhongshan SUFN Lighting Technology Co., Ltd"
    assert "vendor_no" not in extract.fields


def test_vendor_name_keeps_its_spaces() -> None:
    extract = collect([_node("group", "Buy-from Vendor Name: ACME Trading.")])
    assert extract.fields["vendor_name"] == "ACME Trading"


def test_numeric_inventory_accepts_a_decimal_comma() -> None:
    extract = collect([_node("group", "Inventory: 1,5")])
    checks = judge(extract, [FieldExpect("inventory", "1.5", numeric=True)])
    assert checks[0]["outcome"] == "pass"


def _walk(nodes: list[PageNode], *, truncated: bool = False, widget: bool = True) -> WalkResult:
    return WalkResult(nodes=nodes, truncated=truncated, widget_found=widget, raw_nodes=len(nodes))


def _item_context():
    context = _context()
    context.variables["item"]["value"][0]["displayName"] = (
        "Recessed, Downlight, 1x6W, 139Lm, 3000K, ON-OFF, IP20"
    )
    return context


def _read_actions() -> list[dict]:
    return [
        {
            "type": "cu_window_title",
            "company_marker": "(NEWMKS)",
            "expect_in_title": ["IT005662"],
        },
        {
            "type": "cu_read_page",
            "name": "item",
            "record_from": "item.value.0.number",
            "fields": [
                {"key": "item_no", "expected_from": "item.value.0.number"},
                {"key": "description", "expected_from": "item.value.0.displayName"},
                {"key": "inventory", "expected_from": "item.value.0.inventory", "numeric": True},
            ],
        },
    ]


def _reader_adapter(tmp_path, reader, *, window=BC_WINDOW):
    started: list = []
    desktop = Desktop([window], window)
    adapter = _adapter(
        _cu_settings(tmp_path, computer_use_model_egress="none"),
        FakeTransport(),
        window=window,
    )
    adapter._transport_factory = lambda _s: started.append(True) or FakeTransport()
    adapter._page_reader = reader
    adapter._window_reader = desktop.read
    adapter._window_lister = desktop.listed
    return adapter, started, desktop


@pytest.mark.asyncio
async def test_read_page_compares_api_values_without_starting_freefall(tmp_path) -> None:
    seen: list[int] = []

    def reader(hwnd: int) -> WalkResult:
        seen.append(hwnd)
        return _walk(
            [
                _node("group", "No.: IT005662."),
                _node(
                    "button",
                    "Description: Recessed, Downlight, 1x6W, 139Lm, 3000K, ON-OFF, IP20.",
                ),
                _node("group", "Inventory: 42."),
            ]
        )

    adapter, started, _desktop = _reader_adapter(tmp_path, reader)
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.success, result.error
    assert started == []
    assert seen == [BC_WINDOW.hwnd]
    assert result.screenshots == []
    assert result.output["page_tree"]["truncated"] is False


@pytest.mark.asyncio
async def test_read_page_wrong_company_does_not_walk(tmp_path) -> None:
    called: list[int] = []
    window = guard.WindowInfo("Items - Brave", "brave.exe", 7)
    adapter, started, _desktop = _reader_adapter(
        tmp_path, lambda hwnd: called.append(hwnd) or _walk([]), window=window
    )
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.output["blocked"] is True
    assert called == []
    assert started == []


@pytest.mark.asyncio
async def test_read_page_wrong_record_mismatches(tmp_path) -> None:
    adapter, _started, _desktop = _reader_adapter(
        tmp_path,
        lambda _hwnd: _walk([_node("group", "No.: IT000001."), _node("group", "Inventory: 42.")]),
    )
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.success is False
    assert result.error is not None and "record" in result.error


@pytest.mark.asyncio
async def test_read_page_missing_field_fails(tmp_path) -> None:
    adapter, _started, _desktop = _reader_adapter(
        tmp_path, lambda _hwnd: _walk([_node("group", "No.: IT005662.")])
    )
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.success is False
    assert result.error is not None and "missing" in result.error


@pytest.mark.asyncio
async def test_read_page_duplicate_values_fail(tmp_path) -> None:
    adapter, _started, _desktop = _reader_adapter(
        tmp_path,
        lambda _hwnd: _walk(
            [
                _node("group", "No.: IT005662."),
                _node("group", "Inventory: 0."),
                _node("text", "Inventory: 4."),
            ]
        ),
    )
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.success is False
    assert result.error is not None and "duplicate" in result.error


@pytest.mark.asyncio
async def test_read_page_truncated_tree_fails(tmp_path) -> None:
    adapter, _started, _desktop = _reader_adapter(
        tmp_path, lambda _hwnd: _walk(_item_page()[1:], truncated=True)
    )
    result = await adapter.execute(
        _step(_read_actions(), operation=OperationKind.VERIFY), _item_context()
    )
    assert result.success is False
    assert result.error is not None and "truncated" in result.error


def test_item_list_uia_scenario_is_read_only_and_does_not_start_a_model() -> None:
    scenario = ScenarioLoader().load_file(
        REPO / "scenarios" / "inventory" / "item_list_uia_vs_api.yaml"
    )
    policy = PolicyEngine(_settings())
    assert [s.adapter for s in scenario.steps] == [AdapterType.BC_API, AdapterType.COMPUTER_USE]
    for step in scenario.steps:
        assert policy.step_is_mutating(step.operation, step.params) is False
    actions = scenario.steps[1].params["actions"]
    assert {a["type"] for a in actions} <= CU_READONLY_ACTIONS
    assert {a["type"] for a in actions} <= {"cu_open_url", "cu_window_title", "cu_read_page"}
    assert all("url" not in a for a in actions)
    title = next(a for a in actions if a["type"] == "cu_window_title")
    assert title["company_marker"] == "(NEWMKS)"
    assert "Items" in title["expect_in_title"]
    read = next(a for a in actions if a["type"] == "cu_read_page")
    assert {f["key"] for f in read["fields"]} == {"item_no", "description", "inventory"}


@pytest.mark.asyncio
async def test_read_page_missing_widget_is_blocked(tmp_path) -> None:
    adapter, _started, _desktop = _reader_adapter(
        tmp_path, lambda _hwnd: _walk([], widget=False)
    )
    result = await adapter.execute(_step(_read_actions()), _item_context())
    assert result.output["blocked"] is True
    assert result.error is not None and "render widget" in result.error
