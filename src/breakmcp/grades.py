"""Grade a folder of traces and show the results."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from breakmcp.failures import find_failures
from breakmcp.report import build_report, grade_run
from breakmcp.score import Trace
from breakmcp.trace import TRACE_VERSION

MAX_EXPLAINED = 20
MARKS = {True: "pass", False: "FAIL", None: "-"}


class ScoreError(Exception):
    """Traces could not be read."""


def load_traces(folder: Path) -> list[Trace]:
    """Read every trace that `run` saved in `folder`, in case order."""
    traces = []
    for path in folder.glob("case-*-run-*.json"):
        try:
            trace = json.loads(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise ScoreError(f"could not read '{path}': {error.strerror}") from error
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ScoreError(f"'{path}' is not valid JSON: {error}") from error
        if not isinstance(trace, dict) or trace.get("version") != TRACE_VERSION:
            raise ScoreError(f"'{path}' is not a trace this BreakMCP can read")
        traces.append(trace)
    if not traces:
        raise ScoreError(f"'{folder}' has no traces")
    return sorted(traces, key=lambda trace: (trace["case_number"], trace["repeat"]))


def format_scores(
    traces: Sequence[Trace], grounded: Mapping[str, bool] | None = None
) -> str:
    """Show a row for each run, why any failed, and how many passed each check.

    `grounded` has the judge's verdict for each run it judged, by trace name.
    """
    report = build_report(traces, grounded)
    header = ["CASE", "RUN", "KIND", *(name.upper() for name in report.dimensions)]
    rows = [header]
    explained: list[str] = []
    for trace in traces:
        start = [str(trace["case_number"]), str(trace["repeat"]), trace["case"]["kind"]]
        # A crash isn't a wrong choice, so failing the agent for it would be unfair.
        if trace["error"] is not None:
            rows.append([*start, "skipped, the run failed"])
            continue
        scores = grade_run(trace, grounded)
        rows.append([*start, *(MARKS[result] for result in scores.values())])
        for failure in find_failures(trace, scores):
            detail = f" ({failure.detail})" if failure.detail else ""
            explained.append(
                f"case {start[0]} run {start[1]}: {failure.reason}{detail}"
            )

    lines = _align(rows, len(header))
    lines.append("- means the check doesn't apply, or code can't tell\n")
    if explained:
        lines += ["What went wrong:", *explained[:MAX_EXPLAINED]]
        if len(explained) > MAX_EXPLAINED:
            lines.append(f"and {len(explained) - MAX_EXPLAINED} more")
        lines.append("\nHow often:")
        lines += [
            f"{count.runs} of {count.possible} {reason}"
            for reason, count in report.reasons.items()
        ]
        lines.append("")
    for name, item in report.dimensions.items():
        if item.interval is None:
            lines.append(f"{name.capitalize()}: -")
            continue
        low, high = item.interval
        share = f"{item.passed} of {item.graded} passed"
        likely = f"{item.rate:.0%}, likely {low:.0%} to {high:.0%}"
        lines.append(f"{name.capitalize()}: {share} ({likely})")
    if report.fault:
        lines.append(f"Fault: {report.fault}")
    if report.skipped:
        lines.append(f"Failed runs skipped: {report.skipped}")
    finished = {t["case_number"] for t in traces if t["error"] is None}
    if report.runs > len(finished):
        lines.append(f"Changed between repeats: {', '.join(report.flaky) or 'none'}")
    return "\n".join(lines)


def _align(rows: Sequence[Sequence[str]], columns: int) -> list[str]:
    full = [row for row in rows if len(row) == columns]
    widths = [max(len(row[index]) for row in full) for index in range(columns)]
    return [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
        for row in rows
    ]
