"""Explain a result. This type cannot approve, write, or execute."""

from __future__ import annotations


class Investigator:
    """Draft a short explanation for a human. It has no approval or write methods."""

    def explain(
        self,
        *,
        status: str,
        error: str | None,
        business_verification: str,
    ) -> str:
        detail = error or "No error was recorded."
        return (
            f"Status {status}. Business verification is {business_verification}. {detail} "
            "A human must approve any revised plan before another engine runs."
        )
