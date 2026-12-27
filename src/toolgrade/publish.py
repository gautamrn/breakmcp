"""Write reports for people and CI: PR comments, badges, and saved baselines."""

import argparse
import sys

from toolgrade.gate import (
    DimensionDelta,
    GateError,
    GateResult,
    check_regression,
    load_baseline,
)
from toolgrade.grades import ScoreError, format_scores, load_traces
from toolgrade.judge import load_verdicts, verdicts_path
from toolgrade.report import (
    DimensionSummary,
    Report,
    build_report,
    format_badge,
    format_json,
)

# Hidden marker so GitHub Actions updates one comment instead of spamming the PR.
COMMENT_MARKER = "<!-- toolgrade-report -->"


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
