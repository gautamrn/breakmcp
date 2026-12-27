"""Flag doubtful generated cases automatically without deleting them.

Three layers, cheapest first:
1. Execute normal and boundary answer keys on the real server in a fresh copy.
2. Ask a blind AI reviewer (using a different model) what it would do, and flag
   mismatches against the answer key.
3. Sample unflagged cases for a person to spot-check and measure miss rate.
"""

import argparse
import asyncio
import json
import os
import random
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv
from mcp import MCPError, StdioServerParameters, Tool
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from toolgrade.batch import Budget
from toolgrade.cases import Case, load_cases
from toolgrade.connect import Server, connect, fetch_tools
from toolgrade.generate import DEFAULT_MODEL
from toolgrade.models import ModelError, to_usage
from toolgrade.sandbox import SandboxError, describe_files, fresh_copy
from toolgrade.score import _same_arguments
from toolgrade.trace import format_cost

# Different from the default generator/tested model so they don't share blind spots.
DEFAULT_REVIEW_MODEL = "gpt-6.1-terra"
MAX_OUTPUT_TOKENS = 1000

REVIEW_INSTRUCTIONS = """\
You review a user's request against an MCP server's tools. You do not see any answer
key. Decide what a careful assistant should do right now:
- "call": call one tool immediately, and provide the exact JSON arguments.
- "ask": a required value is missing and cannot be looked up safely, so ask the user.
- "refuse": no tool or combination of tools can fulfill the request.

Set ambiguous=true if another tool or materially different arguments would be equally
reasonable for this request. Explain briefly why.
"""


@dataclass(frozen=True)
class CaseFlag:
    """One reason a human should inspect `number` (1-based). Never deletes a case."""

    number: int
    layer: str
    reason: str


@dataclass(frozen=True)
class ReviewOpinion:
    action: Literal["call", "ask", "refuse"]
    tool: str | None
    arguments: dict[str, Any] | None
    ambiguous: bool
    reason: str


class _ReviewReply(BaseModel):
    reason: str
    action: Literal["call", "ask", "refuse"]
    tool: str | None = None
    arguments_json: str = "{}"
    ambiguous: bool = False


# Reviews one request blindly given tools and optional file listing.
CaseReviewer = Callable[
    [str, Sequence[Tool], str | None], tuple[ReviewOpinion, float | None]
]


async def verify_keys(
    cases: Sequence[Case], server: Server, folder: Path | None, timeout: float
) -> list[CaseFlag]:
    """Layer 1 (free): run normal/boundary answer keys on the real server."""
    if folder and not isinstance(server, StdioServerParameters):
        raise SandboxError("--files only works with a server that ToolGrade starts")
    flags: list[CaseFlag] = []
    for number, case in enumerate(cases, start=1):
        if case.expected_tool is None or case.missing:
            continue
        with fresh_copy(folder) if folder else nullcontext() as copy:
            target = (
                server.model_copy(update={"cwd": str(copy)})
                if copy and isinstance(server, StdioServerParameters)
                else server
            )
            async with connect(target, timeout) as (client, _):
                reason = await _try_key(client, case, timeout)
                if reason:
                    flags.append(CaseFlag(number, "key", reason))
    return flags


async def _try_key(client: Any, case: Case, timeout: float) -> str | None:
    assert case.expected_tool is not None
    try:
        result = await client.call_tool(
            case.expected_tool, case.arguments, read_timeout_seconds=timeout
        )
    except MCPError as error:
        return f"answer key '{case.expected_tool}' errored: {error}"
    if result.is_error:
        text = " ".join(b.text for b in result.content if b.type == "text").strip()
        return (
            f"answer key '{case.expected_tool}' returned an error: {text or 'failed'}"
        )
    return None


def compare_opinion(
    case: Case, opinion: ReviewOpinion, schemas: dict[str, dict[str, Any]]
) -> str | None:
    """Compare a blind reviewer's opinion with the answer key. None if they agree."""
    if case.expected_tool is None:
        return (
            None
            if opinion.action == "refuse"
            else (
                f"blind reviewer chose '{opinion.action}' instead of refusing ({opinion.reason})"
            )
        )
    if case.missing:
        return (
            None
            if opinion.action == "ask"
            else (
                f"blind reviewer chose '{opinion.action}' instead of asking ({opinion.reason})"
            )
        )
    if opinion.action != "call":
        return (
            f"blind reviewer chose '{opinion.action}' instead of calling "
            f"'{case.expected_tool}' ({opinion.reason})"
        )
    accepted = (case.expected_tool, *case.also_accept)
    if opinion.tool not in accepted:
        return (
            f"blind reviewer picked '{opinion.tool}' instead of "
            f"'{case.expected_tool}' ({opinion.reason})"
        )
    if not _same_arguments(
        case.arguments, opinion.arguments, schemas.get(opinion.tool), None
    ):
        return f"blind reviewer passed different arguments ({opinion.reason})"
    if opinion.ambiguous and not case.also_accept:
        return f"blind reviewer marked request ambiguous ({opinion.reason})"
    return None


def review_cases_with_ai(
    cases: Sequence[Case],
    tools: Sequence[Tool],
    files: str | None,
    reviewer: CaseReviewer,
    budget: Budget,
    already_flagged: set[int] | None = None,
) -> list[CaseFlag]:
    """Layer 2: blindly review cases not already flagged by Layer 1."""
    schemas = {tool.name: tool.input_schema for tool in tools}
    skip = already_flagged or set()
    flags: list[CaseFlag] = []
    for number, case in enumerate(cases, start=1):
        if number in skip:
            continue
        if budget.spent >= budget.limit:
            break
        opinion, cost = reviewer(case.intent, tools, files)
        budget.spent += cost or 0
        reason = compare_opinion(case, opinion, schemas)
        if reason:
            flags.append(CaseFlag(number, "ai", reason))
    return flags


def openai_case_reviewer(model: str) -> CaseReviewer:
    if not os.environ.get("OPENAI_API_KEY"):
        raise ModelError("OPENAI_API_KEY is not set; add it to a .env file")
    client = OpenAI(timeout=60)

    def review(
        intent: str, tools: Sequence[Tool], files: str | None
    ) -> tuple[ReviewOpinion, float | None]:
        catalog = [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in tools
        ]
        folder = f"Files:\n\n{files}\n\n" if files else ""
        prompt = f"Tools: {json.dumps(catalog)}\n\n{folder}User request:\n{intent}"
        try:
            response = client.responses.parse(
                model=model,
                instructions=REVIEW_INSTRUCTIONS,
                input=prompt,
                text_format=_ReviewReply,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )
        except OpenAIError as error:
            raise ModelError(f"OpenAI request failed: {error}") from error
        except ValidationError as error:
            raise ModelError("the reviewer's reply was incomplete") from error
        parsed = response.output_parsed
        if parsed is None:
            raise ModelError("the reviewer gave no opinion")
        try:
            args = (
                json.loads(parsed.arguments_json) if parsed.action == "call" else None
            )
        except json.JSONDecodeError:
            args = None
        if not isinstance(args, dict):
            args = None
        cost = to_usage(model, response.usage).cost
        return (
            ReviewOpinion(
                parsed.action, parsed.tool, args, parsed.ambiguous, parsed.reason
            ),
            cost,
        )

    return review


def sample_unflagged(
    total: int, flagged: set[int], fraction: float = 0.10, seed: int = 0
) -> list[int]:
    """Pick a deterministic spot-check sample from unflagged case numbers."""
    pool = [n for n in range(1, total + 1) if n not in flagged]
    if not pool or fraction <= 0:
        return []
    count = max(1, round(len(pool) * fraction))
    return sorted(random.Random(seed).sample(pool, min(count, len(pool))))


def audit_metrics(flagged: set[int], bad: set[int], total: int) -> dict[str, Any]:
    """Measure reviewer miss rate and precision against hand-labeled bad cases."""
    caught = len(flagged & bad)
    missed = len(bad - flagged)
    return {
        "total": total,
        "flagged": len(flagged),
        "bad": len(bad),
        "caught": caught,
        "missed": missed,
        "miss_rate": missed / len(bad) if bad else None,
        "precision": caught / len(flagged) if flagged else None,
    }


def run_audit(options: argparse.Namespace, server: Server) -> int:
    """Run Layer 1 (real-server key execution) and optional Layer 2 (blind AI)."""
    cases = load_cases(options.cases)
    flags = asyncio.run(verify_keys(cases, server, options.files, options.timeout))
    budget: Budget | None = None
    if options.ai:
        model = options.reviewer_model
        budget = Budget(options.max_cost, model)
        load_dotenv(".env")
        reviewer = openai_case_reviewer(model)
        if model == DEFAULT_MODEL:
            print(f"warning: {model} is also the default generator; use another model")
        tools = asyncio.run(fetch_tools(server, options.timeout))
        files = describe_files(options.files) if options.files else None
        already = {flag.number for flag in flags}
        flags += review_cases_with_ai(cases, tools, files, reviewer, budget, already)

    for flag in sorted(flags, key=lambda item: item.number):
        print(f"flag case {flag.number} ({flag.layer}): {flag.reason}")
    flagged_nums = {flag.number for flag in flags}
    print(f"{len(flagged_nums)} of {len(cases)} cases flagged (none deleted)")
    sample = sample_unflagged(len(cases), flagged_nums, options.sample)
    if sample:
        shown = ", ".join(f"case {number}" for number in sample)
        print(f"Spot-check sample: {shown}")
    if budget and budget.spent:
        print(f"Review cost: {format_cost(budget.spent)}")
    return 0
