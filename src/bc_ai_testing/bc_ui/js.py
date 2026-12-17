"""Load the shared BC DOM helper (bc_helpers.js)."""

from __future__ import annotations

import re
from functools import cache
from importlib import resources


@cache
def helpers_js() -> str:
    """Full helper source, with comments. Used by Playwright add_init_script."""
    return resources.files("bc_ai_testing.bc_ui").joinpath("bc_helpers.js").read_text("utf-8")


@cache
def helpers_js_min() -> str:
    """Comment-free helper for agents that paste it into a "run JavaScript" tool.

    About 30% smaller than the source. Only comments and indentation are removed,
    so the code is identical.
    """
    src = re.sub(r"/\*.*?\*/", "", helpers_js(), flags=re.S)
    lines = (line.strip() for line in src.splitlines())
    return "\n".join(line for line in lines if line and not line.startswith("//"))
