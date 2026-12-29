"""Ask before calling tools that could change real data."""

from collections.abc import Collection, Sequence
from pathlib import Path

from mcp import Tool

MAX_SHOWN = 5


class SafetyError(Exception):
    """A command could change real data, and the user hasn't agreed to that."""


def guard_writes(
    tools: Sequence[Tool],
    called: Collection[str] | None,
    folder: Path | None,
    allowed: bool,
) -> None:
    """Raise SafetyError if a tool might write to something other than a copy.

    `called` names the tools that will be used, or is None if any of them could be.
    """
    # With a folder, the server starts in a copy of it.
    if allowed or folder:
        return
    risky = [
        tool.name
        for tool in tools
        if (called is None or tool.name in called) and not is_read_only(tool)
    ]
    if not risky:
        return
    shown = ", ".join(risky[:MAX_SHOWN])
    if len(risky) > MAX_SHOWN:
        shown += f", and {len(risky) - MAX_SHOWN} more"
    raise SafetyError(
        f"these tools aren't marked read-only, so they could change real data: {shown}. "
        "Use --files to work on a copy of a folder, or --allow-writes if changes are fine"
    )


def safer_command(typed: Sequence[str], remote: bool) -> str:
    """Show the command the user typed with the option it needs added."""
    words = [f'"{word}"' if " " in word or not word else word for word in typed]
    option = ["--allow-writes"] if remote else ["--files", "<folder>"]
    command = " ".join(["breakmcp", *words[:1], *option, *words[1:]])
    return f"Try: {command}"


def is_read_only(tool: Tool) -> bool:
    """Whether the server says so. Without a hint, MCP says to assume it can write."""
    return tool.annotations is not None and tool.annotations.read_only_hint is True
