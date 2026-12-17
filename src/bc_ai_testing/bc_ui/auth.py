"""Signed-in browser state for Playwright, keyed to one tenant, environment and company.

A person signs in once with ``bc-ai-testing ui login`` (headed browser, the person types
their own credentials). Playwright then reuses the saved cookies. A state file is loaded
only when its key matches the gated settings, so a state saved for one environment is
never used against another (see reports/Unified BC testing architecture.md, section on
the Playwright session).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from bc_ai_testing.config.settings import Settings


def state_key(settings: Settings) -> dict[str, str]:
    return {
        "tenant_id": settings.bc_tenant_id,
        "environment_id": settings.bc_environment_id,
        "company_id": settings.bc_company_id,
        "web_client_url": settings.bc_web_client_url.split("&")[0],
    }


def _digest(key: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()[:16]


def state_path(settings: Settings) -> Path:
    """data/.auth/bc-state-<digest>.json (data/ is git-ignored)."""
    return settings.data_dir / ".auth" / f"bc-state-{_digest(state_key(settings))}.json"


def _key_path(path: Path) -> Path:
    return path.with_suffix(".key.json")


def usable_state(settings: Settings) -> Path | None:
    """The saved state for these settings, or None when absent or keyed differently."""
    path = state_path(settings)
    key_file = _key_path(path)
    if not path.exists() or not key_file.exists():
        return None
    try:
        saved = json.loads(key_file.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return path if saved == state_key(settings) else None


def record_state_key(settings: Settings, path: Path) -> None:
    _key_path(path).write_text(json.dumps(state_key(settings), indent=2), "utf-8")
