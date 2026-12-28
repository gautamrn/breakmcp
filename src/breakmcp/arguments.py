"""Compare the arguments an agent passed with the ones in the answer key."""

import json
from typing import Any

MAX_SHOWN_LENGTH = 60
# Arguments that hold what to write, where "./a/" and "a" aren't the same.
TEXT_NAMES = frozenset(
    ("content", "contents", "text", "oldtext", "newtext", "body", "message")
)


def same_arguments(
    expected: dict[str, Any],
    actual: dict[str, Any] | None,
    schema: dict[str, Any] | None,
    folder: str | None,
) -> bool:
    return not differences(expected, actual, schema, folder)


def differences(
    expected: dict[str, Any],
    actual: dict[str, Any] | None,
    schema: dict[str, Any] | None,
    folder: str | None,
) -> list[str]:
    """Describe each argument that is missing, extra, or has another value."""
    if actual is None:
        return ["the arguments weren't a JSON object"]
    properties = (schema or {}).get("properties", {})
    found = []
    # A dict keeps the order and drops repeated names.
    for name in {**expected, **actual}:
        if name not in actual:
            found.append(f"{name} is missing")
            continue
        if name in expected:
            wanted = expected[name]
        elif "default" in properties.get(name, {}):
            # Spelling out a default changes nothing, but any other extra might.
            wanted = properties[name]["default"]
        else:
            found.append(f"{name} wasn't asked for")
            continue
        # The name goes along, since it says whether the value is a path or text.
        if canonical({name: wanted}, folder) != canonical({name: actual[name]}, folder):
            found.append(f"{name} was {_show(actual[name])}, not {_show(wanted)}")
    return found


def canonical(value: Any, folder: str | None) -> str:
    """Write a value so that two ways of saying the same thing look the same."""
    # As JSON, so that true and 1 differ, as they do to the server.
    return json.dumps(_normalize(value, folder), sort_keys=True)


def _show(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    if len(text) > MAX_SHOWN_LENGTH:
        return text[:MAX_SHOWN_LENGTH] + "..."
    return text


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
