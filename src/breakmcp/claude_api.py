"""Talk to Anthropic's Claude models. Only this file knows about their format."""

import json
from collections.abc import Sequence
from typing import Any

from anthropic import Anthropic, AnthropicError, AsyncAnthropic
from mcp import Tool
from pydantic import BaseModel

from breakmcp.models import (
    Ask,
    Model,
    ModelError,
    Reply,
    ToolCall,
    ToolResult,
    Usage,
    full_instructions,
    require_key,
    safe_names,
)
from breakmcp.prices import cost_of

# Claude's thinking counts too, so this needs more room than an answer does.
MAX_OUTPUT_TOKENS = 16_000
TIMEOUT = 300
# Claude only reuses what it was asked to save. That makes repeated input far cheaper.
SAVE = {"type": "ephemeral"}


def claude_model(
    name: str, tools: Sequence[Tool], server_instructions: str | None = None
) -> Model:
    """Start a conversation with a Claude model that can ask for these tools."""
    require_key("ANTHROPIC_API_KEY")
    sent_names = safe_names([tool.name for tool in tools])
    real_names = {sent: name for name, sent in sent_names.items()}
    functions = [
        {
            "name": sent_names[tool.name],
            "description": tool.description or "",
            "input_schema": tool.input_schema,
        }
        for tool in tools
    ]
    # Saved separately, since the tools and this are the same in every conversation.
    text = full_instructions(server_instructions)
    system = [{"type": "text", "text": text, "cache_control": SAVE}]
    history: list[Any] = []

    async def send(message: str | Sequence[ToolResult]) -> Reply:
        # All results have to go back together, in one message.
        content = (
            message
            if isinstance(message, str)
            else [_to_claude(result) for result in message]
        )
        history.append({"role": "user", "content": content})
        try:
            # Closed after each request, so no connection outlives its run.
            async with AsyncAnthropic(timeout=TIMEOUT) as client:
                response = await client.messages.create(
                    model=name,
                    system=system,
                    messages=history,
                    tools=functions,
                    max_tokens=MAX_OUTPUT_TOKENS,
                    cache_control=SAVE,
                )
        except AnthropicError as error:
            raise ModelError(f"Anthropic request failed: {error}") from error
        if response.stop_reason == "refusal":
            raise ModelError("Anthropic's safety filter stopped the reply")
        # Has Claude's thinking in it, which must be sent back exactly as it came.
        history.append({"role": "assistant", "content": response.content})
        calls = tuple(
            ToolCall(
                block.id,
                real_names.get(block.name, block.name),
                json.dumps(block.input, ensure_ascii=False),
            )
            for block in response.content
            if block.type == "tool_use"
        )
        text = "".join(b.text for b in response.content if b.type == "text")
        cut_off = response.stop_reason in (
            "max_tokens",
            "model_context_window_exceeded",
        )
        usage = _to_usage(name, response.usage)
        return Reply(text, calls, usage, cut_off, response.model)

    return send


def claude_asker(model: str) -> Ask:
    require_key("ANTHROPIC_API_KEY")
    client = Anthropic(timeout=TIMEOUT)

    def ask(
        instructions: str, shared: str, task: str, form: type[BaseModel]
    ) -> tuple[BaseModel | None, Usage]:
        content = [
            {"type": "text", "text": shared, "cache_control": SAVE},
            {"type": "text", "text": task},
        ]
        try:
            response = client.messages.parse(
                model=model,
                system=instructions,
                messages=[{"role": "user", "content": content}],
                output_format=form,
                max_tokens=MAX_OUTPUT_TOKENS,
            )
        except AnthropicError as error:
            raise ModelError(f"Anthropic request failed: {error}") from error
        return response.parsed_output, _to_usage(model, response.usage)

    return ask


def _to_usage(model: str, usage: Any) -> Usage:
    """Count the tokens in a Claude response, and price them."""
    cached = usage.cache_read_input_tokens or 0
    saved = usage.cache_creation_input_tokens or 0
    # Unlike OpenAI, Anthropic leaves those two out of the input tokens.
    total = usage.input_tokens + cached + saved
    cost = cost_of(model, total, cached, saved, usage.output_tokens)
    return Usage(total, cached, saved, usage.output_tokens, cost)


def _to_claude(result: ToolResult) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    if result.text:  # Claude rejects empty text.
        content.append({"type": "text", "text": result.text})
    for url in result.images:
        kind, data = url.removeprefix("data:").split(";base64,", 1)
        source = {"type": "base64", "media_type": kind, "data": data}
        content.append({"type": "image", "source": source})
    return {
        "type": "tool_result",
        "tool_use_id": result.call_id,
        "content": content,
        "is_error": result.is_error,
    }
