"""Talk to Google's Gemini models. Only this file knows about their format."""

import asyncio
import base64
import json
import os
from collections.abc import Sequence
from typing import Any

import httpx2
from google import genai
from google.genai import types
from google.genai.errors import APIError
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

# Gemini's thinking counts too, so this needs more room than an answer does.
MAX_OUTPUT_TOKENS = 16_000
# The waits double from 1 second, so this outlasts a limit on requests per minute,
# which the free tier reaches quickly.
ATTEMPTS = 7
# In seconds, for all attempts together. Busy models can leave a request hanging.
TIME_LIMIT = 240
FAILURES = (APIError, httpx2.HTTPError)


def gemini_model(
    name: str, tools: Sequence[Tool], server_instructions: str | None = None
) -> Model:
    """Start a conversation with a Gemini model that can ask for these tools."""
    require_key("GEMINI_API_KEY")
    sent_names = safe_names([tool.name for tool in tools], letter_first=True)
    real_names = {sent: name for name, sent in sent_names.items()}
    functions = [
        types.FunctionDeclaration(
            name=sent_names[tool.name],
            description=tool.description or "",
            parameters_json_schema=tool.input_schema,
        )
        for tool in tools
    ]
    config = types.GenerateContentConfig(
        system_instruction=full_instructions(server_instructions),
        tools=[types.Tool(function_declarations=functions)] if functions else None,
        max_output_tokens=MAX_OUTPUT_TOKENS,
    )
    history: list[types.Content] = []
    # Results have to repeat the name of the call they are for.
    asked: dict[str, types.FunctionCall] = {}

    async def send(message: str | Sequence[ToolResult]) -> Reply:
        if isinstance(message, str):
            parts = [types.Part(text=message)]
        else:
            parts = [_to_gemini(result, asked[result.call_id]) for result in message]
        history.append(types.Content(role="user", parts=parts))
        response = await _generate(name, history, config)
        content, cut_off = _read(response)
        # Has signatures of Gemini's thinking, which must be sent back as they came.
        history.append(content)
        calls = []
        for part in content.parts or []:
            if call := part.function_call:
                # Older models don't number their calls.
                number = call.id or f"call-{len(asked) + 1}"
                asked[number] = call
                arguments = json.dumps(call.args or {}, ensure_ascii=False)
                real_name = real_names.get(call.name, call.name)
                calls.append(ToolCall(number, real_name, arguments))
        usage = _to_usage(name, response.usage_metadata)
        version = response.model_version
        return Reply(_text(content), tuple(calls), usage, cut_off, version)

    return send


def gemini_asker(model: str) -> Ask:
    require_key("GEMINI_API_KEY")

    def ask(
        instructions: str, shared: str, task: str, form: type[BaseModel]
    ) -> tuple[BaseModel | None, Usage]:
        config = types.GenerateContentConfig(
            system_instruction=instructions,
            response_mime_type="application/json",
            response_schema=form,
            max_output_tokens=MAX_OUTPUT_TOKENS,
        )
        response = asyncio.run(_generate(model, shared + task, config))
        content, _ = _read(response)
        filled = form.model_validate_json(_text(content))
        return filled, _to_usage(model, response.usage_metadata)

    return ask


async def _generate(
    model: str,
    contents: str | list[types.Content],
    config: types.GenerateContentConfig,
) -> types.GenerateContentResponse:
    """Send one request, trying again if Google is busy."""
    retry = types.HttpRetryOptions(attempts=ATTEMPTS)
    # The key is passed by hand, since Google's library would prefer a GOOGLE_API_KEY.
    client = genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(retry_options=retry),
    )
    try:
        # Closed after each request, so no connection outlives its run.
        async with asyncio.timeout(TIME_LIMIT), client.aio as connection:
            return await connection.models.generate_content(
                model=model, contents=contents, config=config
            )
    except TimeoutError as error:
        raise ModelError(
            f"{model} didn't answer within {TIME_LIMIT} seconds, so it may be "
            "overloaded; try again later, or choose another model"
        ) from error
    except FAILURES as error:
        raise ModelError(f"Gemini request failed: {error}") from error


def _read(response: types.GenerateContentResponse) -> tuple[types.Content, bool]:
    """Return what the model said, and whether it was cut off."""
    if not response.candidates:
        raise ModelError("Gemini's safety filter stopped the request")
    [reply] = response.candidates
    cut_off = reply.finish_reason == types.FinishReason.MAX_TOKENS
    if not cut_off and reply.finish_reason != types.FinishReason.STOP:
        reason = reply.finish_reason.name if reply.finish_reason else "no reason given"
        raise ModelError(f"Gemini stopped its reply: {reason}")
    return reply.content or types.Content(role="model", parts=[]), cut_off


def _text(content: types.Content) -> str:
    parts = content.parts or []
    return "".join(part.text for part in parts if part.text and not part.thought)


def _to_usage(model: str, usage: types.GenerateContentResponseUsageMetadata) -> Usage:
    """Count the tokens in a Gemini response, and price them."""
    total = usage.prompt_token_count or 0
    cached = usage.cached_content_token_count or 0
    # Unlike the others, Google leaves the thinking out of the output.
    output = (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
    return Usage(total, cached, 0, output, cost_of(model, total, cached, 0, output))


def _to_gemini(result: ToolResult, call: types.FunctionCall) -> types.Part:
    images = []
    for url in result.images:
        kind, data = url.removeprefix("data:").split(";base64,", 1)
        blob = types.FunctionResponseBlob(mime_type=kind, data=base64.b64decode(data))
        images.append(types.FunctionResponsePart(inline_data=blob))
    response: dict[str, Any] = {"error" if result.is_error else "output": result.text}
    return types.Part(
        function_response=types.FunctionResponse(
            id=call.id, name=call.name, response=response, parts=images or None
        )
    )
