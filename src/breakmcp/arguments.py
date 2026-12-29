"""Compare the arguments an agent passed with the ones in the answer key."""

import json
from dataclasses import dataclass
from typing import Any

from breakmcp.review import SEARCH_NAMES, is_quoted, is_stated
from breakmcp.schemas import (
    covers_limit,
    is_optional,
    properties_of,
    resolve,
    show_pair,
)

# Arguments that hold what to write, where "./a/" and "a" aren't the same.
TEXT_NAMES = frozenset(
    ("content", "contents", "text", "oldtext", "newtext", "body", "message")
)


@dataclass(frozen=True)
class Difference:
    text: str
    # Whether it's a mistake for sure. Rewording a search may be just as good.
    certain: bool = True


def grade_arguments(
    expected: dict[str, Any],
    actual: dict[str, Any] | None,
    schema: dict[str, Any] | None,
    folder: str | None,
    intent: str,
    read_only: bool = False,
    exact: bool = False,
) -> bool | None:
    """Whether the arguments are right for a request. None if code can't tell."""
    found = differences(expected, actual, schema, folder, intent, read_only, exact)
    if not found:
        return True
    return False if any(difference.certain for difference in found) else None


def same_arguments(
    expected: dict[str, Any],
    actual: dict[str, Any] | None,
    schema: dict[str, Any] | None,
    folder: str | None,
) -> bool:
    return not differences(expected, actual, schema, folder)


def only_names_parents(
    arguments: dict[str, Any], wanted: dict[str, Any], folder: str | None
) -> bool:
    """Whether `arguments` only name folders that a file in `wanted` goes in."""
    # Options such as recursive=true don't name anything.
    named = [value for value in arguments.values() if not isinstance(value, bool)]
    if not named or not all(isinstance(value, str) for value in named):
        return False
    files = [
        _relative_path(value, folder).replace("\\", "/")
        for name, value in wanted.items()
        if isinstance(value, str) and name.casefold() not in TEXT_NAMES
    ]
    parents = [_relative_path(value, folder).replace("\\", "/") for value in named]
    return all(any(f.startswith(f"{parent}/") for f in files) for parent in parents)


def differences(
    expected: dict[str, Any],
    actual: dict[str, Any] | None,
    schema: dict[str, Any] | None,
    folder: str | None,
    intent: str | None = None,
    read_only: bool = False,
    exact: bool = False,
) -> list[Difference]:
    """Describe each argument that is missing, extra, or has another value.

    Every one counts as a sure mistake, unless the request is given as `intent`.
    On a `read_only` tool, an extra option such as a limit may be harmless.
    A larger limit passes, unless `exact` is set.
    """
    if actual is None:
        return [Difference("the arguments weren't a JSON object")]
    root = schema or {}
    found: list[Difference] = []

    def fields(wanted: dict, given: dict, shape: dict, prefix: str) -> None:
        properties = properties_of(shape)
        # A dict keeps the order and drops repeated names.
        for name in {**wanted, **given}:
            where, inner = prefix + name, resolve(properties.get(name), root)
            if name not in given:
                found.append(Difference(f"{where} is missing"))
                continue
            if name in wanted:
                larger = covers_limit(name, wanted[name], given[name])
                if not (larger and intent is not None and not exact):
                    compare(name, where, wanted[name], given[name], inner)
                continue
            before = len(found)
            if "default" in inner:
                # Spelling out a default changes nothing, but any other extra might.
                compare(name, where, inner["default"], given[name], inner)
            else:
                found.append(Difference(f"{where} wasn't asked for"))
            if read_only and intent is not None and is_optional(name, shape):
                found[before:] = [Difference(d.text, False) for d in found[before:]]

    def compare(name: str, where: str, wanted: Any, given: Any, shape: dict) -> None:
        # The name goes along, since it says whether the value is a path or text.
        if canonical({name: wanted}, folder) == canonical({name: given}, folder):
            return
        if isinstance(wanted, dict) and isinstance(given, dict):
            fields(wanted, given, shape, f"{where}.")
        elif _paired_objects(wanted, given):
            items = resolve(shape.get("items"), root)
            for index, pair in enumerate(zip(wanted, given, strict=True)):
                fields(*pair, items, f"{where}[{index}].")
        else:
            was, should = show_pair(given, wanted)
            free = intent and _is_free_text(name, wanted, given, intent)
            found.append(Difference(f"{where} was {was}, not {should}", not free))

    fields(expected, actual, resolve(root, root), "")
    return found


def _paired_objects(wanted: Any, given: Any) -> bool:
    """Whether both are lists of objects that can be compared one by one."""
    return (
        isinstance(wanted, list)
        and isinstance(given, list)
        and len(wanted) == len(given)
        and all(isinstance(item, dict) for item in (*wanted, *given))
    )


def _is_free_text(name: str, wanted: Any, given: Any, intent: str) -> bool:
    """Whether the agent had to choose the words, so that others may be as good."""
    if not isinstance(wanted, str) or not isinstance(given, str):
        return False
    if not given.strip():
        return False
    if name.casefold() in SEARCH_NAMES:
        return not is_quoted(wanted, intent)
    # Paths, codes, and so on have no spaces, and only one way to write them.
    return len(wanted.split()) > 1 and not is_stated(wanted, intent)


def canonical(value: Any, folder: str | None) -> str:
    """Write a value so that two ways of saying the same thing look the same."""
    # As JSON, so that true and 1 differ, as they do to the server.
    return json.dumps(_normalize(value, folder), sort_keys=True)


def _normalize(value: Any, folder: str | None, is_text: bool = False) -> Any:
    if isinstance(value, dict):
        return {
            key: _normalize(item, folder, is_text=key.casefold() in TEXT_NAMES)
            for key, item in value.items()
        }
    if isinstance(value, list):
        items = [_normalize(item, folder, is_text) for item in value]
        # Order rarely matters for text, such as paths to read. For numbers, such as
        # a latitude and longitude, it usually does.
        if all(isinstance(item, str) for item in items):
            return sorted(items)
        return items
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and not is_text:
        return _relative_path(value, folder)
    return value


def _relative_path(text: str, folder: str | None) -> str:
    """Write a path in the run's folder the way cases do: relative, with slashes.

    Other text changes too, but in the same way on both sides of a comparison.
    """
    path = text
    if folder:
        root = folder.replace("\\", "/").rstrip("/")
        path = text.replace("\\", "/")
        # Windows ignores case in paths.
        if path.casefold() == root.casefold():
            return "."
        if path.casefold().startswith(root.casefold() + "/"):
            path = path[len(root) + 1 :]
    if path in ("", "/"):
        return path
    return path.removeprefix("./").rstrip("/") or "."
