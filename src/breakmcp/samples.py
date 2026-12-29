"""Look at what a server holds, so cases can use IDs and names that exist."""

import asyncio
import json
import os
from collections.abc import Sequence
from typing import TextIO

from mcp import MCPError, Tool
from pydantic import ValidationError

from breakmcp.connect import CONNECTION_ERRORS, ConnectError, connect
from breakmcp.introspect import is_deprecated, required_args
from breakmcp.safety import is_read_only
from breakmcp.screen import working
from breakmcp.servers import Server

MAX_TOOLS = 3
MAX_LENGTH = 3000


def sample_tools(tools: Sequence[Tool]) -> list[Tool]:
    """Read-only tools that need no arguments, such as one that lists everything."""
    found = [
        tool
        for tool in tools
        if is_read_only(tool)
        and not required_args(tool.input_schema)
        and not is_deprecated(tool)
    ]
    # Tools named like lists usually show the most useful IDs.
    found.sort(key=lambda tool: "list" not in tool.name.casefold())
    return found[:MAX_TOOLS]


def samples_for(
    server: Server, tools: Sequence[Tool], timeout: float, files: str | None
) -> tuple[str, ...]:
    """Samples to pass on to the case writer. Practice files already show enough."""
    if files or not sample_tools(tools):
        return ()
    with working("Looking at what the server holds..."):
        found = collect_samples(server, tools, timeout)
    return (found,) if found else ()


def collect_samples(server: Server, tools: Sequence[Tool], timeout: float) -> str:
    """Call a few read-only tools and describe what they returned."""
    chosen = sample_tools(tools)
    if not chosen:
        return ""
    try:
        with open(os.devnull, "w", encoding="utf-8") as log:
            return asyncio.run(_collect(server, chosen, timeout, log))
    except (ConnectError, OSError, *CONNECTION_ERRORS):
        return ""  # Samples only help, so cases are written without them.


async def _collect(
    server: Server, tools: Sequence[Tool], timeout: float, log: TextIO
) -> str:
    parts = []
    async with connect(server, timeout, log) as (client, _):
        for tool in tools:
            try:
                result = await client.call_tool(
                    tool.name, {}, read_timeout_seconds=timeout
                )
            except (MCPError, ValidationError):
                continue
            if result.is_error:
                continue
            text = "\n".join(b.text for b in result.content if b.type == "text")
            if not text and result.structured_content is not None:
                text = json.dumps(result.structured_content, ensure_ascii=False)
            if text.strip():
                parts.append(f"{tool.name} returned:\n{text[:MAX_LENGTH]}")
    return "\n\n".join(parts)
