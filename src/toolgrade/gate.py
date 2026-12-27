"""Compare a report with a baseline, and decide whether it got worse."""

import json
from dataclasses import dataclass
from pathlib import Path

from toolgrade.report import REPORT_VERSION, DimensionSummary, Report
from toolgrade.score import DIMENSIONS

DEFAULT_MAX_DROP = 0.05
DETERMINISTIC = frozenset(DIMENSIONS)


class GateError(Exception):
    """A baseline could not be read or a report could not be written."""


@dataclass(frozen=True)
class DimensionDelta:
    """How one dimension moved compared to a baseline."""

    name: str
    current: float | None
    baseline: float | None
    delta: float | None
    regressed: bool
    advisory: bool


@dataclass(frozen=True)
class GateResult:
    """Outcome of checking a report against a baseline."""

    passed: bool
    max_drop: float
    deltas: dict[str, DimensionDelta]
    failures: tuple[str, ...]


def load_baseline(path: Path) -> Report:
    """Read a JSON report previously written by `toolgrade report --format json`."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        msg = f"could not read baseline '{path}': {error.strerror}"
        raise GateError(msg) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GateError(f"baseline '{path}' is not valid JSON: {error}") from error
    if not isinstance(raw, dict) or raw.get("version") != REPORT_VERSION:
        raise GateError(f"'{path}' is not a baseline report this ToolGrade can read")
    try:
        dimensions = {
            name: DimensionSummary(int(item["passed"]), int(item["graded"]))
            for name, item in raw["dimensions"].items()
        }
        return Report(
            version=raw["version"],
            server=raw.get("server"),
            model=raw.get("model"),
            fault=raw.get("fault"),
            runs=int(raw.get("runs", 0)),
            skipped=int(raw.get("skipped", 0)),
            dimensions=dimensions,
            flaky=tuple(raw.get("flaky", ())),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise GateError(f"baseline '{path}' is missing required fields") from error


def check_regression(
    current: Report, baseline: Report, max_drop: float = DEFAULT_MAX_DROP
) -> GateResult:
    """Fail if any deterministic dimension dropped by more than `max_drop`.

    Non-deterministic dimensions (like the LLM judge `grounded`) are reported as
    advisory so flaky graders don't block merges.
    """
    names = list(current.dimensions.keys())
    for name in baseline.dimensions:
        if name not in current.dimensions:
            names.append(name)

    deltas: dict[str, DimensionDelta] = {}
    failures: list[str] = []
    # With nothing graded, nothing can drop, so a dead server would pass.
    if current.runs == 0:
        failures.append("no run finished, so nothing could be graded")
    for name in names:
        cur_rate = current.dimensions[name].rate if name in current.dimensions else None
        base_rate = (
            baseline.dimensions[name].rate if name in baseline.dimensions else None
        )
        delta = None if cur_rate is None or base_rate is None else cur_rate - base_rate
        advisory = name not in DETERMINISTIC
        regressed = not advisory and delta is not None and delta < -max_drop - 1e-9
        if regressed:
            assert cur_rate is not None and base_rate is not None and delta is not None
            failures.append(
                f"{name} dropped {-delta:.0%} "
                f"({base_rate:.0%} -> {cur_rate:.0%}, max drop {max_drop:.0%})"
            )
        deltas[name] = DimensionDelta(
            name, cur_rate, base_rate, delta, regressed, advisory
        )
    return GateResult(
        passed=not failures,
        max_drop=max_drop,
        deltas=deltas,
        failures=tuple(failures),
    )
