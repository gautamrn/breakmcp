"""The `run` command: let a model attempt every case, and save what happened."""

import argparse
import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from mcp import Tool

from breakmcp.batch import Job, plan_jobs, run_batch
from breakmcp.budget import Budget
from breakmcp.cases import CaseError, load_cases
from breakmcp.faults import FaultError, FaultPlan
from breakmcp.keys import load_keys
from breakmcp.live import LiveView
from breakmcp.models import Model
from breakmcp.provenance import describe_settings, unfinished_jobs
from breakmcp.providers import connect_model
from breakmcp.run import run_request
from breakmcp.safety import guard_writes
from breakmcp.screen import terminal
from breakmcp.servers import Server, hide_in_file, secrets_of
from breakmcp.trace import Run, new_trace_folder, save_trace
from breakmcp.workspace import tools_of


def run_cases(options: argparse.Namespace, server: Server) -> int:
    # Check everything that's free before making paid API calls.
    if options.fault_times and not options.fault:
        raise FaultError("--fault-times requires --fault")
    fault = FaultPlan(options.fault, options.fault_times) if options.fault else None
    cases = load_cases(options.cases)
    jobs = plan_jobs(cases, options.case, options.repeat)
    Budget(options.max_cost, options.model)  # Before asking for a key.
    # Check the server before asking for a key.
    tools = tools_of(server, options.files, options.timeout)
    _check_tool_names(jobs, tools)
    # If every call gets a fault, none of them reaches the server.
    if fault is None or fault.times is not None:
        guard_writes(tools, None, options.files, options.allow_writes)
    options.model = load_keys(options.model)
    budget = Budget(options.max_cost, options.model)
    connect_model(options.model, [])  # Fails now if there's no API key.
    settings = describe_settings(
        options.model, cases, server, options.files, options.timeout, fault
    )
    if options.resume:
        planned = len(jobs)
        jobs = unfinished_jobs(jobs, options.resume, settings)
        print(f"{planned - len(jobs)} of {planned} runs are already done")
        if not jobs:
            return 0
    traces = options.resume or new_trace_folder(options.traces)
    failed = attempt_jobs(jobs, options, server, budget, settings, traces, fault)
    return 1 if failed else 0


def _check_tool_names(jobs: Sequence[Job], tools: Sequence[Tool]) -> None:
    """Raise CaseError for a tool that doesn't exist, since the agent can't call it."""
    names = {tool.name for tool in tools}
    for job in jobs:
        case = job.case
        wanted = {part.tool for answer in case.answers for part in answer}
        wanted |= {case.expected_tool} if case.expected_tool else set()
        if missing := sorted(wanted - names):
            raise CaseError(
                f"case {job.number} needs '{missing[0]}', but the server has no such "
                "tool; fix the case, or remove it"
            )


def attempt_jobs(
    jobs: Sequence[Job],
    options: argparse.Namespace,
    server: Server,
    budget: Budget,
    settings: dict[str, Any],
    traces: Path,
    fault: FaultPlan | None = None,
    scores_follow: bool = False,
) -> int:
    """Let the model attempt each job, saving to `traces`. Returns how many failed."""
    secrets = secrets_of(server)

    def start_model(tools: Sequence[Tool], instructions: str | None) -> Model:
        opening = json.dumps([t.model_dump(mode="json") for t in tools])
        model = connect_model(options.model, tools, instructions)
        return budget.guard(model, opening + (instructions or ""))

    def save(job: Job, run: Run) -> Path:
        return save_trace(
            run,
            job.case,
            job.number,
            job.repeat,
            options.model,
            traces,
            settings,
            secrets,
        )

    # With many runs, the server's messages would bury the results.
    path = traces / "server.log"
    log = path.open("a", encoding="utf-8") if len(jobs) > 1 else None

    def attempt(job: Job, run: Run) -> None:
        # Only the request is passed on, so the model can't see the answer key.
        request = job.case.intent
        asyncio.run(
            run_request(
                request,
                server,
                options.files,
                start_model,
                options.timeout,
                run,
                log,
                fault,
            )
        )

    # A single run shows its calls and answer instead of a progress bar.
    console = terminal() if len(jobs) > 1 else None
    view = LiveView(console, scores_follow) if console else None
    try:
        return run_batch(jobs, attempt, save, view)
    finally:
        if log:
            log.close()
            hide_in_file(path, secrets)
