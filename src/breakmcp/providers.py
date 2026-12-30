"""Pick the company to ask from a model's name.

Their libraries are slow to load, so only the one that's needed is. OpenAI's is always
loaded, since the judge and the reviewer use it.
"""

from collections.abc import Sequence
from types import ModuleType

from mcp import Tool

from breakmcp.models import Ask, Model, ModelError
from breakmcp.openai_api import openai_asker, openai_model


def provider_of(model: str) -> str:
    if model.startswith("claude-"):
        return "anthropic"
    return "google" if model.startswith("gemini-") else "openai"


def connect_model(
    name: str, tools: Sequence[Tool], server_instructions: str | None = None
) -> Model:
    """Start a conversation with a model. Raises ModelError if its key isn't set."""
    match provider_of(name):
        case "anthropic":
            start = _claude().claude_model
        case "google":
            from breakmcp.gemini_api import gemini_model as start
        case _:
            start = openai_model
    return start(name, tools, server_instructions)


def connect_asker(model: str) -> Ask:
    """Return a way to have a model fill in forms. Raises ModelError without a key."""
    match provider_of(model):
        case "anthropic":
            start = _claude().claude_asker
        case "google":
            from breakmcp.gemini_api import gemini_asker as start
        case _:
            start = openai_asker
    return start(model)


def _claude() -> ModuleType:
    """Load Claude support, whose library is an optional extra."""
    try:
        from breakmcp import claude_api
    except ModuleNotFoundError as error:
        if error.name != "anthropic":
            raise
        raise ModelError(
            "Claude models need an extra; install it with: "
            'pipx install "breakmcp[claude]"'
        ) from error
    return claude_api
