"""Describe the server to test, and keep its keys out of saved files."""

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from mcp import StdioServerParameters

from breakmcp.env_file import read_env_file

HIDDEN = "[hidden]"
# Hiding short values such as "1" or "debug" would garble traces, and keys are longer.
MIN_SECRET_LENGTH = 8


class ServerError(Exception):
    """The options for reaching the server don't make sense."""


@dataclass(frozen=True)
class RemoteServer:
    """A running server, reached by URL (streamable HTTP)."""

    url: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)


# A command to start, or the URL of a running server.
Server = StdioServerParameters | RemoteServer


def is_url(text: str) -> bool:
    return text.startswith(("http://", "https://"))


def build_server(
    target: str, args: Sequence[str], env: Sequence[str], headers: Sequence[str]
) -> Server:
    """Turn the command line into a server, filling in keys from the environment."""
    if is_url(target):
        if env:
            raise ServerError("--env only works with a local server; try --header")
        return RemoteServer(target, dict(_parse_header(text) for text in headers))
    if headers:
        raise ServerError("--header only works with a URL; try --env")
    variables = dict(_parse_variable(text) for text in env)
    return StdioServerParameters(command=target, args=list(args), env=variables or None)


def display_name(server: Server) -> str:
    """Name a server in messages without leaking credentials from its URL."""
    if isinstance(server, StdioServerParameters):
        return server.command
    return urlsplit(server.url).netloc.rpartition("@")[2]


def secrets_of(server: Server) -> list[str]:
    """List the values that saved files must not contain, longest first."""
    if isinstance(server, StdioServerParameters):
        values = list((server.env or {}).values())
    else:
        values = list(server.headers.values())
        # In "Bearer abc123", the key is only the second word.
        values += [word for value in values for word in value.split()]
    long_enough = {value for value in values if len(value) >= MIN_SECRET_LENGTH}
    return sorted(long_enough, key=len, reverse=True)


def hide(value: Any, secrets: Sequence[str]) -> Any:
    """Replace secrets everywhere in text, or in nested lists and dicts of it."""
    if isinstance(value, str):
        for secret in secrets:
            # Arguments are saved as JSON text, where some characters are escaped.
            for form in (secret, json.dumps(secret)[1:-1]):
                value = value.replace(form, HIDDEN)
        return value
    if isinstance(value, dict):
        return {hide(key, secrets): hide(item, secrets) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [hide(item, secrets) for item in value]
    return value


def hide_in_file(path: Path, secrets: Sequence[str]) -> None:
    if secrets and path.exists():
        text = path.read_text(encoding="utf-8", errors="replace")
        path.write_text(hide(text, secrets), encoding="utf-8")


def _parse_variable(text: str) -> tuple[str, str]:
    name, given, value = text.partition("=")
    if not name:
        raise ServerError(f"--env needs NAME or NAME=VALUE, not '{text}'")
    return name, value if given else _look_up(name)


def _parse_header(text: str) -> tuple[str, str]:
    name, _, value = (part.strip() for part in text.partition(":"))
    # The text isn't shown, since it could hold a key.
    if not re.fullmatch(r"[\w-]+", name, re.ASCII) or not value:
        raise ServerError("--header needs the form 'Name: value'")
    value = re.sub(r"\$\{(\w+)\}", lambda match: _look_up(match[1]), value)
    if not (value.isascii() and value.isprintable()):
        raise ServerError(f"the value of the header '{name}' has invalid characters")
    return name, value


def _look_up(name: str) -> str:
    """Read a variable from the environment, or else from the .env file."""
    # GitHub sets a missing secret to an empty string.
    value = os.environ.get(name) or read_env_file().get(name)
    if not value:
        raise ServerError(f"{name} is not set; set it, or add it to a .env file")
    return value
