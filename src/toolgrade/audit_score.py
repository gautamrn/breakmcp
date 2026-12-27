"""Measure how many bad cases an audit missed, using a person's marks."""

from pathlib import Path
from typing import Any

import yaml

from toolgrade.calibrate import wilson_interval
from toolgrade.cases import CaseError


def score_audit(path: Path) -> str:
    """Compare an audit's flags with the marks a person added to its file."""
    data = _load(path)
    flagged = [case["bad"] for case in data["cases"] if case["case"] in data["flags"]]
    sample = [
        case["bad"] for case in data["cases"] if case["case"] not in data["flags"]
    ]
    return format_miss_rate(flagged, sample, data["unflagged"])


def format_miss_rate(flags: list[bool], sample: list[bool], unflagged: int) -> str:
    """Show the miss rate. Each mark is True for a bad case."""
    caught, flagged = sum(flags), len(flags)
    missed, sampled = sum(sample), len(sample)
    lines = [
        f"Flags you agree with: {caught} of {flagged}",
        f"Bad cases in the unflagged sample: {missed} of {sampled}",
    ]
    if not sampled:
        lines.append("Miss rate: unknown, since no unflagged case was read")
        return "\n".join(lines)

    # Every flagged case was read but only some of the others, so each bad case in
    # the sample stands for several. Counting it once would hide most misses.
    likely = missed / sampled * unflagged
    lines.append(f"Likely bad cases missed: {likely:.0f} of {unflagged} unflagged")
    if not caught and not missed:
        lines.append("Miss rate: unknown, since no bad case was found")
        return "\n".join(lines)
    rate = f"Miss rate: {likely / (likely + caught):.0%}"
    if sampled < unflagged:
        low, high = (
            share * unflagged / (share * unflagged + caught)
            for share in wilson_interval(missed, sampled)
        )
        rate += f" (95% interval {max(low, 0):.0%} to {high:.0%})"
    lines.append(rate)
    return "\n".join(lines)


def _load(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise CaseError(f"could not read '{path}': {error.strerror}") from error
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise CaseError(f"'{path}' is not valid YAML: {error}") from error
    try:
        waiting = [c["case"] for c in data["cases"] if type(c["bad"]) is not bool]
        valid = isinstance(data["flags"], dict) and type(data["unflagged"]) is int
    except (KeyError, TypeError):
        valid = False
    if not valid:
        raise CaseError(f"'{path}' is not a file from audit --out")
    if waiting:
        shown = ", ".join(map(str, waiting))
        raise CaseError(f"set 'bad' to true or false for these cases first: {shown}")
    return data
