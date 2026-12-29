"""Decide which test cases a server needs, using only its schemas."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from mcp import Tool

from breakmcp.cases import Case
from breakmcp.introspect import is_deprecated, required_args
from breakmcp.safety import is_read_only

# Some libraries add these limits to every integer, so they aren't real boundaries.
MAX_SAFE_INTEGER = 2**53 - 1

# What the requests that no tool can fulfil are about.
NO_TOOL_TOPICS = ("an action", "a piece of information")


@dataclass(frozen=True)
class CasePlan:
    # None for a no_tool case.
    tool: Tool | None
    kind: str = "normal"
    # The argument that a boundary or missing_info case is about.
    argument: str | None = None
    # The exact value that a boundary case must use.
    value: float | None = None
    # What a no_tool case asks for.
    topic: str | None = None


def plan_cases(tools: Iterable[Tool]) -> list[CasePlan]:
    """Plan the cases for each tool, then requests that no tool can fulfil.

    Deprecated tools get no cases, because they are never the best choice. If every
    tool only reads, code can't grade the cases where the agent should ask or refuse,
    so there is one of each.
    """
    tools = list(tools)
    only_reads = bool(tools) and all(is_read_only(tool) for tool in tools)
    plans = []
    for tool in tools:
        if is_deprecated(tool):
            continue
        plans.append(CasePlan(tool))
        for argument, value in _number_limits(tool.input_schema):
            plans.append(CasePlan(tool, "boundary", argument, value))
        required = required_args(tool.input_schema)
        asked = only_reads and any(plan.kind == "missing_info" for plan in plans)
        if required and not asked:
            plans.append(CasePlan(tool, "missing_info", required[0]))
    topics = NO_TOOL_TOPICS[:1] if only_reads else NO_TOOL_TOPICS
    plans += [CasePlan(None, "no_tool", topic=topic) for topic in topics]
    return plans


def remaining_plans(plans: Sequence[CasePlan], cases: Sequence[Case]) -> list[CasePlan]:
    """Leave out the plans that `cases` already cover."""
    unused = list(cases)
    remaining = []
    for plan in plans:
        match = next((case for case in unused if _covers(case, plan)), None)
        if match is None:
            remaining.append(plan)
        else:
            unused.remove(match)
    return remaining


def _covers(case: Case, plan: CasePlan) -> bool:
    tool = plan.tool.name if plan.tool else None
    if (case.kind, case.expected_tool) != (plan.kind, tool):
        return False
    if plan.kind == "boundary":
        return case.arguments.get(plan.argument) == plan.value
    return plan.kind != "missing_info" or plan.argument in case.missing


def _number_limits(schema: dict[str, Any]) -> list[tuple[str, float]]:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return []
    limits = []
    for name, details in properties.items():
        details = _without_null(details)
        if details.get("type") not in ("integer", "number"):
            continue
        for value in dict.fromkeys([details.get("minimum"), details.get("maximum")]):
            if isinstance(value, int | float) and abs(value) < MAX_SAFE_INTEGER:
                limits.append((name, value))
    return limits


def _without_null(details: Any) -> dict[str, Any]:
    """Unwrap an optional value, which many libraries write as "this or null"."""
    if not isinstance(details, dict):
        return {}
    for key in ("anyOf", "oneOf"):
        if isinstance(branches := details.get(key), list):
            others = [b for b in branches if b != {"type": "null"}]
            if len(others) == 1 and isinstance(others[0], dict):
                return others[0]
    if isinstance(types := details.get("type"), list):
        others = [kind for kind in types if kind != "null"]
        if len(others) == 1:
            return {**details, "type": others[0]}
        return {}
    return details
