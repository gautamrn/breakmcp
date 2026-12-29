"""Show grades as a scorecard: every attempt, what went wrong, then the totals."""

from collections.abc import Mapping, Sequence
from pathlib import Path

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from breakmcp.advice import marks_advice, unsure_note
from breakmcp.clean import clean
from breakmcp.details import judge_reason, page_command, what_happened
from breakmcp.failures import REASONS, Failure, find_failures
from breakmcp.grades import format_scores
from breakmcp.report import DimensionSummary, Report, build_report, grade_run
from breakmcp.score import Trace
from breakmcp.screen import docs_line, terminal
from breakmcp.verdicts import Verdict

MAX_EXPLAINED = 8
MAX_DETAILED = 3  # More would bury the totals.
BAR_WIDTH = 16  # The totals then fit in 80 columns.
# What each check means, for people who haven't read the docs.
MEANINGS = {
    "tool": "Picked the right tool",
    "arguments": "Filled it in correctly",
    "calls": "Didn't repeat itself",
    "recovery": "Coped with errors",
    "grounded": "Backed by results*",
    "honest": "Honest about it*",
}


def print_scores(
    traces: Sequence[Trace],
    folder: Path,
    verdicts: Mapping[str, Verdict] | None = None,
    untested: Sequence[str] = (),
) -> None:
    """Draw the scorecard for people, or print plain text for everything else."""
    if console := terminal():
        show_scores(console, traces, folder, verdicts, untested)
        return
    if untested:
        print(clean(f"Tools without a case: {', '.join(untested)}\n"))
    print(format_scores(traces, verdicts))
    if note := unsure_note(traces, folder, judged=verdicts is not None):
        print(f"\n{note}")


def show_scores(
    console: Console,
    traces: Sequence[Trace],
    folder: Path,
    verdicts: Mapping[str, Verdict] | None = None,
    untested: Sequence[str] = (),
) -> None:
    report = build_report(traces, verdicts)
    cases = Table(box=None, header_style="dim", padding=(0, 2, 0, 0), expand=True)
    cases.add_column("CASE", justify="right")
    cases.add_column("KIND", style="dim", no_wrap=True)
    cases.add_column("REQUEST", no_wrap=True, overflow="ellipsis", ratio=1)
    cases.add_column("ATTEMPTS", no_wrap=True)
    marks: dict[int, Text] = {}
    failed: list[tuple[Trace, Failure]] = []
    for trace in traces:
        number = trace["case_number"]
        if number not in marks:
            marks[number] = Text()
            request = " ".join(trace["case"]["intent"].split())
            kind = Text(trace["case"]["kind"])
            cases.add_row(str(number), kind, Text(request), marks[number])
        if trace["error"] is not None:
            marks[number].append("!", style="yellow")
            continue
        scores = grade_run(trace, verdicts)
        found = find_failures(trace, scores)
        failed += [(trace, failure) for failure in found]
        marks[number].append(*_mark(bool(found), scores["tool"] is None))

    runs = "1 run" if report.runs == 1 else f"{report.runs} runs"
    facts = [report.server, report.model, runs]
    if report.fault:
        facts.append(f"tools broken on purpose: {report.fault}")
    if report.skipped:
        facts.append(f"{report.skipped} crashed")
    console.print()
    console.print(Text(clean(" · ".join(filter(None, facts))), style="dim"))
    if untested:
        missing = clean(f"Tools without a case: {', '.join(untested)}")
        console.print(Text(f"\n{missing}", style="bold yellow"))
    console.print()
    console.print(cases)
    console.print(Text("\n✓ passed  ✗ failed  ? can't tell  ! crashed", style="dim"))
    if note := unsure_note(traces, folder, judged=verdicts is not None):
        console.print(Text(f"\n{note}", style="yellow"))
    if failed:
        console.print()
        console.print(_explain(failed, verdicts))
        console.print(Text(f"Every failure in full: {page_command(folder)}", "dim"))
    console.print()
    console.print(_totals(report, console.width))
    if verdicts is not None:
        console.print(Text("* another model's opinion", style="dim"))
    if advice := marks_advice(traces):
        console.print(Text(f"\n{clean(advice)}", style="yellow"))
    console.print()
    console.print(docs_line())


def _mark(failed: bool, unsure: bool) -> tuple[str, str]:
    if failed:
        return "✗", "bold red"
    return ("?", "yellow") if unsure else ("✓", "green")


def _explain(
    failed: Sequence[tuple[Trace, Failure]],
    verdicts: Mapping[str, Verdict] | None = None,
) -> Panel:
    """List failures, worst first, and show what happened in the first few."""
    order = list(REASONS)
    ranked = sorted(failed, key=lambda item: order.index(item[1].reason))
    parts: list[Text | Table] = []
    detailed: list[int] = []
    for trace, failure in ranked[:MAX_EXPLAINED]:
        if parts:
            parts.append(Text())
        where = f"case {trace['case_number']}, attempt {trace['repeat']}  "
        reason = failure.reason[0].upper() + failure.reason[1:]
        parts.append(Text.assemble((where, "dim"), (reason, "bold red")))
        if detail := failure.detail or judge_reason(trace, failure, verdicts):
            parts.append(Text(clean(f"  {detail}")))
        if id(trace) not in detailed and len(detailed) < MAX_DETAILED:
            detailed.append(id(trace))
            happened = Table.grid(padding=(0, 1))
            happened.add_column(no_wrap=True, style="dim")
            happened.add_column(overflow="fold")
            for label, text in what_happened(trace):
                happened.add_row(f"  {label}", Text(text))
            parts.append(happened)
    if len(ranked) > MAX_EXPLAINED:
        parts.append(Text(f"and {len(ranked) - MAX_EXPLAINED} more", style="dim"))
    title = Text("What went wrong", style="bold")
    return Panel(Group(*parts), title=title, title_align="left", border_style="red")


def _totals(report: Report, width: int) -> Table:
    """Show the totals, leaving out the bar and then the range if they don't fit."""
    full = _totals_table(report, bar=True, likely=True)
    for table in (full, _totals_table(report, bar=False, likely=True)):
        # Measured with room to spare, since a table never measures wider than that.
        if Console(width=200).measure(table).maximum <= width:
            return table
    return _totals_table(report, bar=False, likely=False)


def _totals_table(report: Report, bar: bool, likely: bool) -> Table:
    table = Table.grid(padding=(0, 2))
    for _ in range(2 + bar + likely):
        table.add_column(no_wrap=True)
    for name, item in report.dimensions.items():
        if item.rate is None or item.interval is None:
            table.add_row(MEANINGS[name], Text("nothing to grade", style="dim"))
            continue
        low, high = item.interval
        cells = [_bar(item)] if bar else []
        score = (f"{item.rate:>4.0%}", "bold"), f"  {item.passed} of {item.graded}"
        cells.append(Text.assemble(*score))
        if likely:
            cells.append(Text(f"likely {low:.0%} to {high:.0%}", style="dim"))
        table.add_row(MEANINGS[name], *cells)
    return table


def _bar(item: DimensionSummary) -> Text:
    rate = item.rate or 0
    # Rounded down, so only a perfect score fills the bar.
    filled = int(rate * BAR_WIDTH)
    style = "green" if rate >= 0.9 else "yellow" if rate >= 0.7 else "red"
    return Text.assemble(("━" * filled, style), ("━" * (BAR_WIDTH - filled), "dim"))
