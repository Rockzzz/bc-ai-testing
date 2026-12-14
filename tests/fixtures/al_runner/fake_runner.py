"""Controlled stand-in for an operator-installed AL Runner binary.

Reads ``runner_result.json`` from the ``--project`` directory and prints a
summary. It does not call Business Central.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path


def main() -> int:
    if "--allow-not-run" in sys.argv:
        print("refusing --allow-not-run", file=sys.stderr)
        return 2
    if "--project" not in sys.argv:
        return 2
    project = Path(sys.argv[sys.argv.index("--project") + 1])
    spec = json.loads((project / "runner_result.json").read_text(encoding="utf-8"))
    with (project / "started.txt").open("a", encoding="utf-8") as handle:
        handle.write("1")
    time.sleep(float(spec.get("sleep_seconds") or 0))
    (project / "argv.json").write_text(json.dumps(sys.argv), encoding="utf-8")
    summary = {
        "passed": int(spec.get("passed", 0)),
        "flagged_passes": int(spec.get("flagged_passes", 0)),
        "not_run": int(spec.get("not_run", 0)),
    }
    json.dump(summary, sys.stdout)
    return int(spec.get("exit_code", 1))


if __name__ == "__main__":
    raise SystemExit(main())
