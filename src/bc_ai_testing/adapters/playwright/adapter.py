"""Playwright-based UI automation against the BC web client."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from bc_ai_testing.adapters.base import (
    AdapterContext,
    AdapterResult,
    BaseAdapter,
    ExecutionDisposition,
)
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.blocked_scenarios import BLOCKED_SCENARIO_IDS, BLOCKED_SCENARIO_REASON
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.core.write_permit import current_mutating_permit, require_write_permit
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType

# BC is cramped at 1280x720 (FactBox hides columns); this size matches a laptop screen.
VIEWPORT = {"width": 1440, "height": 900}


class PlaywrightAdapter(BaseAdapter):
    adapter_type = AdapterType.PLAYWRIGHT

    def __init__(
        self,
        settings: Settings | None = None,
        safety_gate: SafetyGate | None = None,
    ) -> None:
        super().__init__(safety_gate=safety_gate)
        self._settings = settings or get_settings()

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        if step.scenario_id in BLOCKED_SCENARIO_IDS:
            return AdapterResult(
                success=False,
                output={"executed": False, "execution": ExecutionDisposition.NOT_RUN.value},
                error=BLOCKED_SCENARIO_REASON,
                disposition=ExecutionDisposition.NOT_RUN,
            )
        params = self.resolve_params(step, context)
        url = str(params.get("url") or self._settings.bc_web_client_url)
        if not url:
            return AdapterResult(
                success=False,
                error="Playwright step requires 'url' param or BC_WEB_CLIENT_URL",
            )

        actions = params.get("actions") or []
        if not isinstance(actions, list):
            return AdapterResult(success=False, error="'actions' must be a list")

        from bc_ai_testing.bc_ui.actions import BC_ACTIONS, posting_actions

        uses_bc = any(
            isinstance(a, dict) and str(a.get("type", "")).lower() in BC_ACTIONS for a in actions
        )
        posts = posting_actions(actions)
        if posts and not self._settings.test_allow_posting:
            return AdapterResult(
                success=False,
                error=(
                    f"step posts in BC ({', '.join(posts)}) but TEST_ALLOW_POSTING is false; "
                    "a person must enable posting for this run"
                ),
            )

        intent = self._build_intent(step, context, params, playwright_page_url=url)
        # Fail closed on missing gate before optional Playwright import (P0.3)
        if PolicyEngine(self._settings).step_is_mutating(step.operation, params):
            try:
                self._require_gate()
            except PermissionError as exc:
                return AdapterResult(success=False, error=str(exc))

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return AdapterResult(
                success=False,
                error=(
                    "playwright is not installed. "
                    "Install with: pip install 'bc-ai-testing[playwright]' "
                    "&& playwright install chromium"
                ),
            )

        screenshots: list[str] = []
        phase_timings_ms: dict[str, int] = {}
        screenshot_dir = self._settings.data_dir / "screenshots"
        screenshot_dir.mkdir(parents=True, exist_ok=True)

        def _elapsed_ms(started: float) -> int:
            return max(0, int((time.perf_counter() - started) * 1000))

        try:
            async with self._write_session(intent):
                async with async_playwright() as p:
                    # Phase 0 keeps one Chromium per step. Do not reuse a context here.
                    started = time.perf_counter()
                    browser = await p.chromium.launch(
                        headless=self._settings.bc_playwright_headless
                    )
                    phase_timings_ms["browser_launch_ms"] = _elapsed_ms(started)
                    started = time.perf_counter()
                    page_kwargs: dict[str, Any] = {"viewport": dict(VIEWPORT)}
                    bc_page: Any = None
                    if uses_bc:
                        from bc_ai_testing.bc_ui.auth import usable_state

                        state = usable_state(self._settings)
                        if state is not None:
                            # Cookies from `bc-ai-testing ui login`, keyed to this
                            # tenant/environment/company only.
                            page_kwargs["storage_state"] = str(state)
                    page = await browser.new_page(**page_kwargs)
                    if uses_bc:
                        from bc_ai_testing.bc_ui.client import BCPage

                        await BCPage.install(page)
                        bc_page = BCPage(
                            page,
                            str(params.get("base_url") or self._settings.bc_web_client_url or url),
                        )
                    phase_timings_ms["new_page_ms"] = _elapsed_ms(started)
                    started = time.perf_counter()
                    await page.goto(url, wait_until="domcontentloaded")
                    phase_timings_ms["goto_ms"] = _elapsed_ms(started)

                    live_url = page.url
                    mutating = PolicyEngine(self._settings).step_is_mutating(
                        step.operation, params
                    )
                    if mutating:
                        self._require_gate().revalidate_playwright_company(live_url)
                        binding = current_mutating_permit()
                        if binding is None:
                            raise PermissionError(
                                "Playwright mutation requires an active write permit"
                            )
                        require_write_permit(
                            adapter=AdapterType.PLAYWRIGHT.value,
                            operation_fingerprint=binding.operation_fingerprint,
                            tenant_id=self._settings.bc_tenant_id,
                            environment_id=self._settings.bc_environment_id,
                            company_id=self._settings.bc_company_id,
                        )

                    observed: dict[str, Any] = {"url": url, "action_results": []}
                    saved: dict[str, Any] = {}
                    actions_ms = 0
                    screenshot_ms = 0
                    for index, action in enumerate(actions):
                        if not isinstance(action, dict):
                            raise ValueError(f"action[{index}] must be an object")
                        kind = str(action.get("type", "")).lower()
                        if kind in BC_ACTIONS:
                            result = await self._run_bc_action(
                                bc_page, action, screenshot_dir, step.id, index, saved
                            )
                            if result.get("screenshot"):
                                screenshots.append(result["screenshot"])
                            if not result.get("ok"):
                                observed["action_results"].append(result)
                                observed["saved"] = saved
                                raise AssertionError(
                                    f"action[{index}] {kind}: {result.get('error')}"
                                )
                            observed["action_results"].append(result)
                            actions_ms += int(result.get("duration_ms") or 0)
                            continue
                        result = await self._run_action(
                            page, action, screenshot_dir, step.id, index
                        )
                        observed["action_results"].append(result)
                        action_ms = int(result.get("duration_ms") or 0)
                        actions_ms += action_ms
                        if str(action.get("type", "")).lower() == "screenshot":
                            screenshot_ms += action_ms
                        if result.get("screenshot"):
                            screenshots.append(result["screenshot"])
                    phase_timings_ms["actions_ms"] = actions_ms
                    phase_timings_ms["screenshot_ms"] = screenshot_ms

                    if saved:
                        observed["saved"] = saved
                    observed["final_url"] = page.url
                    started = time.perf_counter()
                    await browser.close()
                    phase_timings_ms["browser_close_ms"] = _elapsed_ms(started)
                    observed["phase_timings_ms"] = dict(phase_timings_ms)

                context.last_output = observed
                return AdapterResult(
                    success=True,
                    output=observed,
                    screenshots=screenshots,
                    phase_timings_ms=phase_timings_ms,
                )
        except PermissionError as exc:
            return AdapterResult(
                success=False,
                error=str(exc),
                screenshots=screenshots,
                phase_timings_ms=phase_timings_ms,
            )
        except Exception as exc:  # noqa: BLE001
            # Keep what ran before the failure: reports need expected vs actual.
            partial = locals().get("observed")
            return AdapterResult(
                success=False,
                error=str(exc),
                output=partial if isinstance(partial, dict) else {},
                screenshots=screenshots,
                phase_timings_ms=phase_timings_ms,
            )

    async def _run_bc_action(
        self,
        bc_page: Any,
        action: dict[str, Any],
        screenshot_dir: Path,
        step_id: str,
        index: int,
        saved: dict[str, Any],
    ) -> dict[str, Any]:
        """Run one bc_* action. Never raises: failures come back as ok=False with a screenshot."""
        from bc_ai_testing.bc_ui.actions import run_bc_action

        started = time.perf_counter()
        try:
            result = await run_bc_action(
                bc_page, action, screenshot_dir=screenshot_dir, step_id=step_id, index=index,
                saved=saved,
            )
            result["ok"] = True
        except Exception as exc:  # noqa: BLE001 - reported on the result
            result = {"type": str(action.get("type", "")).lower(), "ok": False, "error": str(exc)}
            if getattr(exc, "checks", None):
                result["checks"] = exc.checks
            try:
                shot = screenshot_dir / f"{step_id}_{index:02d}_FAILED.png"
                result["screenshot"] = await bc_page.screenshot(shot)
                result["page"] = await bc_page.info()
            except Exception:  # noqa: BLE001 - best effort evidence
                pass
        result["duration_ms"] = max(0, int((time.perf_counter() - started) * 1000))
        return result

    async def _run_action(
        self,
        page: Any,
        action: dict[str, Any],
        screenshot_dir: Path,
        step_id: str,
        index: int,
    ) -> dict[str, Any]:
        kind = str(action.get("type", "")).lower()
        selector = action.get("selector")
        value = action.get("value")
        result: dict[str, Any] = {"type": kind}
        started = time.perf_counter()
        try:
            if kind == "click":
                await page.click(str(selector))
            elif kind == "fill":
                await page.fill(str(selector), str(value))
            elif kind == "press":
                await page.press(str(selector), str(value))
            elif kind == "wait":
                await page.wait_for_timeout(min(max(int(value), 0), 10000))
            elif kind == "wait_for":
                await page.wait_for_selector(str(selector))
            elif kind == "navigate":
                await page.goto(str(value), wait_until="domcontentloaded")
            elif kind == "screenshot":
                safe_step = "".join(
                    char if char.isalnum() or char in "-_" else "_" for char in step_id
                )
                path = screenshot_dir / f"{safe_step}_{index}.png"
                await page.screenshot(path=str(path))
                result["screenshot"] = str(path)
            elif kind == "expect_text":
                content = await page.inner_text(str(selector))
                expected = str(value)
                result["actual"] = content
                if expected not in content:
                    raise AssertionError(
                        f"Expected text '{expected}' not found in '{content[:200]}'"
                    )
            else:
                raise ValueError(f"Unsupported playwright action type: {kind}")

            result["ok"] = True
            return result
        finally:
            result["duration_ms"] = max(0, int((time.perf_counter() - started) * 1000))
