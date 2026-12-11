"""Playwright-based UI automation against the BC web client.

Playwright is an optional dependency (``pip install bc-ai-testing[playwright]``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bc_ai_testing.adapters.base import AdapterContext, AdapterResult, BaseAdapter
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


class PlaywrightAdapter(BaseAdapter):
    adapter_type = AdapterType.PLAYWRIGHT

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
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

        screenshots: list[str] = []
        screenshot_dir = self._settings.data_dir / "screenshots"
        screenshot_dir.mkdir(parents=True, exist_ok=True)

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=self._settings.bc_playwright_headless)
                page = await browser.new_page()
                await page.goto(url, wait_until="domcontentloaded")

                observed: dict[str, Any] = {"url": url, "action_results": []}
                for index, action in enumerate(actions):
                    if not isinstance(action, dict):
                        raise ValueError(f"action[{index}] must be an object")
                    result = await self._run_action(page, action, screenshot_dir, step.id, index)
                    observed["action_results"].append(result)
                    if result.get("screenshot"):
                        screenshots.append(result["screenshot"])

                observed["final_url"] = page.url
                await browser.close()

            context.last_output = observed
            return AdapterResult(success=True, output=observed, screenshots=screenshots)
        except Exception as exc:  # noqa: BLE001
            return AdapterResult(success=False, error=str(exc), screenshots=screenshots)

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

        if kind == "click":
            await page.click(str(selector))
        elif kind == "fill":
            await page.fill(str(selector), str(value))
        elif kind == "press":
            await page.press(str(selector), str(value))
        elif kind == "wait_for":
            await page.wait_for_selector(str(selector))
        elif kind == "navigate":
            await page.goto(str(value), wait_until="domcontentloaded")
        elif kind == "screenshot":
            path = screenshot_dir / f"{step_id}_{index}.png"
            await page.screenshot(path=str(path))
            result["screenshot"] = str(path)
        elif kind == "expect_text":
            content = await page.inner_text(str(selector))
            expected = str(value)
            result["actual"] = content
            if expected not in content:
                raise AssertionError(f"Expected text '{expected}' not found in '{content[:200]}'")
        else:
            raise ValueError(f"Unsupported playwright action type: {kind}")

        result["ok"] = True
        return result
