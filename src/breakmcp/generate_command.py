"""The `generate` command: write a case file, saving each case as it's written."""

import argparse
import asyncio

from dotenv import load_dotenv

from breakmcp.batch import Budget, BudgetError
from breakmcp.cases import Case, CaseError, append_case, load_cases
from breakmcp.connect import fetch_tools
from breakmcp.generate import GenerateError, generate_cases, openai_case_writer
from breakmcp.introspect import is_deprecated
from breakmcp.plans import plan_cases, remaining_plans
from breakmcp.review import review_hints
from breakmcp.sandbox import describe_files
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
    budget = Budget(options.max_cost, model)
    load_dotenv(".env")
    writer = openai_case_writer(model, files, budget)
    tools = asyncio.run(fetch_tools(server, options.timeout))
    for tool in tools:
        if is_deprecated(tool):
            print(f"not testing {tool.name}: its description says it's deprecated")

    plans = remaining_plans(plan_cases(tools), done)
    saved = 0

    def save(case: Case) -> None:
        nonlocal saved
        append_case(case, path)
        saved += 1

    print(f"Writing {len(plans)} cases with {model}...")
    try:
        skipped = generate_cases(plans, tools, writer, save)
    except (BudgetError, GenerateError, KeyboardInterrupt):
        print(f"{saved} cases saved to {path} so far; add --resume to write the rest")
        raise
    for reason in skipped:
        print(f"skipped {reason}")
    if not saved and not done:
        raise GenerateError("no valid cases were generated")
    for hint in review_hints(load_cases(path)):
        print(f"review {hint}")
    print(f"{saved} cases saved to {path}, {len(skipped)} skipped")
    print(f"Cost: {format_cost(budget.spent if budget.priced else None)}")
    return 0
