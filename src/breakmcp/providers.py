"""Pick the company to ask from a model's name.

Anthropic's library is slow to load, so that only happens if a Claude model is used.
"""

from collections.abc import Sequence

from mcp import Tool

from breakmcp.models import Ask, Model
from breakmcp.openai_api import openai_asker, openai_model


def provider_of(model: str) -> str:
    return "anthropic" if model.startswith("claude-") else "openai"


def connect_model(
    name: str, tools: Sequence[Tool], server_instructions: str | None = None
) -> Model:
    """Start a conversation with a model. Raises ModelError if its key isn't set."""
    if provider_of(name) == "anthropic":
        from breakmcp.claude_api import claude_model

        return claude_model(name, tools, server_instructions)
    return openai_model(name, tools, server_instructions)


def connect_asker(model: str) -> Ask:
    """Return a way to have a model fill in forms. Raises ModelError without a key."""
    if provider_of(model) == "anthropic":
        from breakmcp.claude_api import claude_asker

        return claude_asker(model)
    return openai_asker(model)
