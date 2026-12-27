"""Build a structured report from traces, and render it for machines and badges."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from toolgrade.score import DIMENSIONS, Trace, score_trace
from toolgrade.trace import trace_name

# Increase this when the JSON report structure breaks old baselines.
REPORT_VERSION = 1


@dataclass(frozen=True)
class DimensionSummary:
    """Pass/graded counts for one scoring dimension."""

    passed: int
    graded: int

    @property
    def rate(self) -> float | None:
        return self.passed / self.graded if self.graded else None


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

    @property
    def overall(self) -> float | None:
        passed = sum(summary.passed for summary in self.dimensions.values())
        graded = sum(summary.graded for summary in self.dimensions.values())
        return passed / graded if graded else None


def grade_run(
    trace: Trace, grounded: Mapping[str, bool] | None = None
) -> dict[str, bool | None]:
    """Score one run, adding the judge's verdict if there are verdicts."""
    scores = score_trace(trace)
    if grounded is not None:
        name = trace_name(trace["case_number"], trace["repeat"])
        scores["grounded"] = grounded.get(name)
    return scores


def build_report(
    traces: Sequence[Trace], grounded: Mapping[str, bool] | None = None
) -> Report:
    """Aggregate every non-crashed trace into one Report."""
    names = DIMENSIONS if grounded is None else (*DIMENSIONS, "grounded")
    totals = {name: Counter[bool | None]() for name in names}
    by_case: dict[int, list[dict[str, bool | None]]] = {}
    runs = skipped = 0

    for trace in traces:
        if trace["error"] is not None:
            skipped += 1
            continue
        runs += 1
        scores = grade_run(trace, grounded)
        for name, result in scores.items():
            totals[name][result] += 1
        by_case.setdefault(trace["case_number"], []).append(scores)

    dimensions = {
        name: DimensionSummary(
            passed=totals[name][True],
            graded=totals[name][True] + totals[name][False],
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
    )


def format_json(report: Report) -> str:
    """Show a report as JSON, which can be saved as a baseline."""
    fields = {
        "version": report.version,
        "server": report.server,
        "model": report.model,
        "fault": report.fault,
        "runs": report.runs,
        "skipped": report.skipped,
        "overall": None if report.overall is None else round(report.overall, 4),
        "dimensions": {
            name: {
                "passed": summary.passed,
                "graded": summary.graded,
                "rate": None if summary.rate is None else round(summary.rate, 4),
            }
            for name, summary in report.dimensions.items()
        },
        "flaky": list(report.flaky),
    }
    return json.dumps(fields, indent=2)


def format_badge(report: Report) -> str:
    """Show the overall pass rate as a shields.io endpoint badge."""
    rate = report.overall
    badge = {
        "schemaVersion": 1,
        "label": "ToolGrade",
        "message": "no data" if rate is None else f"{rate:.0%}",
        "color": "lightgrey" if rate is None else _badge_color(rate),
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
