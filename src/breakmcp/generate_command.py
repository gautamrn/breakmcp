"""The `generate` command: write a case file, saving each case as it's written."""

import argparse
import asyncio
from collections.abc import Sequence
from itertools import count
from pathlib import Path

from mcp import Tool

from breakmcp.budget import Budget, BudgetError
from breakmcp.cases import Case, CaseError, append_case, load_cases
from breakmcp.connect import fetch_tools
from breakmcp.generate import (
    CaseWriter,
    GenerateError,
    case_writer,
    generate_cases,
)
from breakmcp.introspect import is_deprecated
from breakmcp.keys import load_keys
from breakmcp.models import ModelError
from breakmcp.plans import CasePlan, plan_cases, remaining_plans
from breakmcp.review import review_hints
from breakmcp.samples import samples_for
from breakmcp.sandbox import describe_files
from breakmcp.screen import working
from breakmcp.servers import Server
from breakmcp.trace import format_cost


def write_cases(options: argparse.Namespace, server: Server) -> int:
    path, model = options.out, options.model
    # Check everything that's free before making paid API calls.
    if path.exists() and not options.resume:
        raise CaseError(
            f"'{path}' already exists; choose another name, or add --resume to finish it"
        )
    if not path.parent.is_dir():
        raise CaseError(f"there is no folder '{path.parent}'")
    done = load_cases(path) if path.exists() else []
    files = describe_files(options.files) if options.files else None
    Budget(options.max_cost, model)  # Before asking for a key.
    tools = asyncio.run(fetch_tools(server, options.timeout))
    model = load_keys(model)
    budget = Budget(options.max_cost, model)
    samples = samples_for(server, tools, options.timeout, files)
    writer = case_writer(model, files, budget, *samples)
    print(f"Writing cases with {model}...")
    saved, skipped = fill_case_file(
        path, done, tools, writer, "add --resume to write the rest"
    )
    for hint in review_hints(load_cases(path)):
        print(f"review {hint}")
    print(f"{saved} cases saved to {path}, {skipped} skipped")
    print(f"Cost: {format_cost(budget.spent if budget.priced else None)}")
    return 0


def fill_case_file(
    path: Path,
    done: Sequence[Case],
    tools: Sequence[Tool],
    writer: CaseWriter,
    how_to_finish: str,
) -> tuple[int, int]:
    """Add the cases that a file still needs, besides those already `done`.

    Returns how many were saved and skipped. If it's stopped early, the cases so far
    stay in the file, and the user is told `how_to_finish`.
    """
    for tool in tools:
        if is_deprecated(tool):
            print(f"not testing {tool.name}: its description says it's deprecated")
    plans = remaining_plans(plan_cases(tools), done)
    saved = 0
    numbers = count(1)

    def save(case: Case) -> None:
        nonlocal saved
        append_case(case, path)
        saved += 1

    try:
        with working(f"Writing {len(plans)} cases...") as update:

            def write_next(plan: CasePlan, tools: Sequence[Tool]) -> Case:
                update(f"Writing case {next(numbers)} of {len(plans)}...")
                return writer(plan, tools)

            skipped = generate_cases(plans, tools, write_next, save)
    except (BudgetError, GenerateError, ModelError, KeyboardInterrupt):
        print(f"{saved} cases saved to {path} so far; {how_to_finish}")
        raise
    for reason in skipped:
        print(f"skipped {reason}")
    if not saved and not done:
        raise GenerateError("no valid cases were generated")
    return saved, len(skipped)
