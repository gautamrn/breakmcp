"""Pick the company to ask from a model's name.

Their libraries are slow to load, so only the one that's needed is. OpenAI's is always
loaded, since the judge and the reviewer use it.
"""

from collections.abc import Sequence

from mcp import Tool

from breakmcp.models import Ask, Model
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
            from breakmcp.claude_api import claude_model as start
        case "google":
            from breakmcp.gemini_api import gemini_model as start
        case _:
            start = openai_model
    return start(name, tools, server_instructions)


def connect_asker(model: str) -> Ask:
    """Return a way to have a model fill in forms. Raises ModelError without a key."""
    match provider_of(model):
        case "anthropic":
            from breakmcp.claude_api import claude_asker as start
        case "google":
            from breakmcp.gemini_api import gemini_asker as start
        case _:
            start = openai_asker
    return start(model)
