"""Generate test cases from a server's tool schemas."""

import json
from collections.abc import Callable, Sequence
from dataclasses import replace

from mcp import Tool
from pydantic import BaseModel, ValidationError

from breakmcp.budget import Budget, count_tokens
from breakmcp.cases import Case, CaseError
from breakmcp.introspect import is_deprecated
from breakmcp.plans import CasePlan
from breakmcp.problems import case_problems
from breakmcp.prompts import (
    FILES_INSTRUCTIONS,
    NO_TOOL_INSTRUCTIONS,
    SAMPLES_INSTRUCTIONS,
    TASKS,
    TOOL_INSTRUCTIONS,
)
from breakmcp.providers import connect_asker

DEFAULT_MODEL = "gpt-6-luna"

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


def case_writer(
    model: str, files: str | None, budget: Budget, samples: str = ""
) -> CaseWriter:
    """Return a writer that asks a model for each case.

    `files` describes the folder the agent will work in, if it has one. `samples`
    shows what some of the server's tools returned.
    """
    ask = connect_asker(model)

    def write_case(plan: CasePlan, tools: Sequence[Tool]) -> Case:
        instructions = TOOL_INSTRUCTIONS if plan.tool else NO_TOOL_INSTRUCTIONS
        if files:
            instructions += FILES_INSTRUCTIONS
        if samples:
            instructions += SAMPLES_INSTRUCTIONS
        shared, task = _describe(plan, tools, files)
        if samples:
            shared += f"What the server holds:\n\n{samples}\n\n"
        budget.check(count_tokens(instructions + shared + task))
        form = _ToolCase if plan.tool else _NoToolCase
        try:
            written, usage = ask(instructions, shared, task, form)
        except ValidationError as error:
            # The library doesn't say what this one cost, so it goes uncounted.
            raise CaseError("the model's reply was incomplete") from error
        budget.spent += usage.cost or 0
        return _to_case(plan, written)

    return write_case


def _describe(
    plan: CasePlan, tools: Sequence[Tool], files: str | None
) -> tuple[str, str]:
    """Return what every case shares, which costs less when repeated, and the task."""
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
    return f"Tools: {json.dumps(catalog)}\n\n{folder}", f"{target}{task}"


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
