"""Talk to OpenAI's models. Only this file knows the format for conversations."""

from collections.abc import Sequence
from typing import Any

from mcp import Tool
from openai import AsyncOpenAI, OpenAI, OpenAIError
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

MAX_OUTPUT_TOKENS = 4000


def openai_client(model: str) -> OpenAI:
    if model.startswith(("claude-", "gemini-")):
        raise ModelError(f"only OpenAI models can judge or review, not '{model}'")
    require_key("OPENAI_API_KEY")
    return OpenAI(timeout=60)


def openai_model(
    name: str, tools: Sequence[Tool], server_instructions: str | None = None
) -> Model:
    """Start a conversation with an OpenAI model that can ask for these tools."""
    require_key("OPENAI_API_KEY")
    sent_names = safe_names([tool.name for tool in tools])
    real_names = {sent: name for name, sent in sent_names.items()}
    functions = [
        {
            "type": "function",
            "name": sent_names[tool.name],
            "description": tool.description,
            "parameters": tool.input_schema,
            "strict": False,
        }
        for tool in tools
    ]
    history: list[Any] = []

    async def send(message: str | Sequence[ToolResult]) -> Reply:
        if isinstance(message, str):
            history.append({"role": "user", "content": message})
        else:
            history.extend(_to_openai(result) for result in message)
        try:
            # Closed after each request, so no connection outlives its run.
            async with AsyncOpenAI(timeout=60) as client:
                response = await client.responses.create(
                    model=name,
                    instructions=full_instructions(server_instructions),
                    input=history,
                    tools=functions,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                )
        except OpenAIError as error:
            raise ModelError(f"OpenAI request failed: {error}") from error
        if response.status not in ("completed", "incomplete"):
            raise ModelError(f"the model's reply was {response.status}")
        history.extend(response.output)
        calls = tuple(
            ToolCall(item.call_id, real_names.get(item.name, item.name), item.arguments)
            for item in response.output
            if item.type == "function_call"
        )
        usage = to_usage(name, response.usage)
        cut_off = response.status == "incomplete"
        return Reply(response.output_text, calls, usage, cut_off, response.model)

    return send


def openai_asker(model: str) -> Ask:
    client = openai_client(model)

    def ask(
        instructions: str, shared: str, task: str, form: type[BaseModel]
    ) -> tuple[BaseModel | None, Usage]:
        try:
            response = client.responses.parse(
                model=model,
                instructions=instructions,
                input=shared + task,
                text_format=form,
                max_output_tokens=MAX_OUTPUT_TOKENS,
            )
        except OpenAIError as error:
            raise ModelError(f"OpenAI request failed: {error}") from error
        return response.output_parsed, to_usage(model, response.usage)

    return ask


def to_usage(model: str, usage: Any) -> Usage:
    """Count the tokens in an OpenAI response, and price them."""
    total, output = usage.input_tokens, usage.output_tokens
    cached = usage.input_tokens_details.cached_tokens
    saved = usage.input_tokens_details.cache_write_tokens
    cost = cost_of(model, total, cached, saved, output)
    return Usage(total, cached, saved, output, cost)


def _to_openai(result: ToolResult) -> dict[str, Any]:
    output: list[dict[str, Any]] = [{"type": "input_text", "text": result.text}]
    output += [{"type": "input_image", "image_url": url} for url in result.images]
    return {
        "type": "function_call_output",
        "call_id": result.call_id,
        "output": output if result.images else result.text,
    }
