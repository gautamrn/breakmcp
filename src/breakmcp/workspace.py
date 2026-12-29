"""Start a local server inside a copy of the practice files."""

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from mcp import StdioServerParameters, Tool

from breakmcp.connect import fetch_tools
from breakmcp.sandbox import SandboxError, fresh_copy
from breakmcp.servers import Server


@contextmanager
def in_workspace(server: Server, folder: Path | None) -> Iterator[Server]:
    """Give a server that starts in a fresh copy of `folder`, if there is one."""
    if folder is None:
        yield server
        return
    if not isinstance(server, StdioServerParameters):
        raise SandboxError("--files only works with a server that BreakMCP starts")
    with fresh_copy(folder) as copy:
        yield move_into(server, folder, copy)


def tools_of(server: Server, folder: Path | None, timeout: float) -> list[Tool]:
    """List a server's tools, starting it where the runs will start it."""
    with in_workspace(server, folder) as target:
        return asyncio.run(fetch_tools(target, timeout))


def move_into(
    server: StdioServerParameters, folder: Path, copy: Path
) -> StdioServerParameters:
    """Start `server` in `copy`, keeping the paths it was given pointing right."""
    root = folder.resolve()

    def fix(text: str) -> str:
        path = Path(text)
        if not text or path.is_absolute() or text.startswith("-"):
            return text
        try:
            # Paths inside the practice folder are meant to be relative to it.
            if (copy / path).exists() or not path.exists():
                return text
            found = path.resolve()
        except (OSError, ValueError):
            return text
        if found.is_relative_to(root):
            return str(copy / found.relative_to(root))
        return str(found)

    def fix_arg(arg: str) -> str:
        name, equals, value = arg.partition("=")
        if equals and name.startswith("-"):
            return f"{name}={fix(value)}"
        return fix(arg)

    command = server.command
    if os.sep in command or "/" in command:
        command = fix(command)
    return server.model_copy(
        update={
            "command": command,
            "args": [fix_arg(arg) for arg in server.args],
            "cwd": str(copy),
        }
    )
