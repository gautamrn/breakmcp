"""Compare reports against a baseline, enforce gates, and format PR comments."""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from toolgrade.grades import ScoreError, format_scores, load_traces
from toolgrade.judge import load_verdicts, verdicts_path
from toolgrade.report import (
    REPORT_VERSION,
    DimensionSummary,
    Report,
    build_report,
    format_badge,
    format_json,
)
from toolgrade.score import DIMENSIONS

DEFAULT_MAX_DROP = 0.05
# Hidden marker so GitHub Actions updates one comment instead of spamming the PR.
COMMENT_MARKER = "<!-- toolgrade-report -->"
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


def format_markdown(report: Report, gate: GateResult | None = None) -> str:
    """Render a PR-ready Markdown report with optional baseline deltas."""
    if gate is None:
        heading = "## ToolGrade Report"
    elif gate.passed:
        heading = "## ToolGrade Report — Passed"
    else:
        heading = "## ToolGrade Report — Regression Detected"

    meta = [f"**Runs:** {report.runs}"]
    if report.overall is not None:
        meta.append(f"**Overall:** {report.overall:.0%}")
    if report.server:
        meta.append(f"**Server:** `{report.server}`")
    if report.model:
        meta.append(f"**Model:** `{report.model}`")
    if report.fault:
        meta.append(f"**Fault:** `{report.fault}`")

    lines = [COMMENT_MARKER, heading, "", " | ".join(meta), ""]
    if gate is None:
        lines += [
            "| Dimension | Passed | Score |",
            "| --- | --- | --- |",
        ]
        for name, summary in report.dimensions.items():
            passed = f"{summary.passed}/{summary.graded}" if summary.graded else "-"
            lines.append(f"| {name} | {passed} | {_pct(summary.rate)} |")
    else:
        lines += [
            "| Dimension | Passed | Score | Baseline | Delta | Status |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for name, item in gate.deltas.items():
            summary = report.dimensions.get(name, DimensionSummary(0, 0))
            passed = f"{summary.passed}/{summary.graded}" if summary.graded else "-"
            status = _status(item)
            lines.append(
                f"| {name} | {passed} | {_pct(item.current)} | "
                f"{_pct(item.baseline)} | {_signed_pct(item.delta)} | {status} |"
            )

    if gate and gate.failures:
        lines += ["", "### Regressions"]
        lines += [f"- {failure}" for failure in gate.failures]
    if report.flaky:
        lines.append(f"\n> Changed between repeats: {', '.join(report.flaky)}")
    if report.skipped:
        lines.append(f"\n> Failed runs skipped: {report.skipped}")
    return "\n".join(lines)


def run_report(options: argparse.Namespace) -> int:
    """Execute `toolgrade report` and enforce the regression gate if requested."""
    traces = load_traces(options.traces)
    grounded = None
    if options.judge_model:
        verdicts = load_verdicts(verdicts_path(options.traces, options.judge_model))
        if not verdicts:
            raise ScoreError(
                f"no saved verdicts for '{options.judge_model}' in '{options.traces}'"
            )
        grounded = {name: verdict.grounded for name, verdict in verdicts.items()}

    report = build_report(traces, grounded)
    gate = (
        check_regression(report, load_baseline(options.baseline), options.max_drop)
        if options.baseline
        else None
    )

    if options.format == "json":
        output = format_json(report)
    elif options.format == "markdown":
        output = format_markdown(report, gate)
    elif options.format == "badge":
        output = format_badge(report)
    else:
        output = format_scores(traces, grounded)

    if options.out:
        try:
            options.out.parent.mkdir(parents=True, exist_ok=True)
            options.out.write_text(output + "\n", encoding="utf-8")
        except OSError as error:
            raise GateError(
                f"could not write report to '{options.out}': {error.strerror}"
            ) from error
    else:
        print(output)

    if gate and not gate.passed:
        for failure in gate.failures:
            print(f"regression: {failure}", file=sys.stderr)
        return 1
    return 0


def _pct(rate: float | None) -> str:
    return "-" if rate is None else f"{rate:.0%}"


def _signed_pct(delta: float | None) -> str:
    if delta is None:
        return "-"
    if abs(delta) < 1e-9:
        return "0%"
    return f"{delta:+.0%}"


def _status(item: DimensionDelta) -> str:
    if item.regressed:
        return "FAIL"
    if item.advisory:
        return "advisory"
    return "pass" if item.current is not None else "-"
