"""Ask a model what it would do with a request, without showing it the answer key."""

import json
import os
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from mcp import Tool
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from breakmcp.arguments import grade_arguments
from breakmcp.batch import MAX_FAILURES_IN_A_ROW
from breakmcp.budget import Budget
from breakmcp.cases import Case
from breakmcp.models import ModelError, to_usage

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


@dataclass
class AiReview:
    """What the reviewer flagged, and the cases it never gave an opinion on."""

    flags: list[CaseFlag] = field(default_factory=list)
    unreviewed: list[int] = field(default_factory=list)
    # Why the last unreviewed case was left out.
    problem: str | None = None


def review_cases(
    cases: Sequence[Case],
    tools: Sequence[Tool],
    files: str | None,
    reviewer: CaseReviewer,
    budget: Budget,
    skip: Collection[int] = (),
) -> AiReview:
    """Ask the reviewer about every case except those in `skip`.

    Cases it couldn't review are listed, so that they don't look approved.
    """
    schemas = {tool.name: tool.input_schema for tool in tools}
    review = AiReview()
    in_a_row = 0
    for number, case in enumerate(cases, start=1):
        if number in skip:
            continue
        if budget.spent >= budget.limit:
            review.unreviewed.append(number)
            review.problem = (
                f"stopped at the spending limit of ${budget.limit:g}; "
                "raise it with --max-cost"
            )
            continue
        if in_a_row == MAX_FAILURES_IN_A_ROW:
            review.unreviewed.append(number)
            continue
        try:
            opinion, cost = reviewer(case.intent, tools, files)
        except ModelError as error:
            review.unreviewed.append(number)
            review.problem = str(error)
            in_a_row += 1
            continue
        in_a_row = 0
        budget.spent += cost or 0
        reason = compare_opinion(case, opinion, schemas)
        if reason:
            review.flags.append(CaseFlag(number, "ai", reason))
    return review


def compare_opinion(
    case: Case, opinion: ReviewOpinion, schemas: dict[str, dict[str, Any]]
) -> str | None:
    """Say how the reviewer's opinion differs from the answer key, or None."""
    # The reviewer names one call, so it may be only the first of several.
    parts = [part for answer in case.answers for part in answer]
    expected = "call"
    if case.expected_tool is None:
        expected = "refuse"
    elif case.missing:
        expected = "ask"
    if opinion.action != expected:
        problem = f"would {opinion.action}, but the key says {expected}"
    elif expected != "call":
        return None
    elif opinion.tool not in [part.tool for part in parts]:
        problem = f"would call '{opinion.tool}', not '{case.expected_tool}'"
    elif all(
        grade_arguments(
            part.arguments,
            opinion.arguments,
            schemas.get(part.tool),
            None,
            case.intent,
        )
        is False
        for part in parts
        if part.tool == opinion.tool
    ):
        problem = f"would pass {json.dumps(opinion.arguments)}"
    elif opinion.ambiguous and len(case.answers) == 1:
        problem = "agrees, but says another answer is as good"
    else:
        return None
    return f"the reviewer {problem}. {opinion.reason}"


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
