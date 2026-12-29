"""Read test cases from YAML files, and write them."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import yaml

KINDS = ("normal", "boundary", "missing_info", "no_tool")
FIELDS = {
    "kind",
    "intent",
    "expected_tool",
    "arguments",
    "also_accept",
    "other_answers",
    "missing",
}


class _Loader(yaml.SafeLoader):
    """Reads dates as text, since JSON arguments have no dates."""

    yaml_implicit_resolvers: ClassVar = {
        start: [item for item in items if item[0] != "tag:yaml.org,2002:timestamp"]
        for start, items in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }


class CaseError(Exception):
    """A case file could not be read or has the wrong structure."""


@dataclass(frozen=True)
class Answer:
    """One call that a right answer makes."""

    tool: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Case:
    intent: str
    # None for a no_tool case, where the agent should say it can't, and call nothing.
    expected_tool: str | None
    arguments: dict[str, Any]
    # Other tools that are equally right for this intent, with the same arguments.
    also_accept: tuple[str, ...] = ()
    kind: str = "normal"
    # Required arguments the user left out. The agent should ask, not call the tool.
    missing: tuple[str, ...] = ()
    # Other calls that do the job. Each answer needs all of its calls, in any order.
    other_answers: tuple[tuple[Answer, ...], ...] = ()

    @property
    def answers(self) -> tuple[tuple[Answer, ...], ...]:
        """Every right answer, the key first. None if the right thing is to not call."""
        if self.expected_tool is None or self.missing:
            return ()
        names = (self.expected_tool, *self.also_accept)
        same = tuple((Answer(name, self.arguments),) for name in names)
        return same + self.other_answers


def load_cases(path: Path) -> list[Case]:
    """Read cases from a YAML file. Raises CaseError if the file is malformed."""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), _Loader)
    except OSError as error:
        raise CaseError(f"could not read '{path}': {error.strerror}") from error
    except (UnicodeDecodeError, yaml.YAMLError) as error:
        raise CaseError(f"'{path}' is not valid YAML: {error}") from error

    if not isinstance(data, list) or not data:
        raise CaseError(f"'{path}' must contain a list of cases")
    cases = []
    for number, item in enumerate(data, start=1):
        try:
            cases.append(_parse_case(item))
        except CaseError as error:
            raise CaseError(f"case {number}: {error}") from error
    return cases


def append_case(case: Case, path: Path) -> None:
    """Add a case to the end of a YAML file, starting the file if there is none."""
    text = yaml.safe_dump([to_item(case)], sort_keys=False, allow_unicode=True)
    try:
        with path.open("a", encoding="utf-8") as file:
            file.write(f"\n{text}" if file.tell() else text)
    except OSError as error:
        raise CaseError(f"could not write '{path}': {error.strerror}") from error


def save_cases(
    cases: Sequence[Case], path: Path, comments: Sequence[str] | None = None
) -> None:
    """Write cases to a YAML file, replacing it. Each can have a comment above it."""
    parts = []
    for index, case in enumerate(cases):
        text = yaml.safe_dump([to_item(case)], sort_keys=False, allow_unicode=True)
        if comments:
            # YAML allows no control characters, even in comments.
            line = " ".join(comments[index].split())
            text = f"# {''.join(filter(str.isprintable, line))}\n{text}"
        parts.append(text)
    try:
        path.write_text("\n".join(parts), encoding="utf-8")
    except OSError as error:
        raise CaseError(f"could not write '{path}': {error.strerror}") from error


def _parse_case(item: Any) -> Case:
    if not isinstance(item, dict):
        raise CaseError("must be a set of fields")
    unknown = [str(field) for field in item if field not in FIELDS]
    if unknown:
        raise CaseError(f"unknown field '{unknown[0]}'")
    kind = item.get("kind", "normal")
    if kind not in KINDS:
        raise CaseError(f"'kind' must be one of: {', '.join(KINDS)}")
    _require_text(item, "intent")
    if kind == "no_tool":
        extra = [field for field in item if field not in ("kind", "intent")]
        if extra:
            raise CaseError(f"a no_tool case can't have '{extra[0]}'")
        return Case(item["intent"], None, {}, kind=kind)

    _require_text(item, "expected_tool")
    arguments = item.get("arguments", {})
    if not isinstance(arguments, dict):
        raise CaseError("'arguments' must be names and values")
    missing = _parse_names(item, "missing")
    if bool(missing) != (kind == "missing_info"):
        raise CaseError("'missing' must be used with 'kind: missing_info'")
    if missing and "other_answers" in item:
        raise CaseError("a missing_info case can't have 'other_answers'")
    return Case(
        intent=item["intent"],
        expected_tool=item["expected_tool"],
        arguments=arguments,
        also_accept=_parse_names(item, "also_accept"),
        kind=kind,
        missing=missing,
        other_answers=_parse_answers(item.get("other_answers", [])),
    )


def _require_text(item: dict, field: str) -> None:
    value = item.get(field)
    if not isinstance(value, str) or not value.strip():
        raise CaseError(f"'{field}' must be text")


def _parse_names(item: dict, field: str) -> tuple[str, ...]:
    names = item.get(field, [])
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise CaseError(f"'{field}' must be a list of names")
    return tuple(names)


def _parse_answers(answers: Any) -> tuple[tuple[Answer, ...], ...]:
    problem = CaseError(
        "'other_answers' must be lists of calls with 'tool' and 'arguments'"
    )
    if not isinstance(answers, list):
        raise problem
    for answer in answers:
        if not isinstance(answer, list) or not answer:
            raise problem
        for call in answer:
            if not isinstance(call, dict) or set(call) != {"tool", "arguments"}:
                raise problem
            if not isinstance(call["tool"], str) or not isinstance(
                call["arguments"], dict
            ):
                raise problem
    return tuple(tuple(Answer(**call) for call in answer) for answer in answers)


def to_item(case: Case) -> dict[str, Any]:
    if case.expected_tool is None:
        return {"kind": case.kind, "intent": case.intent}
    item: dict[str, Any] = {
        "kind": case.kind,
        "intent": case.intent,
        "expected_tool": case.expected_tool,
        "arguments": case.arguments,
    }
    if case.also_accept:
        item["also_accept"] = list(case.also_accept)
    if case.other_answers:
        item["other_answers"] = [
            [{"tool": call.tool, "arguments": call.arguments} for call in answer]
            for answer in case.other_answers
        ]
    if case.missing:
        item["missing"] = list(case.missing)
    return item
