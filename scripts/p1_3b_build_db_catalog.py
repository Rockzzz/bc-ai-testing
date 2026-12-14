"""Build Delivery Batch UAT scenario catalog from converted markdown."""

from __future__ import annotations

import json
import re
from pathlib import Path

SECTION = {
    "A": "Creating batches and assigning lines",
    "B": "Batch ETR, dates and lock after release",
    "C": "Stage percentages per batch",
    "D": "Receiving batches",
    "E": "RFP and payments per batch",
    "F": "Screens and FactBoxes",
    "G": "Regression: orders without batches",
}


def main() -> None:
    text = Path("data/reports/delivery-batch-uat-scenarios.md").read_text(encoding="utf-8")
    rows = re.findall(r"\*\*(DB-[A-Z]\d+)\s+([^*]+)\*\*", text)
    catalog = []
    for sid, title in rows:
        letter = sid.split("-")[1][0]
        catalog.append(
            {
                "id": sid,
                "title": title.strip(),
                "section": SECTION.get(letter, letter),
                "section_code": letter,
                "likely_mutating": letter in "ABCDEG",
                "recommended_first": sid == "DB-A01",
                "adapter_hint": (
                    "playwright"
                    if letter in "ABCF"
                    else ("bc_api+playwright" if letter in "DEG" else "playwright")
                ),
            }
        )
    out = {
        "source": "Delivery-Batch-UAT-Test-Scenarios.docx",
        "sandbox": {
            "environment_id": "FQ_08122026",
            "company_id": "9dc65ada-0f4a-ee11-be6d-6045bd14467b",
            "company_name": "NEW MASQ-KSA",
        },
        "count": len(catalog),
        "scenarios": catalog,
    }
    path = Path("data/reports/p1.3b-delivery-batch-scenario-catalog.json")
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"count={len(catalog)} wrote {path}")


if __name__ == "__main__":
    main()
