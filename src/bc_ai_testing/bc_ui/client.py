"""Playwright client for the BC web client.

Rules learned the hard way (see knowledge/bc-lessons.md):
  * Everything lives in an <iframe>; use ``frame`` (a FrameLocator), never page-level selectors.
  * Open records by URL (page ID + filter), not by searching.
  * Read through ``window.__bc`` (one JSON call) instead of screenshots or page text.
  * Change values with real input (click, type, Tab) so BC field validation runs.
  * After every change: wait until BC is idle, then read dialogs/errors before going on.
  * Targets are found by AL control name / column caption and marked by the helper,
    never by coordinates, so scrolling, zoom and window size do not matter.

``page`` is a Playwright async ``Page``. Playwright stays an optional dependency, so
this module does not import it.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bc_ai_testing.bc_ui.js import helpers_js
from bc_ai_testing.bc_ui.urls import page_url

TARGET = "[data-bc-target]"
DIALOG = "[role=dialog]:visible, [role=alertdialog]:visible"


class BCUIError(RuntimeError):
    """A BC UI step could not be done; message says what was on screen."""


# How a card field was found. These are different results, not four names for "missing".
FIELD_ABSENT = "absent"  # not on the page after collapsed FastTabs were opened, page idle
FIELD_COLLAPSED = "collapsed"  # absent until its FastTab was opened; the value is the one after
FIELD_NOT_LOADED = "not_loaded"  # page still busy; a null is not evidence the field is missing
FIELD_VISIBLE = "visible"  # on the page before any FastTab was opened
FIELD_HIDDEN = "hidden"  # in the page data with a value, but not displayed (Visible = false)


def classify_field(before: Any, after: Any, *, opened: bool, busy: bool) -> str:
    """Classify one field from the read before opening FastTabs and the read after.

    ``opened`` is true when at least one collapsed FastTab was opened between the two reads.
    A null is ``absent`` only when the page is idle and that open (or the lack of any
    collapsed tab) still left the field unrendered.
    """
    if before is None and busy:
        return FIELD_NOT_LOADED
    if before is None and opened and after is not None:
        return FIELD_COLLAPSED
    value = after if opened else before
    if value is None:
        return FIELD_ABSENT
    return FIELD_VISIBLE


class BCPage:
    def __init__(self, page: Any, base_url: str, *, timeout_ms: int = 30_000) -> None:
        self.page = page
        self.base_url = base_url
        self.timeout_ms = timeout_ms

    # ------------------------------------------------------------------ setup
    @staticmethod
    async def install(page_or_context: Any) -> None:
        """Inject bc_helpers.js into every document (survives navigations)."""
        await page_or_context.add_init_script(helpers_js())

    @property
    def frame(self) -> Any:
        return self.page.frame_locator("iframe").first

    async def _ensure_helpers(self) -> None:
        has = await self.page.evaluate("() => !!(window.__bc && window.__bc.version >= 2)")
        if not has:
            await self.page.evaluate(helpers_js())

    async def js(self, call: str, *args: Any) -> Any:
        """Run ``window.__bc.<call>(*args)`` in the top document and return its JSON value."""
        await self._ensure_helpers()
        payload = json.dumps(list(args))
        return await self.page.evaluate(f"(a) => window.__bc.{call}(...a)", json.loads(payload))

    # ------------------------------------------------------------------ waiting
    async def wait_idle(
        self, timeout_ms: int | None = None, settle_ms: int = 400
    ) -> dict[str, Any]:
        """Wait until the page is loaded and not busy. Returns ``__bc.page()``."""
        deadline = time.monotonic() + (timeout_ms or self.timeout_ms) / 1000
        info: dict[str, Any] = {}
        while time.monotonic() < deadline:
            try:
                info = await self.js("page")
            except Exception:  # noqa: BLE001 - document may be mid-navigation
                info = {}
            if info.get("ready") and not info.get("busy"):
                await asyncio.sleep(settle_ms / 1000)
                return dict(await self.js("page"))
            if info.get("dialogs"):
                return info
            await asyncio.sleep(0.3)
        raise BCUIError(f"BC page not ready after {timeout_ms or self.timeout_ms} ms: {info}")

    # ------------------------------------------------------------------ navigation
    async def open(
        self, page: int | str, filters: Mapping[str, object] | None = None
    ) -> dict[str, Any]:
        url = page_url(self.base_url, page, filters)
        await self.page.goto(url, wait_until="domcontentloaded")
        await self.wait_idle(timeout_ms=max(self.timeout_ms, 60_000))
        return await self._settle()

    async def _settle(self, timeout_ms: int = 15_000, interval_ms: int = 400) -> dict[str, Any]:
        """Wait until the record's values have arrived and stopped changing.

        On a second navigation BC shows the empty layout first ("ready"), and field values
        and grid rows arrive a moment later. Reading then gives blanks (bc-lessons 2026-12-17).
        """
        snapshot = (
            "() => { const f = __bc.allFields(); const g = __bc.grids();"
            " return JSON.stringify([Object.keys(f).length, Object.values(f).join('|'),"
            " g.map(x => x.caption + ':' + x.rows)]); }"
        )
        deadline = time.monotonic() + timeout_ms / 1000
        last = None
        while time.monotonic() < deadline:
            await self._ensure_helpers()
            current = await self.page.evaluate(snapshot)
            has_data = not current.startswith("[0,")
            if has_data and current == last:
                break
            last = current
            await asyncio.sleep(interval_ms / 1000)
        return dict(await self.js("page"))

    async def info(self) -> dict[str, Any]:
        return dict(await self.js("page"))

    # ------------------------------------------------------------------ reading
    async def read_grid(
        self,
        caption: str | None = None,
        cols: list[str] | None = None,
        where: Mapping[str, object] | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {"limit": limit}
        if cols:
            opts["cols"] = cols
        if where:
            opts["where"] = dict(where)
        result = dict(await self.js("grid", caption, opts))
        if "error" in result:
            raise BCUIError(f"{result['error']}; grids on page: {result.get('grids')}")
        return result

    async def read_fields(self, names: list[str]) -> dict[str, Any]:
        """Field values by caption.

        A collapsed FastTab (e.g. "Logistics & Key Dates") does not render its fields.
        A null is read again only after those tabs are opened, and only when the page is
        idle. ``field_states`` then says which of the four outcomes each field was:

        * ``absent`` — still unrendered after the open, page idle
        * ``collapsed`` — unrendered until its FastTab was opened
        * ``not_loaded`` — page busy, so a null is not "missing"
        * ``visible`` — already on the page

        A hide-check (``<absent>``) fails for ``visible`` and for ``collapsed``.
        """
        first = dict(await self.js("fields", names))
        busy = False
        opened = 0
        second = first
        if any(v is None for v in first.values()):
            info = await self.js("page")
            busy = bool(info.get("busy")) if isinstance(info, dict) else False
            # A busy page has not drawn the record yet. Opening tabs then would turn
            # "not loaded" into a false "absent".
            if not busy:
                opened = await self.expand_fasttabs()
                if opened:
                    second = dict(await self.js("fields", names))
        self.field_states = {
            name: classify_field(first.get(name), second.get(name), opened=bool(opened), busy=busy)
            for name in names
        }
        # A field can hold a value and still not be displayed: BC renders the fields of a
        # group with Visible = false, hidden (26KPO0473 Key Dates on a batch order). Open
        # "Show more" first, so an Importance = Additional field is not taken for hidden.
        if not busy and any(v is not None for v in second.values()):
            shown = dict(await self.js("fieldsShown", names))
            if any(
                second.get(n) is not None and shown.get(n) is False for n in names
            ) and await self.show_more():
                shown = dict(await self.js("fieldsShown", names))
            for n in names:
                if second.get(n) is not None and shown.get(n) is False:
                    self.field_states[n] = FIELD_HIDDEN
        return second

    async def show_more(self) -> int:
        """Click every visible "Show more" on the main page. Returns how many were clicked."""
        links = self.frame.locator(
            '[role=button]:text-is("Show more"), button:text-is("Show more")'
        )
        clicked = 0
        for i in range(await links.count()):
            link = links.nth(i)
            try:
                if await link.is_visible():
                    await link.click(timeout=5000)
                    clicked += 1
            except Exception:  # noqa: BLE001 - a link that will not open is left as it is
                continue
        if clicked:
            await self.wait_idle()
            await self._settle()
        return clicked

    async def fasttabs(self) -> list[dict[str, Any]]:
        """FastTab headers on the main page: [{caption, expanded, visible}].

        ``visible`` is false for a tab BC keeps in the page but hides (Visible = false),
        e.g. "ETR Revisions" on a batch order. Such a tab is not shown to the user.
        """
        return list(
            await self.frame.locator("body").evaluate(
                """() => [...document.querySelectorAll('span.caption-text')]
                    .filter(e => !e.closest('.ms-nav-layout-factbox-details-pane'))
                    .map(e => { const h = e.closest('[aria-expanded]');
                      return {caption: e.textContent.trim(),
                              expanded: h ? h.getAttribute('aria-expanded') === 'true' : null,
                              visible: e.getClientRects().length > 0}; })
                    .filter(t => t.caption)"""
            )
        )

    async def expand_fasttabs(self) -> int:
        """Open every collapsed FastTab on the main page. Returns how many were opened."""
        opened = 0
        for tab in await self.fasttabs():
            if tab["expanded"] is not False or tab.get("visible") is False:
                continue
            header = self.frame.locator("span.caption-text", has_text=tab["caption"]).first
            try:
                await header.click(timeout=8000)
                opened += 1
            except Exception:  # noqa: BLE001 - a tab that will not open stays collapsed
                continue
        if opened:
            await self.wait_idle()
            await self._settle()
        return opened

    async def dialogs(self) -> list[dict[str, Any]]:
        return list(await self.js("dialogs"))

    async def errors(self) -> list[str]:
        return list(await self.js("errors"))

    # ------------------------------------------------------------------ acting
    async def _button(self, name: str) -> Any:
        """First visible button / menu item / tab with this accessible name."""
        f = self.frame
        for role in ("button", "menuitem", "tab"):
            loc = f.get_by_role(role, name=name, exact=True).filter(visible=True)
            if await loc.count():
                return loc.first
        # Part action bars (e.g. "Batch Lines" › Move to Batch) can be outside the
        # accessibility tree, so get_by_role misses them. Match the label directly.
        quoted = name.replace("\\", "\\\\").replace('"', '\\"')
        css = (
            f'button[aria-label="{quoted}"], [role=menuitem][aria-label="{quoted}"], '
            f'[role=button][aria-label="{quoted}"], button[title="{quoted}"]'
        )
        loc = f.locator(css).filter(visible=True)
        if await loc.count():
            return loc.first
        names = await self.js("actions", name.split()[0] if name.split() else "")
        raise BCUIError(f"action not found: {name!r}; similar: {names[:15]}")

    async def click_action(self, name: str, menu: list[str] | None = None) -> dict[str, Any]:
        """Click an action, optionally opening menus/tabs first (``menu=["Order"]``)."""
        for item in menu or []:
            await (await self._button(item)).click()
            await asyncio.sleep(0.3)
        await (await self._button(name)).click()
        return await self.wait_idle()

    async def expand(self, caption: str) -> bool:
        """Open a collapsed FastTab/part ("Batch Lines >"). True if it was collapsed.

        Rows and actions of a collapsed section exist in the DOM but cannot be clicked.
        """
        header = (
            self.frame.locator('.ms-nav-group-caption[aria-expanded="false"]')
            .filter(has_text=caption)
            .filter(visible=True)
        )
        if not await header.count():
            return False
        await header.first.click()
        await self.wait_idle()
        return True

    async def select_row(
        self, grid: str | None, key_column: str, key_value: object
    ) -> dict[str, Any]:
        """Select a grid row (click its key cell) so row actions apply to it."""
        if grid:
            await self.expand(grid)
        marked = await self.js("markCell", grid, key_column, str(key_value), key_column)
        if "error" in marked:
            raise BCUIError(str(marked["error"]))
        await self.frame.locator(TARGET).first.click()
        await self.wait_idle()
        await self.js("clearMarks")
        return {"row": f"{key_column}={key_value}", "value": marked.get("value")}

    async def edit(self) -> None:
        """Switch a card to edit mode if it is in view mode (the pencil)."""
        info = await self.info()
        if info.get("dialogs"):
            return  # editing inside a dialog: the pencil is behind it and not needed
        if info.get("editMode") is False:
            await self.frame.locator('button[title="Make changes on the page"]').first.click()
            await self.wait_idle()

    async def _type_into_target(self, value: object) -> dict[str, Any]:
        target = self.frame.locator(TARGET).first
        await target.scroll_into_view_if_needed()
        text = "" if value is None else str(value)
        select = target.locator("select").first
        box = target.locator("input, textarea").first
        if await select.count():  # option fields (enums, e.g. Reason Code)
            # No click on the container first: it lands on the caption and the pick is lost.
            await select.select_option(label=text)
            await select.press("Tab")
            info = await self.wait_idle()
            await self.js("clearMarks")
            return info
        await target.click()
        if await box.count():
            # Click near the left edge: in narrow grid columns the lookup button ("Choose a
            # value for No.") covers the middle of the input and takes the click.
            try:
                await box.click(position={"x": 4, "y": 4}, timeout=5000)
            except Exception:  # noqa: BLE001 - still covered: focus it without a click
                await box.focus()
            await box.press("Control+a")
            if text:
                await box.press_sequentially(text)
            else:  # clearing: typing "" would leave the selected old value in place
                await box.press("Delete")
            await box.press("Tab")
        else:  # some controls only become an input after focus
            await self.page.keyboard.press("Control+a")
            if text:
                await self.page.keyboard.type(text)
            else:
                await self.page.keyboard.press("Delete")
            await self.page.keyboard.press("Tab")
        info = await self.wait_idle()
        await self.js("clearMarks")
        return info

    async def set_field(self, name: str, value: object) -> dict[str, Any]:
        """Set a card field by AL control name (e.g. "Vendor Invoice No.") or caption."""
        await self.edit()
        marked = await self.js("markField", name)
        if "error" in marked:
            raise BCUIError(str(marked["error"]))
        info = await self._type_into_target(value)
        return {
            "field": name,
            "before": marked.get("value"),
            "after": (await self.read_fields([name]))[name],
            "page": info,
        }

    async def set_cell(
        self, grid: str | None, key_column: str, key_value: object, column: str, value: object
    ) -> dict[str, Any]:
        """Set one grid cell, e.g. Lines / Line No.=20000 / Direct Unit Cost Excl. VAT = 20."""
        await self.edit()
        if grid:
            await self.expand(grid)
        marked = await self.js("markCell", grid, key_column, str(key_value), column)
        if "error" in marked:
            raise BCUIError(str(marked["error"]))
        info = await self._type_into_target(value)
        info = await self._leave_row(int(marked.get("rowIndex") or 0)) or info
        after = await self.js("cell", grid, key_column, str(key_value), column)
        return {
            "cell": f"{key_column}={key_value}/{column}",
            "before": marked.get("value"),
            "after": after.get("value"),
            "page": info,
        }

    async def _leave_row(self, row_index: int) -> dict[str, Any]:
        """Move focus to the next row so BC saves the edited line.

        BC writes a list line when focus leaves the row. Tab stays in the row, so an edit
        followed by navigation away is shown on the page but never saved (26KPO0492 line
        100000, 2026-12-17: cost 500 showed 7,500 and was gone on reopen). Up arrow is used
        because Down on the last row can start a new line.
        """
        await self.page.keyboard.press("ArrowUp" if row_index > 0 else "ArrowDown")
        info = await self.wait_idle()
        await self._settle()
        return info

    async def answer_dialog(
        self, button: str, expect_text: str | None = None, choose: str | None = None
    ) -> dict[str, Any]:
        """Click ``button`` in the open dialog. Fails if ``expect_text`` is not in it.

        ``choose`` picks a radio option first (Post dialog: "Receive and Invoice").
        """
        dialogs = await self.dialogs()
        if not dialogs:
            raise BCUIError(f"no dialog open (wanted to click {button!r})")
        text = dialogs[-1].get("text", "")
        if expect_text and expect_text.lower() not in text.lower():
            raise BCUIError(f"dialog text does not contain {expect_text!r}: {text[:300]}")
        dlg = self.frame.locator(DIALOG).last
        if choose:
            await dlg.get_by_role("radio", name=choose, exact=True).first.check()
        if button not in (dialogs[-1].get("buttons") or []):
            raise BCUIError(f"dialog has no {button!r} button: {dialogs[-1].get('buttons')}")
        # Error dialogs also carry "Was this information helpful? Yes / No". Click only in the
        # dialog's own action bar, so "Yes" never rates the message instead of answering it.
        bar = dlg.locator(".dialog-action-bar")
        scope = bar.last if await bar.count() else dlg
        await scope.get_by_role("button", name=button, exact=True).first.click()
        info = await self.wait_idle()
        # A closing dialog stays in the DOM for a moment. Wait until it is gone, so the next
        # read does not see it again and answer it twice (26KPO0492 move confirm, 2026-12-17).
        for _ in range(20):
            now = await self.dialogs()
            if len(now) < len(dialogs) or (now and now[-1].get("text") != text):
                break
            await asyncio.sleep(0.25)
        return {"dialog": text, "clicked": button, "page": info}

    async def screenshot(self, path: Path, *, full_page: bool = False) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        await self.page.screenshot(path=str(path), full_page=full_page)
        return str(path)
