"""Look up the parts of a tool's input schema."""

import json
from typing import Any

MAX_SHOWN_LENGTH = 60
# How much of the text before a difference to show.
CONTEXT = 15


def resolve(schema: Any, root: dict[str, Any]) -> dict[str, Any]:
    """Follow a reference inside the schema, and unwrap "this or null"."""
    if not isinstance(schema, dict):
        return {}
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/"):
        target: Any = root
        for part in ref[2:].split("/"):
            target = target.get(part) if isinstance(target, dict) else None
        schema = target if isinstance(target, dict) else {}
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if isinstance(branches, list):
            others = [b for b in branches if b != {"type": "null"}]
            if len(others) == 1 and isinstance(others[0], dict):
                inner = others[0]
                if "$ref" in inner:
                    inner = resolve(inner, root)
                return {**schema, **inner}
    return schema


def properties_of(schema: dict[str, Any]) -> dict[str, Any]:
    properties = schema.get("properties")
    return properties if isinstance(properties, dict) else {}


def is_optional(name: str, schema: dict[str, Any]) -> bool:
    """Whether the schema lists `name` and doesn't require it."""
    required = schema.get("required") or ()
    return name in properties_of(schema) and name not in required


# Options that say how much to return, where more than asked for still includes it.
LIMIT_NAMES = frozenset(
    ("limit", "max_results", "maxresults", "page_size", "pagesize", "per_page")
    + ("max_length", "max_bytes", "max_items", "top_k", "topk")
)


def covers_limit(name: str, wanted: Any, given: Any) -> bool:
    """Whether `given` is a limit at least as large as `wanted`."""
    numbers = all(
        isinstance(value, int | float) and not isinstance(value, bool)
        for value in (wanted, given)
    )
    return numbers and name.casefold() in LIMIT_NAMES and given >= wanted


def show_pair(given: Any, wanted: Any) -> tuple[str, str]:
    """Write two values, starting near where they differ if they're long."""
    texts = [json.dumps(value, ensure_ascii=False) for value in (given, wanted)]
    same = 0
    for a, b in zip(*texts, strict=False):
        if a != b:
            break
        same += 1
    start = 0
    if max(map(len, texts)) > MAX_SHOWN_LENGTH and same > MAX_SHOWN_LENGTH // 2:
        start = same - CONTEXT
    shown = []
    for text in texts:
        part = text[start : start + MAX_SHOWN_LENGTH]
        if start:
            part = "..." + part
        if len(text) > start + MAX_SHOWN_LENGTH:
            part += "..."
        shown.append(part)
    return shown[0], shown[1]
