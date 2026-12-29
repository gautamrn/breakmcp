"""Show a batch of runs as it happens, grading each one when it lands."""

import json
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.table import Table
from rich.text import Text

from breakmcp.batch import Job, name_calls
from breakmcp.clean import clean
from breakmcp.failures import find_failures
from breakmcp.report import grade_run
from breakmcp.screen import ACCENT, docs_line
from breakmcp.trace import Run, format_cost

PASSED, FAILED, UNSURE, CRASHED = "passed", "failed", "can't tell", "crashed"
MARKS = {
    PASSED: ("✓", "green"),
    FAILED: ("✗", "bold red"),
    UNSURE: ("?", "yellow"),
    CRASHED: ("!", "bold yellow"),
}


class LiveView:
    def __init__(self, console: Console, scores_follow: bool = False) -> None:
        self.console = console
        # Whether the scorecard comes next, so there's no need to say how to get it.
        self.scores_follow = scores_follow
        self.outcomes: Counter[str] = Counter()
        self.spent = 0.0
        self.progress = Progress(
            SpinnerColumn(style=ACCENT),
            BarColumn(24, complete_style=ACCENT, finished_style="green"),
            TextColumn("{task.completed}/{task.total}"),
            TextColumn("[dim]${task.fields[spent]:.4f}[/]"),
            TextColumn("{task.fields[request]}", markup=False, style="dim"),
            console=console,
            transient=True,
        )

    def start(self, jobs: Sequence[Job]) -> None:
        self.console.print()
        self.task = self.progress.add_task("", total=len(jobs), spent=0.0, request="")
        self.progress.start()

    def begin(self, job: Job) -> None:
        request = " ".join(job.case.intent.split())
        shown = request if len(request) <= 40 else f"{request[:39]}…"
        self.progress.update(self.task, request=shown)

    def finish(self, position: int, job: Job, run: Run, path: Path) -> None:
        outcome, reasons = _grade(run, path)
        self.outcomes[outcome] += 1
        totals = run.totals()
        self.spent += totals["cost"] or 0
        mark, style = MARKS[outcome]
        row = Table.grid(padding=(0, 1), expand=True)
        for width in (1, 8, 12):
            row.add_column(width=width, no_wrap=True)
        row.add_column(ratio=1, no_wrap=True, overflow="ellipsis")
        row.add_column(justify="right", no_wrap=True)
        row.add_row(
            Text(mark, style=style),
            Text(f"case {job.number}"),
            Text(job.case.kind, style="dim"),
            Text(name_calls(run)),
            Text(f"{totals['seconds']:.1f}s", style="dim"),
        )
        self.console.print(row)
        for reason in reasons:
            self.console.print(Text(f"    {reason}", style=style.split()[-1]))
        self.progress.update(self.task, completed=position, spent=self.spent)

    def stop(self, runs: Sequence[Run], jobs: Sequence[Job], folder: Path) -> None:
        self.progress.stop()
        if not runs:
            return
        counts = [
            Text(f"{self.outcomes[name]} {name}", style=style)
            for name, (_, style) in MARKS.items()
            if self.outcomes[name]
        ]
        costs = [run.totals()["cost"] for run in runs]
        cost = format_cost(None if None in costs else sum(costs))
        lines = [
            Text("   ").join(counts),
            Text(f"{len(runs)} of {len(jobs)} runs, {cost}", style="dim"),
        ]
        if self.scores_follow:
            lines.append(Text(f"Saved in {folder}", style="dim"))
        else:
            command = (f"breakmcp score {folder}", ACCENT)
            lines += [Text.assemble("\nSee why  ", command), docs_line()]
        style = "red" if self.outcomes[FAILED] else "green"
        title = Text("Done" if len(runs) == len(jobs) else "Stopped early", "bold")
        body = Text("\n").join(lines)
        self.console.print()
        self.console.print(
            Panel(body, title=title, title_align="left", border_style=style)
        )


def _grade(run: Run, path: Path) -> tuple[str, list[str]]:
    """Grade the saved trace, so this agrees with what `score` says later."""
    if run.error is not None:
        return CRASHED, [clean(run.error)]
    trace = json.loads(path.read_text(encoding="utf-8"))
    scores = grade_run(trace)
    failures = find_failures(trace, scores)
    if failures:
        return FAILED, [failure.reason for failure in failures]
    return UNSURE if scores["tool"] is None else PASSED, []
