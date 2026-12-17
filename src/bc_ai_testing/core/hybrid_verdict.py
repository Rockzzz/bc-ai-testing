"""Three-layer verdict for a run: desktop/web UI, BC API, AL tests.

Each layer is judged on its own. A layer that did not run is NOT RUN, never a
pass, and a UI pass is never a business pass. Labels:

    UI PASS, API PASS, AL TEST PASS   every step of that layer passed; for a
                                      computer_use step that means a value check
                                      on the screen passed
    UI CAPTURED (value not verified)  the right screen was opened and captured,
                                      but no screen value was compared
    UI/API MISMATCH                   a UI value check built from an API value failed
    BLOCKED                           a step was refused before it could run safely
    FAILED                            any other failure
    <LAYER> UNKNOWN / <LAYER> NOT RUN inconclusive, or declared but never ran
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Any

from bc_ai_testing.models.execution import StepResult, StepResultStatus
from bc_ai_testing.models.plan import TestPlanStep


class Layer(StrEnum):
    UI = "ui"
    API = "api"
    AL = "al"


class LayerVerdict(StrEnum):
    PASS = "pass"
    CAPTURED = "captured"
    MISMATCH = "mismatch"
    FAILED = "failed"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"
    NOT_RUN = "not_run"


LAYER_OF_ENGINE = {
    "computer_use": Layer.UI,
    "playwright": Layer.UI,
    "bc_api": Layer.API,
    "al_test": Layer.AL,
    "al_runner": Layer.AL,
    "test_toolkit": Layer.AL,
}

_PASS_LABEL = {Layer.UI: "UI PASS", Layer.API: "API PASS", Layer.AL: "AL TEST PASS"}
_NAME = {Layer.UI: "UI", Layer.API: "API", Layer.AL: "AL TEST"}
# Worst first: the layer verdict is the worst of its steps.
_SEVERITY = [
    LayerVerdict.BLOCKED,
    LayerVerdict.MISMATCH,
    LayerVerdict.FAILED,
    LayerVerdict.UNKNOWN,
    LayerVerdict.NOT_RUN,
    LayerVerdict.CAPTURED,
    LayerVerdict.PASS,
]
_VALUE_CHECK_KINDS = frozenset({"value", "value_read"})


def engine_of(step: TestPlanStep) -> str:
    engine = step.engine_id
    engines = step.params.get("engines") if isinstance(step.params, dict) else None
    if isinstance(engines, list) and len(engines) == 1 and isinstance(engines[0], str):
        engine = engines[0]
    return engine or step.adapter.value


def layer_of(step: TestPlanStep) -> Layer | None:
    return LAYER_OF_ENGINE.get(engine_of(step))


def _has_mismatch(output: dict[str, Any]) -> bool:
    checks = output.get("ui_checks") if isinstance(output, dict) else None
    return isinstance(checks, list) and any(
        isinstance(c, dict) and c.get("outcome") == "mismatch" and c.get("derived_from_api")
        for c in checks
    )


def _verified_a_value(output: dict[str, Any]) -> bool:
    checks = output.get("ui_checks") if isinstance(output, dict) else None
    return isinstance(checks, list) and any(
        isinstance(c, dict) and c.get("kind") in _VALUE_CHECK_KINDS and c.get("outcome") == "pass"
        for c in checks
    )


def step_verdict(result: StepResult | None, engine: str | None = None) -> LayerVerdict:
    if result is None:
        return LayerVerdict.NOT_RUN
    status = result.status
    if status == StepResultStatus.PASSED:
        if engine == "computer_use" and not _verified_a_value(result.output):
            return LayerVerdict.CAPTURED
        return LayerVerdict.PASS
    if status == StepResultStatus.BLOCKED:
        return LayerVerdict.BLOCKED
    if status in {StepResultStatus.FAILED, StepResultStatus.ERROR}:
        return LayerVerdict.MISMATCH if _has_mismatch(result.output) else LayerVerdict.FAILED
    if status == StepResultStatus.UNKNOWN:
        return LayerVerdict.UNKNOWN
    return LayerVerdict.NOT_RUN


def _worst(verdicts: Iterable[LayerVerdict]) -> LayerVerdict:
    found = set(verdicts)
    for verdict in _SEVERITY:
        if verdict in found:
            return verdict
    return LayerVerdict.NOT_RUN


def hybrid_verdict(plan_steps: list[TestPlanStep], results: list[StepResult]) -> dict[str, Any]:
    by_id = {r.step_id: r for r in results}
    per_layer: dict[Layer, list[LayerVerdict]] = {}
    for step in plan_steps:
        layer = layer_of(step)
        if layer is None:
            continue
        per_layer.setdefault(layer, []).append(step_verdict(by_id.get(step.id), engine_of(step)))

    layers = {layer: _worst(verdicts) for layer, verdicts in per_layer.items()}
    labels: list[str] = []
    for layer in (Layer.UI, Layer.API, Layer.AL):
        verdict = layers.get(layer)
        if verdict is None:
            continue
        if verdict == LayerVerdict.PASS:
            labels.append(_PASS_LABEL[layer])
        elif verdict == LayerVerdict.MISMATCH:
            labels.append("UI/API MISMATCH")
        elif verdict == LayerVerdict.BLOCKED:
            labels.append("BLOCKED")
        elif verdict == LayerVerdict.FAILED:
            labels.append("FAILED")
        elif verdict == LayerVerdict.CAPTURED:
            labels.append("UI CAPTURED (value not verified)")
        elif verdict == LayerVerdict.UNKNOWN:
            labels.append(f"{_NAME[layer]} UNKNOWN")
        else:
            labels.append(f"{_NAME[layer]} NOT RUN")
    labels = list(dict.fromkeys(labels))

    overall = _worst(layers.values()) if layers else LayerVerdict.NOT_RUN
    return {
        "layers": {layer.value: verdict.value for layer, verdict in layers.items()},
        "labels": labels,
        "overall": overall.value,
        "all_declared_layers_passed": bool(layers)
        and all(v == LayerVerdict.PASS for v in layers.values()),
    }
