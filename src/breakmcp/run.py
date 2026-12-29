"""Let a model attempt a request with a server's tools."""

import json
import time
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from pathlib import Path
from typing import TextIO

import httpx2
from mcp import Client, MCPError, StdioServerParameters, Tool
from mcp.shared.exceptions import ConnectionClosedError
from pydantic import ValidationError

from breakmcp.calls import CUT_OFF
from breakmcp.connect import ConnectError, connect
from breakmcp.faults import FaultPlan, FaultProxy
from breakmcp.models import Model, ModelError, ToolCall, ToolResult
from breakmcp.sandbox import SandboxError, fresh_copy
from breakmcp.servers import Server
from breakmcp.trace import Round, Run, Step

# Each round is a paid request, so a confused model can't be left to go on forever.
MAX_ROUNDS = 10


async def run_request(
    request: str,
    server: Server,
    folder: Path | None,
    start_model: Callable[[Sequence[Tool], str | None], Model],
    timeout: float,
    run: Run,
    log: TextIO | None = None,
    fault: FaultPlan | None = None,
) -> None:
    """Attempt one request, recording it in `run` as it goes.

    The server works in a fresh copy of `folder`.
    """
    if folder and not isinstance(server, StdioServerParameters):
        raise SandboxError("--files only works with a server that BreakMCP starts")
    run.fault = fault
    with fresh_copy(folder) if folder else nullcontext() as copy:
        if copy and isinstance(server, StdioServerParameters):
            server = server.model_copy(update={"cwd": str(copy)})
            run.folder = str(copy)
        async with connect(server, timeout, log) as (client, tools):
            info = client.server_info
            run.server = f"{info.name} {info.version}".strip() if info else "unnamed"
            run.tools = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                    "read_only": (
                        tool.annotations.read_only_hint if tool.annotations else None
                    ),
                }
                for tool in tools
            ]
            run.instructions = client.instructions
            model = start_model(tools, client.instructions)
            await agent_loop(request, client, model, timeout, run, fault)


async def agent_loop(
    request: str,
    client: Client,
    model: Model,
    timeout: float,
    run: Run,
    fault: FaultPlan | None = None,
) -> None:
    """Make the calls the model asks for until it answers without asking for one."""
    # Fresh proxy per run so fault counts never leak from one case to the next.
    proxy = FaultProxy(lambda call: _send_to_server(client, call, timeout), fault)
    message: str | list[ToolResult] = request
    for _ in range(MAX_ROUNDS):
        start = time.perf_counter()
        reply = await model(message)
        round_ = Round(reply, time.perf_counter() - start)
        run.rounds.append(round_)
        if reply.cut_off:
            # A long final answer still leaves the calls before it to grade.
            if reply.calls or not reply.text.strip():
                raise ModelError(CUT_OFF)
            run.answer = reply.text
            return
        if not reply.calls:
            run.answer = reply.text
            return
        message = []
        for call in reply.calls:
            start = time.perf_counter()
            result, injected = await _call_tool(proxy, call)
            elapsed = time.perf_counter() - start
            round_.steps.append(Step(call, result, elapsed, fault=injected))
            message.append(result)


async def _call_tool(
    proxy: FaultProxy, call: ToolCall
) -> tuple[ToolResult, str | None]:
    """Validate arguments before the proxy, so broken JSON isn't masked as a fault."""
    error = _argument_error(call)
    if error is not None:
        return ToolResult(call.id, error, True), None
    return await proxy(call)


def _argument_error(call: ToolCall) -> str | None:
    try:
        arguments = json.loads(call.arguments)
    except json.JSONDecodeError as error:
        return f"The arguments were not valid JSON: {error}"
    if not isinstance(arguments, dict):
        return "The arguments were not a JSON object"
    return None


async def _send_to_server(client: Client, call: ToolCall, timeout: float) -> ToolResult:
    """Make one real MCP call. The model is told about errors so it can recover."""
    arguments = json.loads(call.arguments)
    try:
        result = await client.call_tool(
            call.name, arguments, read_timeout_seconds=timeout
        )
    # A dead server isn't the model's fault, so it ends the run.
    except (ConnectionClosedError, httpx2.TransportError) as error:
        raise ConnectError(f"the server stopped during '{call.name}'") from error
    except MCPError as error:
        return ToolResult(call.id, str(error), True)
    except ValidationError:
        return ToolResult(call.id, "The server sent an invalid result", True)

    texts: list[str] = []
    images: list[str] = []
    for block in result.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "image":
            images.append(f"data:{block.mime_type};base64,{block.data}")
        else:
            texts.append(block.model_dump_json(exclude_none=True))
    if not texts and not images and result.structured_content is not None:
        texts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return ToolResult(call.id, "\n".join(texts), bool(result.is_error), tuple(images))
