"""Make traces fit to share, since they hold full paths from the machine they ran on."""

import re
from pathlib import Path
from typing import Any

from breakmcp.score import Trace


def without_local_paths(trace: Trace) -> Trace:
    """Copy a trace with the run's temporary folder and the home folder renamed.

    The new names are the same on both sides of every comparison, so grades don't
    change. Anything else that the tools returned is still there.
    """
    names = {str(Path.home()): "home"}
    if trace["folder"]:
        # The random part of the path is the folder above the practice files.
        names[re.split(r"[\\/][^\\/]*$", trace["folder"])[0]] = "practice"
    # The longest path first, since the temporary folder is often inside home.
    for path in sorted(names, key=len, reverse=True):
        trace = _replace(trace, _pattern(path), names[path])
    return trace


def _pattern(path: str) -> re.Pattern[str]:
    # JSON inside JSON doubles each backslash, sometimes twice.
    parts = [re.escape(part) for part in re.split(r"[\\/]", path)]
    return re.compile(r"(\\+|/)".join(parts), re.IGNORECASE)


def _replace(value: Any, pattern: re.Pattern[str], name: str) -> Any:
    if isinstance(value, dict):
        return {key: _replace(item, pattern, name) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace(item, pattern, name) for item in value]
    if isinstance(value, str):
        # Keeps the same slashes, so that text with JSON in it stays valid.
        return pattern.sub(lambda match: f"{_root(match)}{name}", value)
    return value


def _root(match: re.Match[str]) -> str:
    slash = match.group(1)
    return slash if slash == "/" else f"C:{slash}"
