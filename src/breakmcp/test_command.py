"""The `test` command: write cases if there are none, run them, and show the scores."""

import argparse
import asyncio
import textwrap
from collections.abc import Sequence
from pathlib import Path

from mcp import StdioServerParameters, Tool

from breakmcp.audit import verify_keys
from breakmcp.batch import plan_jobs
from breakmcp.budget import Budget
from breakmcp.cases import Case, CaseError, load_cases, save_cases
from breakmcp.faults import FaultError, FaultPlan
from breakmcp.generate import case_writer
from breakmcp.generate_command import fill_case_file
from breakmcp.grades import load_traces
from breakmcp.introspect import is_deprecated
from breakmcp.keys import load_keys
from breakmcp.problems import case_problems
from breakmcp.provenance import describe_settings
from breakmcp.providers import connect_model
from breakmcp.review import unfair_reason
from breakmcp.run_command import attempt_jobs
from breakmcp.safety import guard_writes
from breakmcp.samples import samples_for
from breakmcp.sandbox import SandboxError, describe_files
from breakmcp.scorecard import print_scores
from breakmcp.screen import working
from breakmcp.servers import Server
from breakmcp.trace import format_cost, new_trace_folder
from breakmcp.workspace import tools_of


# Not named test_..., which pytest would take for a test.
def run_test(options: argparse.Namespace, server: Server) -> int:
    path = options.cases
    # Check everything that's free before making paid API calls.
    if options.files and not isinstance(server, StdioServerParameters):
        raise SandboxError("--files only works with a server that BreakMCP starts")
    if not path.parent.is_dir():
        raise CaseError(f"there is no folder '{path.parent}'")
    if options.fault_times and not options.fault:
        raise FaultError("--fault-times requires --fault")
    fault = FaultPlan(options.fault, options.fault_times) if options.fault else None
    Budget(options.max_cost, options.model)  # Before asking for a key.
    if options.files:
        describe_files(options.files)
    # Check the server before asking for a key.
    tools = tools_of(server, options.files, options.timeout)
    # Writing cases tries their answer keys on the real server, fault or not.
    if not path.exists() or fault is None or fault.times is not None:
        guard_writes(tools, None, options.files, options.allow_writes)
    options.model = load_keys(options.model)
    # Writing the cases and running them share one limit.
    budget = Budget(options.max_cost, options.model)
    connect_model(options.model, [])  # Fails now if there's no API key.

    if path.exists():
        print(f"Using the cases in {path}")
    else:
        write_fair_cases(options, server, tools, budget)
    cases = load_cases(path)
    outdated = find_outdated(cases, tools, path)
    jobs = [
        job
        for job in plan_jobs(cases, None, options.repeat)
        if job.number not in outdated
    ]
    settings = describe_settings(
        options.model, cases, server, options.files, options.timeout, fault
    )
    folder = new_trace_folder(options.traces)
    try:
        failed = attempt_jobs(
            jobs, options, server, budget, settings, folder, fault, scores_follow=True
        )
    finally:
        # Even if it stopped early, the finished runs were paid for, so show them.
        if any(folder.glob("case-*-run-*.json")):
            untested = _untested(cases, outdated, tools)
            print_scores(load_traces(folder), folder, untested=untested)
            _print_gaps(outdated, path)
    return 1 if failed else 0


def write_fair_cases(
    options: argparse.Namespace, server: Server, tools: Sequence[Tool], budget: Budget
) -> None:
    """Write a case file, leaving out the cases whose answer key fails.

    This only happens once. Checking the keys on every run would leave out the cases
    for a tool that broke later, and so hide the problem.
    """
    path = options.cases
    # Has another name until it's finished, so that a half-written file isn't used.
    partial = path.with_name(f"{path.stem}.partial{path.suffix}")
    done = load_cases(partial) if partial.exists() else []
    files = describe_files(options.files) if options.files else None
    samples = samples_for(server, tools, options.timeout, files)
    writer = case_writer(options.model, files, budget, *samples)
    fill_case_file(partial, done, tools, writer, "run this again to write the rest")
    print(f"Cost: {format_cost(budget.spent if budget.priced else None)}")

    cases = load_cases(partial)
    with working("Trying each answer key on the server..."):
        flags = asyncio.run(verify_keys(cases, server, options.files, options.timeout))
    unfair = {n: unfair_reason(case) for n, case in enumerate(cases, start=1)}
    reasons = {number: reason for number, reason in unfair.items() if reason}
    reasons |= {flag.number: flag.reason for flag in flags}
    if flags and len(flags) == sum(bool(case.answers) for case in cases):
        raise CaseError(
            f"every answer key failed, so the server may need a key, or be broken. "
            f"The first: {flags[0].reason}. Fix that and run this again, or edit the "
            f"cases in '{partial}'"
        )
    numbered = list(enumerate(cases, start=1))
    flagged = [case for number, case in numbered if number in reasons]
    if flagged:
        print(f"{len(flagged)} of {len(cases)} cases left out:")
        why = [reasons[number] for number in sorted(reasons)]
        for case, reason in zip(flagged, why, strict=True):
            print(f"  {textwrap.shorten(case.intent, 60, placeholder='...')}")
            print(f"    {reason}")
        save_cases(flagged, _flagged_path(path), why)
    else:
        _flagged_path(path).unlink(missing_ok=True)  # From an earlier case file.
    save_cases([case for number, case in numbered if number not in reasons], path)
    partial.unlink()
    print(f"{len(cases) - len(flagged)} cases saved to {path}")


def find_outdated(cases: Sequence[Case], tools: Sequence[Tool], path: Path) -> set[int]:
    """Find the cases that no longer fit the server's tools, and say why."""
    names = {tool.name for tool in tools}
    expected = {case.expected_tool for case in cases if case.expected_tool}
    if expected and not expected & names:
        raise CaseError(
            f"'{path}' seems to be for another server, since this one has none of its "
            "tools; choose another file with --cases"
        )
    outdated = set()
    for number, case in enumerate(cases, start=1):
        if problems := case_problems(case, tools):
            print(
                f"skipping case {number}, which is out of date: {'; '.join(problems)}"
            )
            outdated.add(number)
    if len(outdated) == len(cases):
        raise CaseError(f"every case in '{path}' is out of date")
    return outdated


def _untested(
    cases: Sequence[Case], outdated: set[int], tools: Sequence[Tool]
) -> list[str]:
    """Name the tools that the scores don't cover."""
    # A missing_info case never uses its tool, so it doesn't count.
    tested = {
        case.expected_tool
        for number, case in enumerate(cases, start=1)
        if number not in outdated and case.kind != "missing_info"
    }
    return [t.name for t in tools if t.name not in tested and not is_deprecated(t)]


def _print_gaps(outdated: set[int], path: Path) -> None:
    """Say which cases were left out, so the scores don't look better than they are."""
    print()
    if outdated:
        print(f"Out-of-date cases skipped: {len(outdated)}. Fix them in {path}")
    flagged = _flagged_path(path)
    if flagged.exists():
        print(f"Some cases were left out, for the reasons in {flagged}")
        print("Each is either an unfair test or a bug in your server.")


def _flagged_path(path: Path) -> Path:
    return path.with_name(f"{path.stem}.flagged{path.suffix}")
