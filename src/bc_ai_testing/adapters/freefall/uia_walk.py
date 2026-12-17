"""Read the raw UI Automation view of a browser render widget.

The control-view reader in Freefall is unchanged. This walk starts at
``Chrome_RenderWidgetHostHWND`` and returns Text, Button, Group and DataItem
names. It does not click, type, or capture a screenshot.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from bc_ai_testing.adapters.freefall.page_tree import PageNode

_SCRIPT = Path(__file__).with_name("uia_raw.ps1")


class WalkError(RuntimeError):
    """The raw-view walk could not be completed."""


@dataclass(frozen=True)
class WalkResult:
    nodes: list[PageNode]
    truncated: bool
    widget_found: bool
    raw_nodes: int = 0


def walk_render_widget(
    hwnd: int, prefer: str | None = None, *, timeout_s: float = 60
) -> WalkResult:
    """Raw view of the render widget inside ``hwnd``. Windows only."""
    if not _SCRIPT.is_file():
        raise WalkError("raw-view script is missing")
    with tempfile.NamedTemporaryFile(prefix="bc-uia-", suffix=".json", delete=False) as handle:
        out_path = Path(handle.name)
    try:
        try:
            completed = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-File",
                    str(_SCRIPT),
                    "-HwndValue",
                    str(int(hwnd)),
                "-OutFile",
                str(out_path),
                "-PreferText",
                prefer or "",
            ],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WalkError("raw-view walk timed out") from exc
        except OSError as exc:
            raise WalkError("raw-view walk could not start") from exc
        if completed.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
            raise WalkError("raw-view walk failed")
        try:
            payload = json.loads(out_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise WalkError("raw-view walk returned no JSON") from exc
    finally:
        out_path.unlink(missing_ok=True)
    raw_nodes = payload.get("nodes") or []
    if isinstance(raw_nodes, dict):
        raw_nodes = [raw_nodes]
    nodes = [
        PageNode(role=str(item.get("role", "")), name=str(item.get("name", "")))
        for item in raw_nodes
        if isinstance(item, dict)
    ]
    return WalkResult(
        nodes=nodes,
        truncated=bool(payload.get("truncated")),
        widget_found=bool(payload.get("widget_found")),
        raw_nodes=int(payload.get("raw_nodes") or 0),
    )
