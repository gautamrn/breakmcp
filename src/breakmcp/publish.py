"""Write reports for people and CI: PR comments, badges, and saved baselines."""

import argparse
import sys

from breakmcp.gate import (
    DimensionDelta,
    GateError,
    GateResult,
    check_regression,
    load_baseline,
)
from breakmcp.grades import ScoreError, load_traces
from breakmcp.judge import load_verdicts, verdicts_path
from breakmcp.report import (
    DimensionSummary,
    Report,
    build_report,
    format_badge,
    format_json,
)

# Hidden marker so GitHub Actions updates one comment instead of spamming the PR.
COMMENT_MARKER = "<!-- breakmcp-report -->"


def format_markdown(
    report: Report, gate: GateResult | None = None, name: str | None = None
) -> str:
    """Render a PR-ready Markdown report with optional baseline deltas."""
    marker = f"<!-- breakmcp-report: {name} -->" if name else COMMENT_MARKER
    heading = f"## BreakMCP Report ({name})" if name else "## BreakMCP Report"
    if gate and not gate.passed:
        heading += ": Regression Detected"
    elif report.skipped:
        heading += ": Incomplete"
    elif gate:
        heading += ": Passed"

    meta = [f"**Runs:** {report.runs}"]
    if report.server:
        meta.append(f"**Server:** `{report.server}`")
    if report.model:
        meta.append(f"**Model:** `{report.model}`")
    if report.fault:
        meta.append(f"**Fault:** `{report.fault}`")

    columns = ["Check", "Passed", "Score", "Likely range"]
    if gate:
        columns += ["Baseline", "Delta", "Status"]
    rows = [columns, ["---"] * len(columns)]
    for check in gate.deltas if gate else report.dimensions:
        summary = report.dimensions.get(check, DimensionSummary(0, 0))
        passed = f"{summary.passed}/{summary.graded}" if summary.graded else "-"
        row = [check, passed, _pct(summary.rate), _range(summary.interval)]
        if gate:
            item = gate.deltas[check]
            row += [_pct(item.baseline), _signed_pct(item.delta), _status(item)]
        rows.append(row)

    lines = [marker, heading, "", " | ".join(meta), ""]
    lines += [f"| {' | '.join(row)} |" for row in rows]
    if gate and gate.failures:
        lines += ["", "### Regressions"]
        lines += [f"- {failure}" for failure in gate.failures]
    if report.reasons:
        lines += ["", "### Why runs failed"]
        lines += [
            f"- {reason}: {count.runs} of {count.possible}"
            for reason, count in report.reasons.items()
        ]
    if report.flaky:
        lines.append(f"\n> Changed between repeats: {', '.join(report.flaky)}")
    if report.skipped:
        lines.append(f"\n> Failed runs skipped: {report.skipped}")
    return "\n".join(lines)


def run_report(options: argparse.Namespace) -> int:
    """Execute `breakmcp report` and enforce the regression gate if requested."""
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
    elif options.format == "badge":
        output = format_badge(report)
    else:
        output = format_markdown(report, gate, options.name)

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


def _range(interval: tuple[float, float] | None) -> str:
    return "-" if interval is None else f"{interval[0]:.0%} to {interval[1]:.0%}"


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
