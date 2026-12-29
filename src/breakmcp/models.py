"""What a model is to the rest of BreakMCP, whichever company it's from."""

import os
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

# Kept plain on purpose: advice on using tools well would hide a server's flaws.
INSTRUCTIONS = "You are a helpful assistant."


class ModelError(Exception):
    """The model could not be reached or gave no usable reply."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    # The JSON exactly as the model wrote it, which may not be valid.
    arguments: str


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    text: str
    is_error: bool = False
    # Images as data URLs.
    images: tuple[str, ...] = ()


@dataclass(frozen=True)
class Usage:
    """The tokens in one request. The input includes the cached and saved tokens."""

    input_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    # In dollars, or None if we don't know the model's price.
    cost: float | None = None


@dataclass(frozen=True)
class Reply:
    text: str
    calls: tuple[ToolCall, ...] = ()
    usage: Usage = Usage()
    # The reply hit the length limit. It still has to be paid for.
    cut_off: bool = False
    # The exact model that replied, since a name can point to newer ones later.
    model: str | None = None


# Sends the user's request, or the results of the last calls, and returns the reply.
# It remembers the conversation, so each case needs a new one.
Model = Callable[[str | Sequence[ToolResult]], Awaitable[Reply]]

# Fills in a form, given instructions, text that many requests share, and the task.
# Raises pydantic's ValidationError if the reply was cut off.
Ask = Callable[[str, str, str, type[BaseModel]], tuple[BaseModel | None, Usage]]


def require_key(name: str) -> None:
    if not os.environ.get(name):
        raise ModelError(f"{name} is not set; run breakmcp login, or add it to .env")


def full_instructions(server_instructions: str | None) -> str:
    # MCP apps pass these on, so leaving them out would be unfair to the server.
    if not server_instructions:
        return INSTRUCTIONS
    return (
        f"{INSTRUCTIONS}\n\nAbout the tools, from their server:\n{server_instructions}"
    )


def safe_names(names: Sequence[str], letter_first: bool = False) -> dict[str, str]:
    """Give each tool a name that every company accepts, changing as few as possible.

    MCP allows names such as files.look, but one of those gets a request rejected.
    With `letter_first`, a name can't start with a digit or a dash either.
    """
    first = r"(?![0-9-])" if letter_first else ""
    valid = re.compile(first + r"[a-zA-Z0-9_-]{1,64}")
    sent = {name: name for name in names if valid.fullmatch(name)}
    for name in names:
        if name in sent:
            continue
        base = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:60] or "tool"
        if letter_first and base[0] in "-0123456789":
            base = f"_{base[:59]}"
        new, number = base, 2
        while new in sent.values():
            new, number = f"{base}_{number}", number + 1
        sent[name] = new
    return sent
