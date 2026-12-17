"""scripts/freefall_live_readonly.py: the offline parts (no Freefall, no BC)."""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _script():
    spec = importlib.util.spec_from_file_location(
        "freefall_live_readonly", REPO / "scripts" / "freefall_live_readonly.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report(tmp_path: Path, inventory, status="passed") -> Path:
    path = tmp_path / "run_x.json"
    run = {
        "step_results": [
            {
                "step_id": "read_item_api",
                "status": status,
                "output": {"value": [{"number": "IT1", "inventory": inventory}]},
            }
        ]
    }
    path.write_text(json.dumps({"run": run, "hybrid_verdict": {"labels": []}}), encoding="utf-8")
    path.with_suffix(".md").write_text("# Test Report\n", encoding="utf-8")
    return path


def _args(report: Path, evidence: Path, text: str, **extra) -> argparse.Namespace:
    base = dict(
        report=str(report),
        evidence=str(evidence),
        screen_text=text,
        read_by="claude",
        field="Inventory",
        api_step="read_item_api",
        path="value.0.inventory",
        decimal_separator=".",
        tolerance="0",
        note="",
    )
    base.update(extra)
    return argparse.Namespace(**base)


@pytest.mark.parametrize(
    "text, inventory, outcome",
    [("0", 0, "pass"), ("1,250.5", 1250.5, "pass"), ("3", 0, "mismatch"), ("?", 0, "unreadable")],
)
def test_compare_records_a_framework_decided_reading(tmp_path, text, inventory, outcome) -> None:
    evidence = tmp_path / "shot.jpg"
    evidence.write_bytes(b"\xff\xd8x")
    report = _report(tmp_path, inventory)
    _script().compare(_args(report, evidence, text))
    data = json.loads(report.read_text(encoding="utf-8"))
    reading = data["manual_readings"][0]
    assert reading["outcome"] == outcome and reading["decided_by"] == "framework"
    assert len(reading["evidence_sha256"]) == 64
    assert data["hybrid_verdict"]["recorded_readings"] == [reading["label"]]
    assert "Screen reading (claude)" in report.with_suffix(".md").read_text(encoding="utf-8")


def test_compare_refuses_without_a_passed_api_read_or_evidence(tmp_path) -> None:
    script = _script()
    evidence = tmp_path / "shot.jpg"
    evidence.write_bytes(b"x")
    with pytest.raises(SystemExit):
        script.compare(_args(_report(tmp_path, 0, status="failed"), evidence, "0"))
    with pytest.raises(SystemExit):
        script.compare(_args(_report(tmp_path, 0), tmp_path / "missing.jpg", "0"))


def test_plan_refuses_mutating_or_foreign_steps(tmp_path) -> None:
    from tests.unit.test_safety_p0 import _settings

    script = _script()
    plan = script.plan_from_scenario(
        REPO / "scenarios" / "inventory" / "item_visual_vs_api.yaml", _settings(), True
    )
    ui = plan.steps[1].params["actions"]
    assert {a["type"] for a in ui} <= script.OBSERVE_ONLY
    bad = tmp_path / "bad.yaml"
    bad.write_text(
        "id: x\nname: x\ndescription: x\narea: inventory\nsteps:\n"
        "  - id: w\n    name: w\n    adapter: bc_api\n    operation: update\n"
        "    params: {path: items}\n",
        encoding="utf-8",
    )
    with pytest.raises(SystemExit):
        script.plan_from_scenario(bad, _settings(), False)
