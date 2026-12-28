"""Check test cases against a server's tools."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from jsonschema import SchemaError
from jsonschema.validators import validator_for
from mcp import Tool
from referencing.exceptions import Unresolvable

from breakmcp.cases import Case
from breakmcp.introspect import required_args


def find_problems(cases: Sequence[Case], tools: Iterable[Tool]) -> list[str]:
    """Describe every way the cases disagree with the server's schemas."""
    tools = list(tools)
    return [
        f"case {number}: {problem}"
        for number, case in enumerate(cases, start=1)
        for problem in case_problems(case, tools)
    ]


def case_problems(case: Case, tools: Iterable[Tool]) -> list[str]:
    """Describe every way one case disagrees with the server's schemas."""
    if case.expected_tool is None:
        return []
    calls = [("", case.expected_tool, case.arguments)]
    calls += [(f"also_accept '{n}': ", n, case.arguments) for n in case.also_accept]
    calls += [
        (f"other answer {number}: ", call.tool, call.arguments)
        for number, answer in enumerate(case.other_answers, start=1)
        for call in answer
    ]
    schemas = {tool.name: tool.input_schema for tool in tools}
    problems = []
    for prefix, name, arguments in calls:
        if name not in schemas:
            problems.append(f"the server has no tool named '{name}'")
            continue
        found = _argument_problems(arguments, schemas[name], case.missing)
        problems += [prefix + problem for problem in found]
    return problems


def _argument_problems(
    arguments: Mapping[str, Any], schema: dict[str, Any], missing: Collection[str]
) -> list[str]:
    validator = validator_for(schema)
    try:
        validator.check_schema(schema)
    except SchemaError as error:
        return [f"the server's schema is invalid: {error.message}"]

    # JSON Schema allows extra arguments by default, but here they are likely typos.
    known = _known_arguments(schema)
    problems = [f"unknown argument '{name}'" for name in arguments if name not in known]

    required = required_args(schema)
    for name in missing:
        if name not in required:
            problems.append(f"'{name}' is marked missing but isn't required")
        if name in arguments:
            problems.append(f"'{name}' is marked missing but has a value")
    if missing:
        still_required = [name for name in required if name not in missing]
        schema = {**schema, "required": still_required}

    try:
        for error in validator(schema).iter_errors(arguments):
            where = ".".join(str(part) for part in error.absolute_path)
            problems.append(f"{where}: {error.message}" if where else error.message)
    except Unresolvable as error:
        problems.append(f"the server's schema has a broken reference: {error}")
    return problems


def _known_arguments(schema: dict[str, Any]) -> set[str]:
    """Name every argument in a schema, including those in its alternatives."""
    known = set(schema.get("properties", {}))
    for key in ("allOf", "anyOf", "oneOf"):
        for branch in schema.get(key, []):
            if isinstance(branch, dict):
                known |= _known_arguments(branch)
    return known
