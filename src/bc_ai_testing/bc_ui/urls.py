"""Build BC web client URLs that open a page already filtered to one record.

Opening by URL is faster and far cheaper than searching in the UI:

    page_url(base, 50, {"No.": "26KPO0505"})
    -> <base>&page=50&filter='No.' IS '26KPO0505'   (URL-encoded)

``base`` is BC_WEB_CLIENT_URL, e.g.
``https://businesscentral.dynamics.com/<tenant>/<environment>?company=<Company%20Name>``.
"""

from __future__ import annotations

from collections.abc import Mapping
from urllib.parse import quote


def bc_filter(filters: Mapping[str, object]) -> str:
    """Build a BC filter: ``{"No.": "X", "Line No.": 1}`` -> ``'No.' IS 'X' AND 'Line No.' IS '1'``.

    Single quotes inside values are doubled, as BC expects.
    """
    parts = []
    for field, value in filters.items():
        text = str(value).replace("'", "''")
        parts.append(f"'{field}' IS '{text}'")
    return " AND ".join(parts)


def page_url(
    base_url: str,
    page: int | str,
    filters: Mapping[str, object] | None = None,
    *,
    mode: str | None = None,
) -> str:
    """URL that opens BC page ``page`` (object ID), optionally filtered.

    ``mode`` may be ``view`` or ``edit`` (BC's ``mode=`` parameter).
    """
    if not base_url:
        raise ValueError("BC_WEB_CLIENT_URL is not set")
    page_id = str(page).strip()
    if not page_id.isdigit():
        raise ValueError(f"page must be a numeric page ID, got {page!r}")
    sep = "&" if "?" in base_url else "?"
    url = f"{base_url.rstrip('&')}{sep}page={page_id}"
    if filters:
        url += "&filter=" + quote(bc_filter(filters), safe="")
    if mode:
        if mode not in {"view", "edit"}:
            raise ValueError("mode must be 'view' or 'edit'")
        url += f"&mode={mode}"
    return url
