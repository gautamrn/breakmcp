"""Point out cases a person should look at before relying on them."""

import re
from collections.abc import Iterator, Sequence
from typing import Any

from breakmcp.cases import Case

MAX_VALUE_LENGTH = 60
# Arguments that hold a search, which can be worded in many ways.
SEARCH_NAMES = frozenset(
    ("q", "query", "search", "search_query", "searchquery", "searchterm", "keywords")
    + ("question", "prompt", "pattern")
)
# Web addresses, files, and codes such as TICKET-42. Dates are left out, since a
# request may say "tomorrow".
EXACT_VALUE = re.compile(
    r"https?://\S+|([\w.-]+/)*[\w-]+\.[A-Za-z]\w{0,4}|(?!\d{4}-\d\d)(?=[\w-]*\d)[A-Za-z0-9]+([-_][A-Za-z0-9]+)*"
)
MIN_CODE_LENGTH = 5


def review_hints(cases: Sequence[Case]) -> list[str]:
    """List possible unfairness that schemas can't show. Hints can be wrong."""
    return [
        f"case {number}: {hint}"
        for number, case in enumerate(cases, start=1)
        for hint in _case_hints(case)
    ]


def unfair_reason(case: Case) -> str | None:
    """Say why nobody could pass a case, or None if that isn't clear.

    Stricter than the hints. An agent can choose the words of a search, but can't know
    an address or a code that the request leaves out.
    """
    # "Delete." can be a real request, so only the exact identifier counts.
    if case.expected_tool and case.intent.strip(" `") == case.expected_tool:
        return "the request is only the tool's name"
    for path, value in _simple_values(case.arguments):
        if (
            isinstance(value, str)
            and len(value) >= MIN_CODE_LENGTH
            and path.rpartition(".")[2].casefold() not in SEARCH_NAMES
            and EXACT_VALUE.fullmatch(value)
            and not is_stated(value, case.intent)
        ):
            return f"the request needs {path} = {value!r}, but never says it"
    return None


def _case_hints(case: Case) -> Iterator[str]:
    if case.expected_tool is None:
        yield "make sure that no tool, or mix of tools, can do this"
        return

    intent = _normalize(case.intent)
    if re.match(r"ask (for|the user)\b", intent):
        yield "the request sounds like instructions, not something a user would say"
    # A name like "add" is also an ordinary word, but "read_file" is a giveaway.
    if (
        re.search(r"[^a-z]", case.expected_tool)
        and _normalize(case.expected_tool) in intent
    ):
        yield f"the request names the tool '{case.expected_tool}'"

    for path, value in _simple_values(case.arguments):
        if not is_stated(value, intent):
            shown = repr(value)
            if len(shown) > MAX_VALUE_LENGTH:
                shown = shown[:MAX_VALUE_LENGTH] + "..."
            yield f"the request never says {path} = {shown}"


def _simple_values(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    """Walk nested arguments and yield each text or number with its location."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _simple_values(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _simple_values(item, f"{path}[{index}]")
    elif isinstance(value, str | int | float) and not isinstance(value, bool):
        yield path, value


def is_quoted(value: str, intent: str) -> bool:
    """Whether a request gives a value in quotes, so that it has to be used as it is."""
    quoted = rf"[`\"'“‘]{re.escape(_normalize(value))}[`\"'”’]"
    return re.search(quoted, _normalize(intent)) is not None


def is_stated(value: str | float, intent: str) -> bool:
    intent = _normalize(intent)
    if isinstance(value, str):
        return _normalize(value) in intent
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    # Whole numbers only, so 5 doesn't match the 5 in 50.
    return (
        re.search(rf"(?<![\w.]){re.escape(str(value))}(?!\w|\.\d)", intent) is not None
    )


def _normalize(text: str) -> str:
    return " ".join(text.split()).casefold()
