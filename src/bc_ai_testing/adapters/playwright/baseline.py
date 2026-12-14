"""Playwright reuse stays off until a measured Chromium baseline exists.

This module does not launch a browser and does not invent timings.
"""

from __future__ import annotations

from typing import Any

MEASURED_SOURCE = "measured-chromium"
REQUIRED_PHASES = (
    "browser_launch_ms",
    "new_page_ms",
    "goto_ms",
    "actions_ms",
    "screenshot_ms",
    "browser_close_ms",
)


def baseline_is_measured(document: dict[str, Any] | None) -> bool:
    """True when a document records every phase from a real Chromium launch."""
    if not isinstance(document, dict) or document.get("source") != MEASURED_SOURCE:
        return False
    phases = document.get("phases_ms")
    if not isinstance(phases, dict):
        return False
    return all(isinstance(phases.get(name), int) and phases.get(name) >= 0 for name in REQUIRED_PHASES)
