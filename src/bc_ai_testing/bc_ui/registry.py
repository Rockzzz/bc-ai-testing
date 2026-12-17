"""Page aliases from pages.yaml (``purchase_order`` -> 50)."""

from __future__ import annotations

from functools import cache
from importlib import resources
from typing import Any

import yaml


@cache
def pages() -> dict[str, dict[str, Any]]:
    raw = yaml.safe_load(
        resources.files("bc_ai_testing.bc_ui").joinpath("pages.yaml").read_text("utf-8")
    )
    flat: dict[str, dict[str, Any]] = {}
    for group in (raw or {}).values():
        for alias, entry in (group or {}).items():
            flat[alias] = dict(entry)
    return flat


def resolve_page(page: int | str) -> int:
    """Numeric ID, numeric string, or alias -> page ID."""
    text = str(page).strip()
    if text.isdigit():
        return int(text)
    entry = pages().get(text)
    if entry is None:
        known = ", ".join(sorted(pages()))
        raise ValueError(f"unknown BC page alias {page!r}; known: {known}")
    return int(entry["id"])
