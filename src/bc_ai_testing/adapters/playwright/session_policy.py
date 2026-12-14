"""Persistent Chromium stays off until a stored run has phase timings."""

from __future__ import annotations


def persistent_browser_allowed(
    *,
    stored_runs_with_phase_timings: int,
    baseline_measured: bool = False,
    enabled: bool = False,
) -> bool:
    """Persistent Chromium is off unless a measured baseline exists and reuse is enabled.

    The enable flag defaults to false. A baseline alone does not turn reuse on.
    """
    return bool(enabled and baseline_measured and stored_runs_with_phase_timings > 0)
