"""Check that BreakMCP grades these runs the way a person did. Free, and needs no key."""

import json
import sys
from pathlib import Path

import yaml

from breakmcp.score import score_trace

HERE = Path(__file__).parent


def find_mismatches(folder: Path = HERE) -> list[str]:
    """Grade each run in expected.yaml, and describe every grade that differs."""
    found = []
    for item in yaml.safe_load((folder / "expected.yaml").read_text(encoding="utf-8")):
        path = folder / "traces" / item["trace"]
        scores = score_trace(json.loads(path.read_text(encoding="utf-8")))
        found += [
            f"{item['trace']}: {check} should be {grade}, but is {scores[check]}"
            for check, grade in item["grades"].items()
            if scores[check] is not grade
        ]
    return found


if __name__ == "__main__":
    mismatches = find_mismatches()
    print("\n".join(mismatches) or "Every grade matches.")
    sys.exit(1 if mismatches else 0)
