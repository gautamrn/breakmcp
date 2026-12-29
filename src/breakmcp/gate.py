"""Compare a report with a baseline, and decide whether it got worse."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from breakmcp.failures import ReasonCount
from breakmcp.report import REPORT_VERSION, DimensionSummary, Report
from breakmcp.score import DIMENSIONS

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

    deltas: dict[str, DimensionDelta]
    failures: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.failures


def load_baseline(path: Path) -> Report:
    """Read a JSON report previously written by `breakmcp report --format json`."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        msg = f"could not read baseline '{path}': {error.strerror}"
        raise GateError(msg) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GateError(f"baseline '{path}' is not valid JSON: {error}") from error
    if not isinstance(raw, dict) or raw.get("version") != REPORT_VERSION:
        raise GateError(f"'{path}' is not a baseline report this BreakMCP can read")
    try:
        dimensions = {
            name: DimensionSummary(
                int(item["passed"]), int(item["graded"]), int(item["cases"])
            )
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
            reasons={n: ReasonCount(**c) for n, c in raw["reasons"].items()},
            cases=raw.get("cases"),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise GateError(f"baseline '{path}' is missing required fields") from error


def check_regression(
    current: Report, baseline: Report, max_drop: float = DEFAULT_MAX_DROP
) -> GateResult:
    """Fail if a deterministic dimension dropped by more than `max_drop`, or runs did.

    Non-deterministic dimensions (like the LLM judge `grounded`) are reported as
    advisory so flaky graders don't block merges. Raises GateError if the baseline
    was made another way, since the difference wouldn't be the server's doing.
    """
    for what in ("model", "fault"):
        now, then = getattr(current, what), getattr(baseline, what)
        if now != then and current.runs:
            raise GateError(
                f"can't compare with the baseline: its {what} was {then or 'none'}, and "
                f"this one is {now or 'none'}; save a new baseline"
            )
    # A new version of the same server is what the gate is for.
    now, then = _without_version(current.server), _without_version(baseline.server)
    if current.runs and now != then:
        raise GateError(
            f"can't compare with the baseline: it's for the server {then or 'unknown'}, "
            f"and this one is {now or 'unknown'}; save a new baseline"
        )
    # Older baselines don't say which cases they used.
    if current.runs and baseline.cases and current.cases != baseline.cases:
        raise GateError(
            "can't compare with the baseline: the test cases have changed since then; "
            "save a new baseline"
        )
    deltas: dict[str, DimensionDelta] = {}
    failures: list[str] = []
    # With nothing graded, nothing can drop, so a dead server would pass.
    if current.runs == 0:
        failures.append("no run finished, so nothing could be graded")
    # Nor can a rate show that most of the runs behind it are gone.
    elif current.runs < baseline.runs:
        failures.append(
            f"fewer runs finished than in the baseline ({current.runs}, not "
            f"{baseline.runs}); run the rest, or save a new baseline if that's on purpose"
        )
    # A dict keeps the order and drops repeated names.
    for name in {**current.dimensions, **baseline.dimensions}:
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
        # The other checks can stop applying because things got better.
        vanished = cur_rate is None and base_rate is not None and current.runs > 0
        if vanished and name in ("tool", "arguments"):
            regressed = True
            failures.append(f"{name} was {base_rate:.0%}, but wasn't graded now")
        deltas[name] = DimensionDelta(
            name, cur_rate, base_rate, delta, regressed, advisory
        )
    return GateResult(deltas, tuple(failures))


def _without_version(server: str | None) -> str | None:
    return re.sub(r" v?\d\S*$", "", server) if server else None
