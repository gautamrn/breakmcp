"""Connect to MCP servers."""

import asyncio
import re
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, TextIO

import httpx2
from mcp import Client, MCPError, StdioServerParameters, Tool
from mcp.client import ClientMiddleware
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client
from pydantic import ValidationError

from breakmcp.clean import clean
from breakmcp.servers import RemoteServer, Server, display_name

DEFAULT_TIMEOUT = 30.0

# A key or some patience would fix these, so they say nothing about the agent.
REFUSALS = {
    401: "it needs a key or login; pass a key with --header",
    403: "the key or login was refused",
    429: "too many requests; try again later",
    502: "the server is down",
    503: "the server is down",
    504: "the server is down",
}

CONNECTION_ERRORS = (MCPError, httpx2.TransportError, httpx2.InvalidURL)


class ConnectError(Exception):
    """The server could not be reached or did not respond as an MCP server."""


class UnavailableError(ConnectError):
    """The server turned a request away, whatever the tool was."""


class _Refused(httpx2.TransportError):
    """Raised inside the SDK, which would hide the HTTP status otherwise."""


async def fetch_tools(server: Server, timeout: float = DEFAULT_TIMEOUT) -> list[Tool]:
    """Connect to a server and return every valid tool, warning about the others."""
    invalid: list[str] = []
    async with connect(server, timeout, invalid=invalid) as (_, tools):
        for problem in invalid:
            print(clean(f"warning: ignoring {problem}"), file=sys.stderr)
        return tools


@asynccontextmanager
async def connect(
    server: Server,
    timeout: float = DEFAULT_TIMEOUT,
    log: TextIO | None = None,
    invalid: list[str] | None = None,
) -> AsyncIterator[tuple[Client, list[Tool]]]:
    """Connect to a server, and give a client for it and every tool it lists.

    Raises ConnectError if the server is broken or takes over `timeout` seconds to
    connect. The time spent using the client afterwards doesn't count. A local
    server's messages go to the file `log`, or to the terminal without one. Tools
    that break the MCP rules are left out, and described in `invalid`.
    """
    name = display_name(server)
    target: Any = server
    drop_invalid = _tool_filter([] if invalid is None else invalid)
    if log and isinstance(server, StdioServerParameters):
        target = stdio_client(server, errlog=log)
    elif isinstance(server, RemoteServer):
        target = _open_remote(server)
    caller_error: Exception | None = None
    try:
        async with (
            asyncio.timeout(timeout) as limit,
            Client(
                target, validate_tool_results=False, middleware=[drop_invalid]
            ) as client,
        ):
            # The client would wrap errors in a group, so raise them once it's closed.
            try:
                tools = await _list_all_tools(client)
            except ValidationError as error:
                reason = error.errors()[0]["msg"]
                caller_error = ConnectError(
                    f"'{name}' sent an invalid list of tools: {reason}"
                )
            else:
                limit.reschedule(None)
                try:
                    yield client, tools
                except Exception as error:  # noqa: BLE001
                    caller_error = error
    # TimeoutError is a kind of OSError, so it has to be caught first.
    except TimeoutError as error:
        raise ConnectError(f"'{name}' did not respond within {timeout:g}s") from error
    except OSError as error:
        hint = "; if it's a URL, start it with https://" if _is_bare_url(name) else ""
        raise ConnectError(
            f"could not start '{name}': {error.strerror}{hint}"
        ) from error
    except CONNECTION_ERRORS as error:
        raise _connect_error(name, error) from error
    except ExceptionGroup as group:
        _, unexpected = group.split(CONNECTION_ERRORS)
        if unexpected is not None:
            raise
        raise _connect_error(name, _first_error(group)) from group
    if caller_error is not None:
        raise caller_error


@asynccontextmanager
async def _open_remote(server: RemoteServer) -> AsyncIterator[Any]:
    # A slow tool may take minutes to reply. Other limits stop the calls sooner.
    async with (
        httpx2.AsyncClient(
            headers=dict(server.headers),
            timeout=httpx2.Timeout(30, read=300),
            event_hooks={"response": [_stop_if_refused]},
        ) as http,
        streamable_http_client(server.url, http_client=http) as streams,
    ):
        yield streams


async def _stop_if_refused(response: httpx2.Response) -> None:
    meaning = REFUSALS.get(response.status_code)
    # Servers may refuse the SDK's optional GET request and still work.
    if meaning and response.request.method == "POST":
        raise _Refused(f"HTTP {response.status_code}, {meaning}")


async def _list_all_tools(client: Client) -> list[Tool]:
    tools: list[Tool] = []
    cursor: str | None = None
    while True:
        page = await client.list_tools(cursor=cursor)
        tools.extend(page.tools)
        if page.next_cursor is None:
            return tools
        cursor = page.next_cursor


def _tool_filter(invalid: list[str]) -> ClientMiddleware:
    """Remove invalid tools from each reply, before the SDK rejects all of it."""

    async def drop_invalid(message: Any, call_next: Any) -> Any:
        result = await call_next(message)
        if message.method != "tools/list" or not isinstance(result.get("tools"), list):
            return result
        valid = []
        for tool in result["tools"]:
            problem = _tool_problem(tool)
            if problem is None:
                valid.append(tool)
            else:
                invalid.append(problem)
        return {**result, "tools": valid}

    return drop_invalid


def _tool_problem(tool: Any) -> str | None:
    try:
        parsed = Tool.model_validate(tool, by_name=False)
    except ValidationError as error:
        name = tool.get("name") if isinstance(tool, dict) else None
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        return f"tool '{name}': {where}: {first['msg']}"
    if parsed.input_schema.get("type") != "object":
        return f"tool '{parsed.name}': its input schema isn't an object"
    return None


def _connect_error(name: str, error: Exception) -> ConnectError:
    kind = UnavailableError if isinstance(error, _Refused) else ConnectError
    return kind(f"MCP connection to '{name}' failed: {error}")


def _is_bare_url(name: str) -> bool:
    """Whether a command looks like example.com/mcp or localhost:8000/mcp."""
    return bool(re.match(r"(localhost|[\w-]+(\.[\w-]+)+)(:\d+)?/", name))


def _first_error(error: Exception) -> Exception:
    """Unwrap nested exception groups down to a real error."""
    while isinstance(error, ExceptionGroup):
        error = error.exceptions[0]
    return error
