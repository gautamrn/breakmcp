"""Build a structured report from traces, and render it for machines and badges."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field

from breakmcp.failures import Failure, ReasonCount, count_reasons, find_failures
from breakmcp.score import DIMENSIONS, Trace, score_trace
from breakmcp.stats import wilson_interval
from breakmcp.trace import trace_name
from breakmcp.verdicts import JUDGED, Verdict, judged_scores

# Increase this when the JSON report structure breaks old baselines.
REPORT_VERSION = 2


@dataclass(frozen=True)
class DimensionSummary:
    """Pass/graded counts for one scoring dimension."""

    passed: int
    graded: int
    # Repeats of a case tend to agree, so only separate cases count as evidence.
    cases: int = 0

    @property
    def rate(self) -> float | None:
        return self.passed / self.graded if self.graded else None

    @property
    def interval(self) -> tuple[float, float] | None:
        """Where the true rate likely is, which is a wide range for a few cases."""
        if self.rate is None or not self.cases:
            return None
        return wilson_interval(self.rate * self.cases, self.cases)


@dataclass(frozen=True)
class Report:
    """Canonical summary of a trace folder, shared by JSON, Markdown, and badges."""

    version: int
    server: str | None
    model: str | None
    fault: str | None
    runs: int
    skipped: int
    dimensions: dict[str, DimensionSummary]
    flaky: tuple[str, ...]
    # Why runs failed, worst first. There is no overall score, since averaging easy
    # checks with hard ones hides the failures.
    reasons: dict[str, ReasonCount] = field(default_factory=dict)
    # A short code for the case file, or None if the traces don't say.
    cases: str | None = None


def grade_run(
    trace: Trace, verdicts: Mapping[str, Verdict] | None = None
) -> dict[str, bool | None]:
    """Score one run, adding what the judge said if there are verdicts."""
    scores = score_trace(trace)
    if verdicts is not None:
        name = trace_name(trace["case_number"], trace["repeat"])
        scores |= judged_scores(trace, verdicts.get(name))
    return scores


def build_report(
    traces: Sequence[Trace], verdicts: Mapping[str, Verdict] | None = None
) -> Report:
    """Aggregate every non-crashed trace into one Report."""
    names = DIMENSIONS if verdicts is None else (*DIMENSIONS, *JUDGED)
    totals = {name: Counter[bool | None]() for name in names}
    by_case: dict[int, list[dict[str, bool | None]]] = {}
    graded: dict[str, set[int]] = {name: set() for name in names}
    kinds: list[str] = []
    all_scores: list[dict[str, bool | None]] = []
    failures: list[list[Failure]] = []
    runs = skipped = 0

    for trace in traces:
        if trace["error"] is not None:
            skipped += 1
            continue
        runs += 1
        scores = grade_run(trace, verdicts)
        for name, result in scores.items():
            totals[name][result] += 1
            if result is not None:
                graded[name].add(trace["case_number"])
        kinds.append(trace["case"]["kind"])
        all_scores.append(scores)
        failures.append(find_failures(trace, scores))
        by_case.setdefault(trace["case_number"], []).append(scores)

    dimensions = {
        name: DimensionSummary(
            passed=totals[name][True],
            graded=totals[name][True] + totals[name][False],
            cases=len(graded[name]),
        )
        for name in names
    }
    return Report(
        version=REPORT_VERSION,
        server=_single_value(traces, "server"),
        model=_single_value(traces, "model"),
        fault=describe_fault(traces),
        runs=runs,
        skipped=skipped,
        dimensions=dimensions,
        flaky=tuple(flaky_cases(by_case, names)),
        reasons=count_reasons(kinds, failures, all_scores),
        cases=_single_value([t.get("settings") or {} for t in traces], "cases"),
    )


def format_json(report: Report) -> str:
    """Show a report as JSON, which can be saved as a baseline."""
    fields = {
        "version": report.version,
        "server": report.server,
        "model": report.model,
        "fault": report.fault,
        "cases": report.cases,
        "runs": report.runs,
        "skipped": report.skipped,
        "dimensions": {
            name: {
                "passed": summary.passed,
                "graded": summary.graded,
                "cases": summary.cases,
                "rate": None if summary.rate is None else round(summary.rate, 4),
                "interval": summary.interval
                and [round(end, 4) for end in summary.interval],
            }
            for name, summary in report.dimensions.items()
        },
        "flaky": list(report.flaky),
        "reasons": {name: asdict(count) for name, count in report.reasons.items()},
    }
    return json.dumps(fields, indent=2)


def format_badge(report: Report) -> str:
    """Show the main checks as a shields.io endpoint badge, colored by the worst."""
    rates = {
        name: report.dimensions[name].rate
        for name in ("tool", "arguments")
        if name in report.dimensions and report.dimensions[name].graded
    }
    badge = {
        "schemaVersion": 1,
        "label": "BreakMCP",
        "message": ", ".join(f"{name} {rate:.0%}" for name, rate in rates.items())
        or "no data",
        "color": _badge_color(min(rates.values())) if rates else "lightgrey",
    }
    return json.dumps(badge, indent=2)


def _badge_color(rate: float) -> str:
    if rate >= 0.90:
        return "brightgreen"
    if rate >= 0.75:
        return "green"
    if rate >= 0.60:
        return "yellow"
    return "red"


def _single_value(traces: Sequence[Trace], key: str) -> str | None:
    values = sorted({str(value) for trace in traces if (value := trace.get(key))})
    return ", ".join(values) if values else None


def describe_fault(traces: Sequence[Trace]) -> str | None:
    faults = {
        (fault["mode"], fault.get("times"))
        for trace in traces
        if (fault := trace.get("fault")) is not None
    }
    if not faults:
        return None
    parts = [
        f"{mode} (every call)" if times is None else f"{mode} (up to {times} per tool)"
        for mode, times in sorted(faults, key=lambda item: (item[0], item[1] or 0))
    ]
    return ", ".join(parts)


def flaky_cases(
    by_case: dict[int, list[dict[str, bool | None]]], dimensions: Sequence[str]
) -> list[str]:
    flaky = []
    for number, runs in sorted(by_case.items()):
        if len(runs) < 2:
            continue
        names = [name for name in dimensions if len({run[name] for run in runs}) > 1]
        if names:
            flaky.append(f"case {number} ({', '.join(names)})")
    return flaky
