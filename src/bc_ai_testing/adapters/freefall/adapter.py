"""Read-only desktop observation of Business Central through Freefall MCP.

Engine id ``computer_use``. Off unless ENABLE_COMPUTER_USE=true.

What a step may do (``params.actions``):

    cu_observe          screenshot, saved only after the BC window is verified again
    cu_window_title     one browser window, by hwnd and title, then raised and re-read
    cu_open_url         open a sandbox BC page (view mode) built from pages.yaml
    cu_expect           yes/no question about the screen; field vs. expected value
    cu_identify_page    which page is in front (choice question)
    cu_expect_no_dialog no dialog, error or sign-in prompt in front
    cu_read_page        raw-view names from the browser render widget, compared
                        with API values in this process. No screenshot, no model.

Nothing here clicks, types or changes BC data. There is no acting action and
no switch to enable one. Freefall must be in ``dry-run`` or ``guide`` mode when
a step uses it; any other mode blocks that step. ``cu_read_page`` does not
start Freefall. Model questions (cu_expect, cu_identify_page,
cu_expect_no_dialog) send frames to Freefall's decider, so they are blocked
unless COMPUTER_USE_MODEL_EGRESS allows it.

A visual check is evidence on the UI layer only. It is never a business pass:
``verification_source`` is ``ui_visual``, so it cannot verify a write.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.adapters.freefall import guard, vision
from bc_ai_testing.adapters.freefall.client import (
    FreefallClient,
    FreefallError,
    FreefallTransport,
    FreefallUnavailable,
    Observation,
    StdioTransport,
    build_child_env,
)
from bc_ai_testing.adapters.freefall.page_tree import (
    FieldExpect,
    collect,
    failed,
    judge,
)
from bc_ai_testing.adapters.freefall.uia_walk import WalkError, WalkResult, walk_render_widget
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.policy_engine import READONLY_OPS
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType

# Every action this adapter runs. All read-only; policy_engine lists the same set
# (a unit test keeps them equal).
CU_READONLY_ACTIONS = frozenset(
    {
        "cu_observe",
        "cu_window_title",
        "cu_open_url",
        "cu_expect",
        "cu_identify_page",
        "cu_expect_no_dialog",
        "cu_read_value",
        "cu_read_page",
    }
)
_VISION_ACTIONS = frozenset({"cu_read_value"})
_MODEL_ACTIONS = frozenset({"cu_expect", "cu_identify_page", "cu_expect_no_dialog"})
# These never start Freefall and never capture a frame.
_LOCAL_ACTIONS = frozenset({"cu_open_url", "cu_window_title", "cu_read_page"})
_MAX_WAIT_MS = 30_000
_MAX_JPEG_BYTES = 10 * 1024 * 1024

TransportFactory = Callable[[Settings], FreefallTransport]
VisionFactory = Callable[[Settings], vision.LocalVisionClient]
WindowReader = Callable[[], "guard.WindowInfo | None"]
WindowLister = Callable[[], "list[guard.WindowInfo]"]
WindowRaiser = Callable[[int], bool]
UrlLauncher = Callable[[str], "Awaitable[None] | None"]
PageReader = Callable[[int], WalkResult]


def default_transport(settings: Settings) -> FreefallTransport:
    env = build_child_env(
        settings.freefall_env_passthrough,
        allow_cloud_keys=settings.computer_use_model_egress == "cloud",
    )
    return StdioTransport(settings.freefall_mcp_command, settings.freefall_mcp_args, env)


def default_vision(settings: Settings) -> vision.LocalVisionClient:
    return vision.LocalVisionClient(
        settings.computer_use_vision_endpoint,
        settings.computer_use_vision_model,
        timeout_s=settings.computer_use_vision_timeout_s,
    )


def default_lister() -> list[guard.WindowInfo]:
    """Visible top-level windows via EnumWindows. Filtering happens in guard.select_bc_window."""
    return guard.list_visible_windows()


def default_raiser(hwnd: int) -> bool:
    """Ask Windows to raise this hwnd. The bool is not treated as success."""
    return guard.bring_to_front(guard.WindowInfo("", "", int(hwnd)))


def default_launcher(url: str) -> None:
    """Open the URL in the default browser (Windows). Never called by unit tests."""
    startfile = getattr(os, "startfile", None)
    if startfile is None:
        raise guard.Blocked("opening a browser is only supported on Windows")
    startfile(url)


class _Mismatch(Exception):
    pass


class _Failed(Exception):
    pass


class _Unknown(Exception):
    pass


@dataclass(frozen=True)
class _VerifiedWindow:
    """The hwnd selected by title, plus the title parts that must still be there."""

    target: guard.WindowInfo
    marker: str
    expect: list[str]


class FreefallAdapter(BaseAdapter):
    adapter_type = AdapterType.COMPUTER_USE

    def __init__(
        self,
        settings: Settings | None = None,
        safety_gate: SafetyGate | None = None,
        *,
        transport_factory: TransportFactory | None = None,
        window_reader: WindowReader | None = None,
        window_lister: WindowLister | None = None,
        window_raiser: WindowRaiser | None = None,
        url_launcher: UrlLauncher | None = None,
        vision_factory: VisionFactory | None = None,
        page_reader: PageReader | None = None,
    ) -> None:
        super().__init__(safety_gate=safety_gate)
        self._settings = settings or get_settings()
        self._transport_factory = transport_factory or default_transport
        self._window_reader = window_reader or guard.read_foreground_window
        self._window_lister = window_lister or default_lister
        self._window_raiser = window_raiser or default_raiser
        self._url_launcher = url_launcher or default_launcher
        self._vision_factory = vision_factory or default_vision
        self._page_reader = page_reader or walk_render_widget
        self._vision: vision.LocalVisionClient | None = None
        self._verified: _VerifiedWindow | None = None

    # ------------------------------------------------------------------ entry
    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        s = self._settings
        output: dict[str, Any] = {
            "engine": "freefall",
            "layer": "ui",
            "verification_source": "ui_visual",
            "model_egress": s.computer_use_model_egress,
            "action_results": [],
            "ui_checks": [],
            "evidence": [],
        }
        screenshots: list[str] = []
        started = time.perf_counter()

        params = self.resolve_params(step, context)
        try:
            actions = self._validate(step, params)
        except guard.Blocked as exc:
            return self._blocked(output, screenshots, str(exc))

        kinds = [str(action.get("type", "")).lower() for action in actions]
        if kinds and all(kind in _LOCAL_ACTIONS for kind in kinds):
            return await self._run_local(step, context, actions, output, screenshots, started)

        try:
            transport = self._transport_factory(s)
        except FreefallError as exc:
            return self._blocked(output, screenshots, str(exc))

        client = FreefallClient(transport, timeout_s=s.computer_use_call_timeout_s)
        try:
            return await self._run(client, step, context, actions, output, screenshots, started)
        finally:
            await client.aclose()

    async def _run_local(
        self,
        step: TestPlanStep,
        context: AdapterContext,
        actions: list[dict[str, Any]],
        output: dict[str, Any],
        screenshots: list[str],
        started: float,
    ) -> AdapterResult:
        """Window, URL and raw-view reads. Freefall is not started and no frame is taken."""
        self._verified = None
        try:
            for index, action in enumerate(actions, 1):
                await self._run_action(None, step, context, action, index, output, screenshots)
        except guard.Blocked as exc:
            return self._blocked(output, screenshots, str(exc))
        except _Mismatch as exc:
            return self._finish_local(
                output, screenshots, started, error=f"UI/API mismatch: {exc}"
            )
        except (_Failed, WalkError, ValueError, TimeoutError) as exc:
            return self._finish_local(output, screenshots, started, error=str(exc))
        context.last_output = output
        return self._finish_local(output, screenshots, started, error=None)

    async def _run(
        self,
        client: FreefallClient,
        step: TestPlanStep,
        context: AdapterContext,
        actions: list[dict[str, Any]],
        output: dict[str, Any],
        screenshots: list[str],
        started: float,
    ) -> AdapterResult:
        try:
            self._vision = None
            self._verified = None
            if any(str(a.get("type", "")).lower() in _VISION_ACTIONS for a in actions):
                self._vision = self._vision_factory(self._settings)
                verified = await self._vision.verify()
                output["vision"] = verified.as_dict()
            for index, action in enumerate(actions, 1):
                await self._run_action(client, step, context, action, index, output, screenshots)
            if self._verified is not None:
                # Mode can change after the evidence frame. Re-check the same hwnd
                # and discard the frame when one was already saved.
                await self._observe_verified(client, step.id, None, output, screenshots)
        except FreefallUnavailable as exc:
            return self._blocked(output, screenshots, str(exc), client)
        except guard.Blocked as exc:
            await self._failure_evidence(client, step.id, output, screenshots)
            return self._blocked(output, screenshots, str(exc), client)
        except _Mismatch as exc:
            await self._failure_evidence(client, step.id, output, screenshots)
            return self._finish(
                output, screenshots, client, started, error=f"UI/API mismatch: {exc}"
            )
        except _Unknown as exc:
            await self._failure_evidence(client, step.id, output, screenshots)
            output["ambiguous"] = True
            return self._finish(
                output, screenshots, client, started, error=f"UI check inconclusive: {exc}"
            )
        except (_Failed, FreefallError, ValueError, TimeoutError) as exc:
            await self._failure_evidence(client, step.id, output, screenshots)
            return self._finish(output, screenshots, client, started, error=str(exc))
        except PermissionError as exc:
            return self._blocked(output, screenshots, str(exc), client)

        context.last_output = output
        return self._finish(output, screenshots, client, started, error=None)

    def _confirm(self) -> _VerifiedWindow:
        verified = self._verified
        if verified is None:
            raise guard.Blocked(
                "screenshot refused: the Business Central window has not been verified"
            )
        guard.confirm_foreground(
            self._window_reader(), verified.target, verified.marker, verified.expect
        )
        return verified

    async def _observe_verified(
        self,
        client: FreefallClient,
        step_id: str,
        tag: str | None,
        output: dict[str, Any],
        screenshots: list[str],
    ) -> Observation:
        """Capture only while the verified hwnd is still the foreground window.

        The hwnd and title are read before the screenshot and again before it is
        saved. A change either time blocks the step and the frame is not written.
        """
        self._confirm()
        obs = await client.observe()
        try:
            self._confirm()
        except guard.Blocked as exc:
            raise guard.Blocked(
                "the foreground window changed before the screenshot was saved"
            ) from exc
        self._require_non_acting(obs)
        if tag is not None or not screenshots:
            self._keep(obs, step_id, tag or "verified", output, screenshots)
        return obs

    # ------------------------------------------------------------------ validation
    def _validate(self, step: TestPlanStep, params: dict[str, Any]) -> list[dict[str, Any]]:
        if not self._settings.enable_computer_use:
            raise guard.Blocked("computer_use is disabled (ENABLE_COMPUTER_USE is false)")
        if step.operation not in READONLY_OPS:
            raise guard.Blocked(
                f"computer_use is read-only; operation '{step.operation.value}' would act on "
                "the desktop and desktop write operations are not enabled"
            )
        actions = params.get("actions")
        if not isinstance(actions, list) or not actions:
            raise guard.Blocked("computer_use step needs a non-empty 'actions' list")
        for index, action in enumerate(actions):
            if not isinstance(action, dict):
                raise guard.Blocked(f"action[{index}] must be an object")
            kind = str(action.get("type", "")).lower()
            if kind not in CU_READONLY_ACTIONS:
                raise guard.Blocked(
                    f"action[{index}] type {kind!r} is not a read-only computer_use action; "
                    "desktop write operations are not enabled"
                )
            if kind in _MODEL_ACTIONS:
                guard.require_model_egress(self._settings)
            if kind in _VISION_ACTIONS and not (
                self._settings.computer_use_vision_endpoint
                and self._settings.computer_use_vision_model
            ):
                raise guard.Blocked(
                    f"{kind} needs a verified local vision model: set "
                    "COMPUTER_USE_VISION_ENDPOINT and COMPUTER_USE_VISION_MODEL"
                )
            if kind == "cu_open_url" and ("url" in action or "base_url" in action):
                raise guard.Blocked("cu_open_url takes 'page' and 'filters'; raw URLs are refused")
        return actions

    @staticmethod
    def _require_non_acting(obs: Observation) -> None:
        if obs.acting_mode:
            raise guard.Blocked(
                f"Freefall is in '{obs.mode}' mode; read-only steps need 'dry-run' or 'guide'"
            )

    # ------------------------------------------------------------------ actions
    async def _run_action(
        self,
        client: FreefallClient | None,
        step: TestPlanStep,
        context: AdapterContext,
        action: dict[str, Any],
        index: int,
        output: dict[str, Any],
        screenshots: list[str],
    ) -> None:
        s = self._settings
        kind = str(action.get("type", "")).lower()
        name = str(action.get("name") or f"{kind}_{index}")
        result: dict[str, Any] = {"type": kind, "name": name}
        output["action_results"].append(result)

        if kind == "cu_read_page":
            self._read_page(context, action, name, result, output)
            return

        if client is None and kind not in ("cu_window_title", "cu_open_url"):
            raise guard.Blocked(f"{kind} needs Freefall, and this step does not start it")

        if kind == "cu_observe":
            kept = await self._observe_verified(
                client, step.id, f"{index:02d}_{name}", output, screenshots
            )
            result["evidence"] = output["evidence"][-1]
            result["outcome"] = "ok"
            result["seq"] = kept.seq
            return

        if kind == "cu_window_title":
            # Choose the one browser window whose title has the company and the
            # record, ask Windows to raise that hwnd, then read the foreground
            # hwnd again. SetForegroundWindow's return value is ignored.
            marker = str(action.get("company_marker") or "")
            expect = [str(t) for t in action.get("expect_in_title") or []]
            focus = bool(action.get("bring_to_front", False))
            wait_ms = min(max(int(action.get("wait_ms", 0)), 0), _MAX_WAIT_MS)
            deadline = time.monotonic() + wait_ms / 1000
            focus_attempts = 0
            while True:
                target: guard.WindowInfo | None = None
                try:
                    target = guard.select_bc_window(self._window_lister(), marker, expect)
                    if focus and focus_attempts < 3:
                        focus_attempts += 1
                        self._window_raiser(int(target.hwnd))
                    foreground = guard.confirm_foreground(
                        self._window_reader(), target, marker, expect
                    )
                    break
                except guard.Blocked as exc:
                    if not exc.retryable or time.monotonic() >= deadline:
                        result["focus_attempts"] = focus_attempts
                        raise
                    await asyncio.sleep(0.5)
            if target is None:
                raise guard.Blocked("the Business Central window could not be verified")
            self._verified = _VerifiedWindow(target, marker, expect)
            result.update(
                outcome="ok",
                title=foreground.title,
                hwnd=int(foreground.hwnd),
                focus_attempts=focus_attempts,
            )
            return

        if kind == "cu_open_url":
            filters = action.get("filters")
            if filters is not None and not isinstance(filters, dict):
                raise guard.Blocked("cu_open_url 'filters' must be a mapping")
            url = guard.sandbox_page_url(s, action.get("page", ""), filters)
            launched = self._url_launcher(url)
            if asyncio.iscoroutine(launched):
                await launched
            wait_ms = min(max(int(action.get("wait_ms", 5000)), 0), _MAX_WAIT_MS)
            if wait_ms:
                await asyncio.sleep(wait_ms / 1000)
            result.update(outcome="ok", page=str(action.get("page")), filters=filters or {})
            return

        if kind == "cu_expect_no_dialog":
            await self._observe_verified(client, step.id, None, output, screenshots)
            (answer,) = await client.decide([guard.free_question(name, guard.DIALOG_QUESTION)])
            probability = answer.get("probability")
            verdict = guard.judge(probability, s.computer_use_pass_at, s.computer_use_fail_at)
            result.update(probability=probability, backend=answer.get("backend"))
            if verdict != "fail":
                result["outcome"] = "blocked"
                raise guard.Blocked(
                    "a dialog or prompt may be in front of Business Central "
                    f"(probability {probability}); stopping"
                )
            result["outcome"] = "ok"
            return

        if kind == "cu_identify_page":
            options = [str(o) for o in action.get("options") or []]
            expected = str(action.get("expected") or "")
            if expected not in options:
                raise ValueError("cu_identify_page 'expected' must be one of 'options'")
            await self._observe_verified(client, step.id, None, output, screenshots)
            (answer,) = await client.decide([guard.page_question(name, options)])
            confidence = guard.choice_confidence(answer, expected)
            check = {
                "name": name,
                "kind": "page",
                "expected": expected,
                "actual": answer.get("choice"),
                "confidence": confidence,
                "derived_from_api": False,
                "backend": answer.get("backend"),
            }
            if answer.get("choice") != expected:
                check["outcome"] = "fail"
            else:
                check["outcome"] = guard.judge(confidence, s.computer_use_pass_at, 0.0)
                if check["outcome"] == "fail":
                    check["outcome"] = "unknown"
            output["ui_checks"].append(check)
            result["outcome"] = check["outcome"]
            if check["outcome"] == "fail":
                raise _Failed(
                    f"{name}: page shown is {answer.get('choice')!r}, expected {expected!r}"
                )
            if check["outcome"] == "unknown":
                raise _Unknown(f"{name}: page {expected!r} with confidence {confidence}")
            return

        if kind == "cu_expect":
            derived = "expected_from" in action
            if derived:
                expected = guard.resolve_path(context.variables, str(action["expected_from"]))
            else:
                expected = action.get("expected")
            if action.get("question"):
                if derived:
                    raise ValueError("cu_expect: use 'field' with 'expected_from', not 'question'")
                decision = guard.free_question(name, str(action["question"]))
            else:
                if not action.get("field") or expected is None:
                    raise ValueError("cu_expect needs 'field' and 'expected' or 'expected_from'")
                decision = guard.field_question(name, str(action["field"]), expected)
            await self._observe_verified(client, step.id, None, output, screenshots)
            (answer,) = await client.decide([decision])
            probability = answer.get("probability")
            outcome = guard.judge(probability, s.computer_use_pass_at, s.computer_use_fail_at)
            if outcome == "fail" and derived:
                outcome = "mismatch"
            check = {
                "name": name,
                "kind": "value",
                "field": action.get("field"),
                "expected": expected if derived or not action.get("question") else None,
                "expected_from": action.get("expected_from"),
                "probability": probability,
                "derived_from_api": derived,
                "backend": answer.get("backend"),
                "outcome": outcome,
            }
            output["ui_checks"].append(check)
            result["outcome"] = outcome
            if outcome == "mismatch":
                raise _Mismatch(
                    f"{name}: field {action.get('field')!r} does not show the API value "
                    f"{guard.display_value(expected)!r} (probability {probability})"
                )
            if outcome == "fail":
                raise _Failed(f"{name}: the screen does not match (probability {probability})")
            if outcome == "unknown":
                raise _Unknown(f"{name}: probability {probability} is between the thresholds")
            return

        if kind == "cu_read_value":
            await self._read_value(
                client, step, context, action, index, name, result, output, screenshots
            )
            return

        raise guard.Blocked(f"unsupported action {kind!r}")  # unreachable after _validate

    def _read_page(
        self,
        context: AdapterContext,
        action: dict[str, Any],
        name: str,
        result: dict[str, Any],
        output: dict[str, Any],
    ) -> None:
        """Read render-widget names and compare them with API values. No frame is taken."""
        if self._verified is None:
            raise guard.Blocked(
                "page read refused: the Business Central window has not been verified"
            )
        verified = self._confirm()
        if action.get("record_from"):
            record = str(guard.resolve_path(context.variables, str(action["record_from"])))
        elif action.get("record") is not None:
            record = str(action["record"])
        else:
            record = None
        specs = action.get("fields") or []
        if not isinstance(specs, list) or (not specs and record is None):
            raise ValueError("cu_read_page needs 'fields' or a record")
        expects: list[FieldExpect] = []
        for index, spec in enumerate(specs):
            if not isinstance(spec, dict) or "key" not in spec or "expected_from" not in spec:
                raise ValueError(f"cu_read_page fields[{index}] needs 'key' and 'expected_from'")
            expects.append(
                FieldExpect(
                    key=str(spec["key"]),
                    expected=guard.resolve_path(context.variables, str(spec["expected_from"])),
                    numeric=bool(spec.get("numeric")),
                )
            )
        hwnd = int(verified.target.hwnd)
        try:
            walk = self._page_reader(hwnd, prefer=record)
        except TypeError:
            walk = self._page_reader(hwnd)
        if not walk.widget_found:
            raise guard.Blocked(
                "the browser render widget was not found, so the page content was not read"
            )
        extract = collect(walk.nodes, truncated=walk.truncated)
        checks = judge(extract, expects, record=record)
        for check in checks:
            check["reader"] = "uia_raw"
        output["ui_checks"].extend(checks)
        output["page_tree"] = {
            "useful_count": extract.useful_count,
            "kept": len(extract.elements),
            "limited": extract.limited,
            "truncated": extract.truncated,
            "raw_nodes": walk.raw_nodes,
        }
        bad = failed(checks)
        result["outcome"] = "pass" if not bad else bad[0]["outcome"]
        result["fields"] = {
            key: extract.fields.get(key) for key in {c["field"] for c in checks if "field" in c}
        }
        if not bad:
            return
        summary = ", ".join(
            f"{c.get('field') or c.get('name')} {c.get('reason') or c['outcome']}" for c in bad
        )
        if any(c["outcome"] == "mismatch" for c in bad):
            raise _Mismatch(f"{name}: {summary}")
        raise _Failed(f"{name}: {summary}")

    async def _read_value(
        self,
        client: FreefallClient,
        step: TestPlanStep,
        context: AdapterContext,
        action: dict[str, Any],
        index: int,
        name: str,
        result: dict[str, Any],
        output: dict[str, Any],
        screenshots: list[str],
    ) -> None:
        """Read one field off a fresh frame with the verified local model, then compare
        with the API value in code. The model never sees the expected value."""
        field = str(action.get("field") or "")
        path = action.get("expected_from")
        if not field or not path:
            raise ValueError("cu_read_value needs 'field' and 'expected_from'")
        expected_raw = guard.resolve_path(context.variables, str(path))
        expected = vision.as_decimal(expected_raw)
        if expected is None:
            raise ValueError(f"cu_read_value: API value at {path!r} is not a number")
        tolerance = vision.as_decimal(action.get("tolerance", 0))
        if tolerance is None or tolerance < 0:
            raise ValueError("cu_read_value 'tolerance' must be a number >= 0")
        separator = str(action.get("decimal_separator", "."))
        if self._vision is None:
            raise guard.Blocked("local vision endpoint not verified")

        obs = await self._observe_verified(
            client, step.id, f"{index:02d}_{name}", output, screenshots
        )
        evidence = output["evidence"][-1]
        extraction = await self._vision.extract(base64.b64decode(obs.jpeg_b64), field)
        parsed = vision.parse_bc_number(extraction.value_text, separator)
        check: dict[str, Any] = {
            "name": name,
            "kind": "value_read",
            "field": field,
            "expected_from": path,
            "expected": str(expected),
            "extracted_text": extraction.value_text,
            "parsed": None if parsed is None else str(parsed),
            "label_visible": extraction.label_visible,
            "value_readable": extraction.value_readable,
            "dialog_visible": extraction.dialog_visible,
            "tolerance": str(tolerance),
            "derived_from_api": True,
            "decided_by": "framework",
            "extractor": self._vision.model,
            "evidence_sha256": evidence["sha256"],
        }
        output["ui_checks"].append(check)
        if extraction.dialog_visible:
            check["outcome"] = result["outcome"] = "blocked"
            raise guard.Blocked("the local model reports a dialog or prompt over the page")
        if not extraction.label_visible or not extraction.value_readable or parsed is None:
            check["outcome"] = result["outcome"] = "unknown"
            raise _Unknown(f"{name}: field {field!r} could not be read from the screen")
        difference = abs(parsed - expected)
        check["difference"] = str(difference)
        check["outcome"] = result["outcome"] = "pass" if difference <= tolerance else "mismatch"
        if check["outcome"] == "mismatch":
            raise _Mismatch(f"{name}: field {field!r} on screen differs from the API value")

    # ------------------------------------------------------------------ evidence
    def _keep(
        self,
        obs: Observation,
        step_id: str,
        tag: str,
        output: dict[str, Any],
        screenshots: list[str],
    ) -> dict[str, Any]:
        """Save the frame locally. Evidence never leaves the machine from here."""
        if obs.mime_type != "image/jpeg":
            raise FreefallError(f"unexpected frame type {obs.mime_type!r}")
        try:
            data = base64.b64decode(obs.jpeg_b64, validate=True)
        except (ValueError, TypeError) as exc:
            raise FreefallError("frame is not valid base64") from exc
        if len(data) > _MAX_JPEG_BYTES or not data.startswith(b"\xff\xd8"):
            raise FreefallError("frame is not a JPEG of a sane size")
        folder = Path(self._settings.data_dir) / "screenshots" / "freefall"
        folder.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in f"{step_id}_{tag}")
        path = folder / f"{safe}.jpg"
        path.write_bytes(data)
        record = {
            "path": str(path),
            "sha256": hashlib.sha256(data).hexdigest(),
            "seq": obs.seq,
            "label": obs.label,
            "mode": obs.mode,
        }
        output["evidence"].append(record)
        screenshots.append(str(path))
        return record

    async def _failure_evidence(
        self, client: FreefallClient, step_id: str, output: dict[str, Any], screenshots: list[str]
    ) -> None:
        # Only when the verified BC window is still in front. A Cursor (or any
        # other) frame is not saved and is not reported as BC evidence.
        if self._verified is None:
            return
        with contextlib.suppress(Exception):  # best effort; the first error is reported
            await self._observe_verified(client, step_id, "FAILED", output, screenshots)

    # ------------------------------------------------------------------ results
    def _blocked(
        self,
        output: dict[str, Any],
        screenshots: list[str],
        error: str,
        client: FreefallClient | None = None,
    ) -> AdapterResult:
        output["blocked"] = True
        if client is not None:
            output["tool_calls"] = list(client.calls)
        return AdapterResult(
            success=False, output=output, error=f"BLOCKED: {error}", screenshots=screenshots
        )

    @staticmethod
    def _finish(
        output: dict[str, Any],
        screenshots: list[str],
        client: FreefallClient,
        started: float,
        *,
        error: str | None,
    ) -> AdapterResult:
        output["tool_calls"] = list(client.calls)
        elapsed = max(0, int((time.perf_counter() - started) * 1000))
        return AdapterResult(
            success=error is None,
            output=output,
            error=error,
            screenshots=screenshots,
            phase_timings_ms={"freefall_ms": elapsed},
        )

    @staticmethod
    def _finish_local(
        output: dict[str, Any],
        screenshots: list[str],
        started: float,
        *,
        error: str | None,
    ) -> AdapterResult:
        elapsed = max(0, int((time.perf_counter() - started) * 1000))
        output["tool_calls"] = []
        return AdapterResult(
            success=error is None,
            output=output,
            error=error,
            screenshots=screenshots,
            phase_timings_ms={"uia_ms": elapsed},
        )
