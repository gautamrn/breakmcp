"""Flag doubtful cases for a person to read, without ever deleting one.

Dropping every case that a reviewer gets wrong would remove the hard ones, and make
servers look better than they are.
"""

import argparse
import asyncio
import os
import random
from collections.abc import Collection, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import TextIO

import yaml
from mcp import Client, MCPError, StdioServerParameters
from pydantic import ValidationError

from breakmcp.budget import Budget
from breakmcp.cases import Answer, Case, CaseError, load_cases, to_item
from breakmcp.clean import clean
from breakmcp.connect import connect, fetch_tools
from breakmcp.env_file import load_env_file
from breakmcp.generate import DEFAULT_MODEL
from breakmcp.reviewer import AiReview, CaseFlag, openai_case_reviewer, review_cases
from breakmcp.safety import guard_writes
from breakmcp.sandbox import SandboxError, describe_files, fresh_copy
from breakmcp.servers import Server
from breakmcp.trace import format_cost

HEADER = """\
# Set each `bad` to true or false: is the case unfair, or its answer key wrong?
# Decide before you read the flags at the end, since they could sway you.
# Then run `breakmcp audit-score` on this file.
"""


def run_audit(options: argparse.Namespace, server: Server) -> int:
    """Try the answer keys, then ask the AI reviewer about the rest if wanted."""
    # Check everything that's free before making paid API calls.
    if options.out and options.out.exists():
        raise CaseError(f"'{options.out}' already exists; choose another name")
    cases = load_cases(options.cases)
    model, review, spent = options.reviewer_model, AiReview(), 0.0
    if options.ai:
        budget = Budget(options.max_cost, model)
        load_env_file()
        reviewer = openai_case_reviewer(model)
        if model == DEFAULT_MODEL:
            print(f"warning: {model} writes cases by default, so it may miss its own")
            print("mistakes; choose another with --reviewer-model\n")

    tools = asyncio.run(fetch_tools(server, options.timeout))
    called = {part.tool for case in cases for answer in case.answers for part in answer}
    guard_writes(tools, called, options.files, options.allow_writes)
    flags = asyncio.run(verify_keys(cases, server, options.files, options.timeout))
    if options.ai:
        files = describe_files(options.files) if options.files else None
        skip = {flag.number for flag in flags}
        review = review_cases(cases, tools, files, reviewer, budget, skip)
        flags = sorted([*flags, *review.flags], key=lambda flag: flag.number)
        spent = budget.spent

    for flag in flags:
        print(f"flag case {flag.number} ({flag.layer}): {flag.reason}")
    flagged = {flag.number for flag in flags}
    print(f"{len(flagged)} of {len(cases)} cases flagged")
    if review.unreviewed:
        shown = ", ".join(map(str, review.unreviewed))
        print(f"NOT REVIEWED by {model}: {len(review.unreviewed)} cases ({shown})")
        print(f"    {review.problem}")
    # A case nobody reviewed says nothing about what the reviewer misses.
    left_out = flagged.union(review.unreviewed)
    passed = [n for n in range(1, len(cases) + 1) if n not in left_out]
    sample = pick_sample(passed, options.sample)
    if sample:
        print(f"Read these unflagged cases too: {', '.join(map(str, sample))}")
    if spent:
        print(f"Review cost: {format_cost(spent)}")
    if options.out:
        save_audit(options.out, cases, flags, sample, len(passed))
        print(f"Saved to {options.out}, to mark by hand")
    return 1 if review.unreviewed else 0


async def verify_keys(
    cases: Sequence[Case],
    server: Server,
    folder: Path | None,
    timeout: float,
) -> list[CaseFlag]:
    """Make the calls in every right answer, and flag the cases where one fails.

    Each answer runs in a fresh copy of `folder`, so it can't break the next. The
    server starts once for each, so its messages would bury the results, and are
    dropped.
    """
    if folder and not isinstance(server, StdioServerParameters):
        raise SandboxError("--files only works with a server that BreakMCP starts")
    with open(os.devnull, "w", encoding="utf-8") as log:  # noqa: ASYNC230
        return await _find_bad_keys(cases, server, folder, timeout, log)


async def _find_bad_keys(
    cases: Sequence[Case],
    server: Server,
    folder: Path | None,
    timeout: float,
    log: TextIO,
) -> list[CaseFlag]:
    flags: list[CaseFlag] = []
    for number, case in enumerate(cases, start=1):
        for position, answer in enumerate(case.answers):
            with fresh_copy(folder) if folder else nullcontext() as copy:
                target = server
                if copy and isinstance(server, StdioServerParameters):
                    target = server.model_copy(update={"cwd": str(copy)})
                async with connect(target, timeout, log) as (client, _):
                    problem = await _try_answer(client, answer, timeout)
            if problem:
                owner = "another answer's" if position else "the answer key's"
                flags.append(CaseFlag(number, "key", f"{owner} {problem}"))
                break
    return flags


async def _try_answer(
    client: Client, answer: Sequence[Answer], timeout: float
) -> str | None:
    """Make each call in turn, and describe the first that fails."""
    for part in answer:
        problem = await _try_call(client, part, timeout)
        if problem:
            return problem
    return None


async def _try_call(client: Client, part: Answer, timeout: float) -> str | None:
    try:
        result = await client.call_tool(
            part.tool, part.arguments, read_timeout_seconds=timeout
        )
    except MCPError as error:
        return clean(f"call to '{part.tool}' failed: {error}")
    except ValidationError:
        return f"call to '{part.tool}' got an invalid result"
    if not result.is_error:
        return None
    text = " ".join(block.text for block in result.content if block.type == "text")
    return clean(f"call to '{part.tool}' failed: {text or 'no reason given'}")


def pick_sample(numbers: Sequence[int], fraction: float, seed: int = 0) -> list[int]:
    """Pick cases at random, but the same ones each time. At least one, if any."""
    if not numbers or fraction == 0:
        return []
    count = max(1, round(len(numbers) * fraction))
    return sorted(random.Random(seed).sample(numbers, count))


def save_audit(
    path: Path,
    cases: Sequence[Case],
    flags: Sequence[CaseFlag],
    sample: Collection[int],
    unflagged: int,
) -> None:
    """Write the cases a person should read to a new file, for them to mark."""
    reasons = {flag.number: f"{flag.layer}: {flag.reason}" for flag in flags}
    data = {
        "cases": [
            {"case": number, **to_item(cases[number - 1]), "bad": None}
            for number in sorted({*reasons, *sample})
        ],
        # How many cases the sample stands for.
        "unflagged": unflagged,
        "flags": reasons,
    }
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write(HEADER)
            yaml.safe_dump(data, file, sort_keys=False, allow_unicode=True)
    except OSError as error:
        raise CaseError(f"could not write '{path}': {error.strerror}") from error
