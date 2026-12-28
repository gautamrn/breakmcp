"""Attempt many cases in a row, within a spending limit."""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from breakmcp.cases import Case, CaseError
from breakmcp.connect import ConnectError, UnavailableError
from breakmcp.models import PRICES, Model, ModelError, Reply, ToolResult
from breakmcp.sandbox import SandboxError
from breakmcp.trace import Run, format_cost, format_run

# This many failures in a row mean that something is down, so trying more is a waste.
# Crashes in the same tool count once, since the server's other tools may work.
MAX_FAILURES_IN_A_ROW = 3


class BudgetError(Exception):
    """The spending limit was reached, or can't be enforced."""


class Budget:
    """Stops all runs together once they have spent the limit, in dollars."""

    def __init__(self, limit: float, model: str) -> None:
        if model not in PRICES and limit != float("inf"):
            raise BudgetError(
                f"the price of '{model}' is unknown, so spending can't be limited; "
                "add --max-cost inf to run without a limit"
            )
        self.limit = limit
        self.spent = 0.0
        self.priced = model in PRICES

    def check(self) -> None:
        """Raise BudgetError if the limit has been spent."""
        if self.spent >= self.limit:
            raise BudgetError(
                f"stopped at the spending limit of ${self.limit:g}; "
                "raise it with --max-cost"
            )

    def guard(self, model: Model) -> Model:
        """Check the limit before each request, so only the last can go over it."""

        async def send(message: str | Sequence[ToolResult]) -> Reply:
            self.check()
            reply = await model(message)
            self.spent += reply.usage.cost or 0
            return reply

        return send


@dataclass(frozen=True)
class Job:
    """One attempt at one case."""

    number: int
    case: Case
    repeat: int


def plan_jobs(cases: Sequence[Case], number: int | None, repeats: int) -> list[Job]:
    """List the attempts to make at one case, or at all of them.

    Every case is attempted once before any is repeated, so stopping early still
    leaves results for as many cases as possible.
    """
    if number is not None and not 1 <= number <= len(cases):
        raise CaseError(f"there is no case {number}; the file has {len(cases)}")
    return [
        Job(position, case, repeat)
        for repeat in range(1, repeats + 1)
        for position, case in enumerate(cases, start=1)
        if number in (None, position)
    ]


class View(Protocol):
    """Shows a batch to the user as it goes."""

    def start(self, jobs: Sequence[Job]) -> None: ...
    def begin(self, job: Job) -> None: ...
    def finish(self, position: int, job: Job, run: Run, path: Path) -> None: ...
    def stop(self, runs: Sequence[Run], jobs: Sequence[Job], folder: Path) -> None: ...


class PlainView:
    """Prints a line for each run, or everything if there's only one."""

    def start(self, jobs: Sequence[Job]) -> None:
        self.total = len(jobs)

    def begin(self, job: Job) -> None:
        if self.total == 1:
            print(
                f"Case {job.number} ({job.case.kind}): {job.case.intent}\n", flush=True
            )

    def finish(self, position: int, job: Job, run: Run, path: Path) -> None:
        if self.total == 1:
            print(f"{format_run(run)}\nTrace: {path}")
            return
        title = f"[{position}/{self.total}] case {job.number} ({job.case.kind})"
        print(f"{title}: {_summarize(run)}", flush=True)

    def stop(self, runs: Sequence[Run], jobs: Sequence[Job], folder: Path) -> None:
        if not runs or self.total == 1:
            return
        costs = [run.totals()["cost"] for run in runs]
        failed = sum(run.error is not None for run in runs)
        print(f"\n{len(runs)} of {len(jobs)} runs saved to {folder}")
        print(f"Failed: {failed}")
        print(f"Cost: {format_cost(None if None in costs else sum(costs))}")


def run_batch(
    jobs: Sequence[Job],
    attempt: Callable[[Job, Run], None],
    save: Callable[[Job, Run], Path],
    view: View | None = None,
) -> int:
    """Attempt every job, saving and showing each. Returns how many failed.

    One broken run doesn't stop the others, but a problem that would break them all
    does.
    """
    view = view or PlainView()
    view.start(jobs)
    folder = Path()
    runs: list[Run] = []
    failed = 0
    causes: set[str | int] = set()
    try:
        for position, job in enumerate(jobs, start=1):
            view.begin(job)
            run = Run()
            fatal: BaseException | None = None
            try:
                attempt(job, run)
                causes.clear()
            except (BudgetError, KeyboardInterrupt) as error:
                run.error = str(error) or "interrupted"
                fatal = error
            except (ConnectError, ModelError, SandboxError) as error:
                run.error = str(error)
                crashed = isinstance(error, ConnectError) and run.rounds
                if isinstance(error, UnavailableError):
                    crashed = False  # The other tools won't work either.
                causes.add(str(error) if crashed else position)
                never_started = position == 1 and not run.rounds
                if (
                    len(jobs) == 1
                    or never_started
                    or len(causes) == MAX_FAILURES_IN_A_ROW
                ):
                    fatal = error
            failed += run.error is not None
            if run.rounds or fatal is None:
                path = save(job, run)
                folder = path.parent
                runs.append(run)
                view.finish(position, job, run, path)
            if fatal is not None:
                raise fatal
    finally:
        view.stop(runs, jobs, folder)
    return failed


def _summarize(run: Run) -> str:
    if run.error is not None:
        return f"FAILED: {run.error}"
    totals = run.totals()
    cost = format_cost(totals["cost"])
    return f"{name_calls(run)} ({totals['seconds']:.1f}s, {cost})"


def name_calls(run: Run) -> str:
    counts = Counter(step.call.name for step in run.steps)
    calls = [f"{name} x{n}" if n > 1 else name for name, n in counts.items()]
    shown = ", ".join(calls) or "no calls"
    if run.answer is None and run.error is None:
        shown += ", never answered"
    return shown
