"""Fail-closed checks for the read-only Freefall adapter.

Everything here is a pure function or takes its side effect as an argument, so
it is unit-tested without a desktop, a browser or Freefall.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import unquote, urlparse

from bc_ai_testing.adapters.freefall.client import Decision
from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.environment_guard import EnvironmentGuard, TargetIdentity

Judgement = Literal["pass", "fail", "unknown"]

BC_WEB_HOST = "businesscentral.dynamics.com"


class Blocked(Exception):
    """The step cannot run safely. Reported as BLOCKED, never as a failure or a pass.

    ``retryable`` is for a window that may still be opening. An ambiguous or
    impossible match is not retryable: the caller must not guess.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


# ------------------------------------------------------------------ model egress
def require_model_egress(settings: Settings) -> None:
    """freefall_decide sends the latest screen frames to Freefall's decider model."""
    if settings.computer_use_model_egress == "none":
        raise Blocked(
            "model questions are disabled: COMPUTER_USE_MODEL_EGRESS is 'none', so no "
            "screenshot may go to a model. Observe and evidence steps still run."
        )


# ------------------------------------------------------------------ sandbox URL
def sandbox_page_url(
    settings: Settings,
    page: int | str,
    filters: Mapping[str, object] | None,
    guard: EnvironmentGuard | None = None,
) -> str:
    """URL for a BC page in the configured sandbox, opened in view mode.

    Only URLs built here are opened. Raw URLs from a scenario are refused by the
    adapter before this is called.
    """
    from bc_ai_testing.bc_ui.registry import resolve_page
    from bc_ai_testing.bc_ui.urls import page_url

    base = settings.bc_web_client_url
    if not base:
        raise Blocked("BC_WEB_CLIENT_URL is not set; the sandbox cannot be identified")
    parsed = urlparse(base)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != BC_WEB_HOST:
        raise Blocked(f"BC_WEB_CLIENT_URL must be https://{BC_WEB_HOST}/...")
    guard = guard or EnvironmentGuard(settings)
    target = TargetIdentity(
        tenant_id=settings.bc_tenant_id,
        environment_id=settings.bc_environment_id,
        company_id=settings.bc_company_id,
        environment_display_name=settings.bc_environment,
        company_name=settings.bc_company_name,
    )
    try:
        guard.assert_identity_allowlisted(target)
        guard.assert_sandbox(target)
    except PermissionError as exc:
        raise Blocked(f"environment not verified as an allowlisted sandbox: {exc}") from exc
    if settings.bc_environment and settings.bc_environment not in unquote(parsed.path or ""):
        raise Blocked("BC_WEB_CLIENT_URL path does not name the configured BC_ENVIRONMENT")
    try:
        url = page_url(base, resolve_page(page), filters, mode="view")
        guard.assert_playwright_company(url)
    except (ValueError, PermissionError) as exc:
        raise Blocked(f"page URL refused: {exc}") from exc
    return url


# ------------------------------------------------------------------ window identity
# Browsers that host the BC web client. Browser titles for BC look like
# "Item Card - IT005662 ... (NEWMKS) - Brave": the product name is not in them.
BROWSER_PROCESSES = frozenset({"msedge.exe", "chrome.exe", "brave.exe", "firefox.exe"})


@dataclass(frozen=True)
class WindowInfo:
    title: str
    process: str
    hwnd: int = 0


def _win_title(user32: Any, hwnd: int) -> str:
    import ctypes

    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def _win_process(hwnd: int) -> str:
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return ""
        return buffer.value.rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(handle)


def read_foreground_window() -> WindowInfo | None:
    """Title and process of the foreground window (Win32). Reads no field contents."""
    if sys.platform != "win32":
        return None
    import ctypes

    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    return WindowInfo(_win_title(user32, hwnd), _win_process(hwnd), int(hwnd))


def list_visible_windows() -> list[WindowInfo]:
    """Every visible top-level window: hwnd, title and process. No field contents."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    found: list[WindowInfo] = []
    callback_type = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            title = _win_title(user32, hwnd)
            if title:
                found.append(WindowInfo(title, _win_process(hwnd), int(hwnd)))
        return True

    user32.EnumWindows(callback_type(visit), 0)
    return found


def _browsers(windows: list[WindowInfo]) -> list[WindowInfo]:
    return [w for w in windows if w.hwnd and w.title and w.process in BROWSER_PROCESSES]


def select_bc_window(
    windows: list[WindowInfo], company_marker: str, expect_in_title: list[str]
) -> WindowInfo:
    """The one browser window whose title contains the company and every expected text.

    Process name alone is not enough: the title must contain both the company
    marker and the record text. Zero matches can be retried while a page loads.
    More than one match is refused; the caller must not pick one.
    """
    if not company_marker.strip():
        raise Blocked("cu_window_title needs company_marker, e.g. '(NEWMKS)'")
    expect = [t for t in expect_in_title if str(t).strip()]
    if not expect:
        raise Blocked("cu_window_title needs expect_in_title, including the record number")
    browsers = _browsers(windows)
    matches = [
        w
        for w in browsers
        if company_marker in w.title and all(t in w.title for t in expect)
    ]
    if len(matches) > 1:
        raise Blocked("more than one browser window matches the expected company and record")
    if len(matches) == 1:
        return matches[0]
    if not browsers:
        raise Blocked(
            "no visible browser window shows Business Central (not a browser)", retryable=True
        )
    if not any(company_marker in w.title for w in browsers):
        raise Blocked(f"no browser window shows company {company_marker}", retryable=True)
    missing = [t for t in expect if not any(t in w.title for w in browsers)]
    raise Blocked(f"no browser window shows {missing or expect}", retryable=True)


def find_bc_window(company_marker: str, expect_in_title: list[str]) -> WindowInfo | None:
    """The one matching browser window, or None when it cannot be chosen safely."""
    if sys.platform != "win32":
        return None
    try:
        return select_bc_window(list_visible_windows(), company_marker, expect_in_title)
    except Blocked:
        return None


def bring_to_front(window: WindowInfo) -> bool:
    """Ask Windows to put ``hwnd`` in front. No keys or clicks are sent.

    The return value is not proof of success: SetForegroundWindow can return
    true while another window stays in front. The caller must read the
    foreground window again and compare its handle and title.
    """
    if sys.platform != "win32" or not window.hwnd:
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, ctypes.c_bool]
    user32.AttachThreadInput.restype = ctypes.c_bool
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_bool
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    hwnd = ctypes.c_void_p(int(window.hwnd))
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    this_thread = kernel32.GetCurrentThreadId()
    attached = False
    if fg_thread and fg_thread != this_thread:
        attached = bool(user32.AttachThreadInput(this_thread, fg_thread, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        return bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(this_thread, fg_thread, False)


def check_window(
    window: WindowInfo | None,
    company_marker: str,
    expect_in_title: list[str] | None = None,
) -> str:
    """The window must be a browser whose title has the company and expected text.

    Messages name what is missing, never the window title (it can hold record data).
    """
    if not company_marker.strip():
        raise Blocked("cu_window_title needs company_marker, e.g. '(NEWMKS)'")
    if window is None or not window.title:
        raise Blocked("the foreground window could not be read", retryable=True)
    if window.process not in BROWSER_PROCESSES:
        raise Blocked(
            "the foreground window is not a browser showing Business Central "
            f"(process {window.process or 'unknown'})"
        )
    if company_marker not in window.title:
        raise Blocked(f"the foreground browser window does not show company {company_marker}")
    missing = [t for t in expect_in_title or [] if t not in window.title]
    if missing:
        raise Blocked(f"the foreground browser window does not show {missing}")
    return window.title


def confirm_foreground(
    foreground: WindowInfo | None,
    target: WindowInfo,
    company_marker: str,
    expect_in_title: list[str],
) -> WindowInfo:
    """Re-read check: the foreground hwnd must be the selected window, still titled correctly.

    Independent of SetForegroundWindow's return value. A different hwnd, or the
    same hwnd whose title no longer contains the company and record, is refused.
    """
    if foreground is None or not foreground.hwnd:
        raise Blocked("the foreground window could not be read", retryable=True)
    if int(foreground.hwnd) != int(target.hwnd):
        raise Blocked(
            "the foreground window is not the verified Business Central window", retryable=True
        )
    try:
        check_window(foreground, company_marker, expect_in_title)
    except Blocked as exc:
        raise Blocked(str(exc), retryable=True) from exc
    return foreground


# ------------------------------------------------------------------ values and questions
def resolve_path(variables: Mapping[str, Any], path: str) -> Any:
    """``item.value.0.inventory`` -> variables["item"]["value"][0]["inventory"]."""
    parts = [p for p in path.split(".") if p]
    if not parts:
        raise ValueError("empty expected_from path")
    current: Any = variables
    for part in parts:
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise ValueError(f"expected_from path {path!r} not found at {part!r}")
    return current


def display_value(value: Any) -> str:
    """How a value is named in a question. Numbers lose float noise (42.0 -> 42)."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _clean(text: str, limit: int = 200) -> str:
    """Question text from scenario values: one line, no quotes that break the prompt."""
    return " ".join(str(text).replace('"', "'").split())[:limit]


def field_question(name: str, field: str, expected: Any) -> Decision:
    return Decision(
        name=name,
        kind="predicate",
        instructions=(
            f'On the Business Central page shown, does the field "{_clean(field)}" display the '
            f'value "{_clean(display_value(expected))}"? Ignore thousands separators and trailing '
            "zeros after the decimal point. Answer only about that field."
        ),
    )


def free_question(name: str, question: str) -> Decision:
    return Decision(name=name, kind="predicate", instructions=_clean(question, 500))


def page_question(name: str, options: list[str]) -> Decision:
    if len(options) < 2:
        raise ValueError("cu_identify_page needs at least two options")
    return Decision(
        name=name,
        kind="choice",
        instructions="Which Business Central page is shown in front?",
        options=[_clean(o, 80) for o in options],
    )


DIALOG_QUESTION = (
    "Is a dialog, error message, confirmation box or sign-in prompt shown in front of the "
    "Business Central page?"
)


def judge(probability: Any, pass_at: float, fail_at: float) -> Judgement:
    if not isinstance(probability, (int, float)) or isinstance(probability, bool):
        return "unknown"
    if probability >= pass_at:
        return "pass"
    if probability <= fail_at:
        return "fail"
    return "unknown"


def choice_confidence(answer: Mapping[str, Any], expected: str) -> float | None:
    probabilities = answer.get("probabilities")
    if isinstance(probabilities, Mapping) and isinstance(probabilities.get(expected), (int, float)):
        return float(probabilities[expected])
    confidence = answer.get("confidence")
    if answer.get("choice") == expected and isinstance(confidence, (int, float)):
        return float(confidence)
    return None
