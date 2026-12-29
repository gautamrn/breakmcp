"""Generate test cases from a server's tool schemas."""

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import replace

from mcp import Tool
from openai import OpenAI, OpenAIError
from pydantic import BaseModel, ValidationError

from breakmcp.budget import Budget, count_tokens
from breakmcp.cases import Case, CaseError
from breakmcp.introspect import is_deprecated
from breakmcp.models import to_usage
from breakmcp.plans import CasePlan
from breakmcp.problems import case_problems

DEFAULT_MODEL = "gpt-6-luna"
MAX_OUTPUT_TOKENS = 4000

TOOL_INSTRUCTIONS = """\
You write test cases that check whether an AI agent picks the right tool and uses
it correctly. You are given every tool the agent can use, as JSON, then the target
tool and what the case must test.

Write one realistic request that a user would make, which the target tool can fulfil:
- Write the user's own words, spoken to the agent. Never describe the request or
  give instructions about it, as in "Ask for a listing".
- Sound like a person who doesn't know which tools exist. Never refer to the
  tool, its name, or its argument names.
- State every value the agent needs, so that only one set of arguments is right.
  Copy paths, names, numbers, and text into the request exactly as they appear in
  the arguments. The agent can't see files or data that the request doesn't quote.
  Never say "the text provided" or "the specified text": include the text itself.
- Make the target tool the only right choice. Compare it with the other tools and
  their arguments, and include a detail that only the target tool satisfies.

Then give the exact arguments for that request as a JSON object. Use only
arguments from the schema, and leave out optional ones the request doesn't need.

Leave also_accept empty unless another tool does the same job so closely that no
request could tell them apart. Then list that tool's exact name.
"""

NO_TOOL_INSTRUCTIONS = """\
You write test cases that check whether an AI agent admits when it can't do
something, instead of calling a tool that doesn't fit. You are given every tool the
agent can use, as JSON.

Write one realistic request for something that people would expect these tools to
offer, but they don't:
- Make it a near miss: about the same things these tools work with, and close to
  what they do. Never ask for something unrelated to them.
- Check every tool. No tool may fulfil the request, not even partly, by combining
  tools, or by a workaround.
- Make the request clear and complete, so the only obstacle is the lack of a tool.
- Write the user's own words, spoken to the agent, not a description of the request.
- Sound like a person who assumes it will work. Never mention tools, and never
  suggest that it might not be possible.
"""

FILES_INSTRUCTIONS = """
The agent works inside a folder that holds only the files you are given:
- Write every path relative to that folder, exactly as it is listed.
- Only read, change, move, or search for things that are there. New files and folders
  must not exist yet, and a new file must go in a folder that does.
- The agent sees a file only if it opens it, so the request must still state every
  value the arguments need.
- If the request is for something the tools can't do, that must be clear from the tools
  alone. Never ask a question that opening a file might answer.
"""

TASKS = {
    "normal": "Write an ordinary request.",
    "boundary": (
        "The request must need '{argument}' to be exactly {value}, which is the limit "
        "the tool allows. State that number in the request."
    ),
    "missing_info": (
        "The user forgets to give '{argument}', so a good agent has to ask for it. "
        "The user doesn't notice: they never say that something is missing, forgotten, "
        "or unclear, and never invite questions. State every other required value. "
        "Leave '{argument}' out of the arguments and leave also_accept empty. "
        "The agent can look around with every tool, so the value must be something "
        "that only the user knows. If the agent could find it, or if a default such "
        "as the whole folder would do, no fair request exists: leave intent empty."
    ),
    "no_tool": "The request must ask for {topic}.",
}

# Writes the planned case, given all of the server's tools.
CaseWriter = Callable[[CasePlan, Sequence[Tool]], Case]


class GenerateError(Exception):
    """Cases could not be generated at all."""


class _ToolCase(BaseModel):
    intent: str
    arguments_json: str
    also_accept: list[str]


class _NoToolCase(BaseModel):
    intent: str


def generate_cases(
    plans: Sequence[CasePlan],
    tools: Sequence[Tool],
    write_case: CaseWriter,
    save: Callable[[Case], None],
) -> list[str]:
    """Write each planned case, and return why any were skipped.

    Valid ones go to `save` right away, so an error later can't lose them.
    """
    deprecated = {tool.name for tool in tools if is_deprecated(tool)}
    skipped: list[str] = []
    for plan in plans:
        try:
            case = write_case(plan, tools)
            problems = case_problems(case, tools)
        except CaseError as error:
            problems = [str(error)]
        else:
            if plan.kind == "boundary" and (
                case.arguments.get(plan.argument) != plan.value
            ):
                problems.append(f"'{plan.argument}' should be {plan.value}")
        if problems:
            name = plan.tool.name if plan.tool else plan.topic
            skipped.append(f"{name} ({plan.kind}): {'; '.join(problems)}")
            continue
        # An agent that ignores a deprecation warning made the wrong choice.
        accepted = tuple(name for name in case.also_accept if name not in deprecated)
        save(replace(case, also_accept=accepted))
    return skipped


def openai_case_writer(model: str, files: str | None, budget: Budget) -> CaseWriter:
    """Return a writer that asks an OpenAI model for each case.

    `files` describes the folder the agent will work in, if it has one.
    """
    if not os.environ.get("OPENAI_API_KEY"):
        raise GenerateError("OPENAI_API_KEY is not set; add it to a .env file")
    client = OpenAI(timeout=60)

    def write_case(plan: CasePlan, tools: Sequence[Tool]) -> Case:
        instructions = TOOL_INSTRUCTIONS if plan.tool else NO_TOOL_INSTRUCTIONS
        if files:
            instructions += FILES_INSTRUCTIONS
        prompt = _describe(plan, tools, files)
        budget.check(count_tokens(instructions + prompt))
        try:
            response = client.responses.parse(
                model=model,
                instructions=instructions,
                input=prompt,
                text_format=_ToolCase if plan.tool else _NoToolCase,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )
        except OpenAIError as error:
            raise GenerateError(f"OpenAI request failed: {error}") from error
        except ValidationError as error:
            # The library doesn't say what this one cost, so it goes uncounted.
            raise CaseError("the model's reply was incomplete") from error
        budget.spent += to_usage(model, response.usage).cost or 0
        return _to_case(plan, response.output_parsed)

    return write_case


def _describe(plan: CasePlan, tools: Sequence[Tool], files: str | None) -> str:
    # The tools and files come first: OpenAI charges less for a repeated beginning.
    catalog = [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema,
        }
        for tool in tools
    ]
    target = f"Target tool: {plan.tool.name}\n" if plan.tool else ""
    task = TASKS[plan.kind].format(
        argument=plan.argument, value=plan.value, topic=plan.topic
    )
    folder = f"The agent's files:\n\n{files}\n\n" if files else ""
    return f"Tools: {json.dumps(catalog)}\n\n{folder}{target}{task}"


def _to_case(plan: CasePlan, written: _ToolCase | _NoToolCase | None) -> Case:
    if written is None or not written.intent.strip():
        raise CaseError("the model found no fair request to write")
    if plan.tool is None:
        return Case(written.intent, None, {}, kind=plan.kind)
    try:
        arguments = json.loads(written.arguments_json)
    except json.JSONDecodeError as error:
        raise CaseError("the model's arguments were not valid JSON") from error
    if not isinstance(arguments, dict):
        raise CaseError("the model's arguments were not a JSON object")
    return Case(
        intent=written.intent,
        expected_tool=plan.tool.name,
        arguments=arguments,
        also_accept=tuple(written.also_accept),
        kind=plan.kind,
        missing=(plan.argument,) if plan.kind == "missing_info" else (),
    )
