"""Build a structured report from traces, and render it for machines and badges."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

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
        scores = score_trace(trace)
        if grounded is not None:
            scores["grounded"] = grounded.get(
                trace_name(trace["case_number"], trace["repeat"])
            )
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
        fault=_describe_fault(traces),
        runs=runs,
        skipped=skipped,
        dimensions=dimensions,
        flaky=tuple(_flaky_cases(by_case, names)),
    )


def report_to_dict(report: Report) -> dict[str, Any]:
    """Serialize a Report to a stable JSON-ready dict (also used as a CI baseline)."""
    return {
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


def format_json(report: Report) -> str:
    return json.dumps(report_to_dict(report), indent=2)


def badge_dict(report: Report) -> dict[str, Any]:
    """Build a shields.io endpoint badge payload from the overall pass rate."""
    rate = report.overall
    if rate is None:
        return {
            "schemaVersion": 1,
            "label": "ToolGrade",
            "message": "no data",
            "color": "lightgrey",
        }
    return {
        "schemaVersion": 1,
        "label": "ToolGrade",
        "message": f"{rate:.0%}",
        "color": _badge_color(rate),
    }


def format_badge(report: Report) -> str:
    return json.dumps(badge_dict(report), indent=2)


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


def _describe_fault(traces: Sequence[Trace]) -> str | None:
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


def _flaky_cases(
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
