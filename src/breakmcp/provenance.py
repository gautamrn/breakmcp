"""Record what produced a run, so that it can be defended, compared, or continued."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from mcp import StdioServerParameters

from breakmcp import __version__
from breakmcp.batch import Job
from breakmcp.cases import Case
from breakmcp.faults import FaultPlan
from breakmcp.grades import load_traces
from breakmcp.run import MAX_ROUNDS
from breakmcp.sandbox import SandboxError
from breakmcp.servers import Server, display_name
from breakmcp.trace import TraceError


def describe_settings(
    model: str,
    cases: Sequence[Case],
    server: Server,
    folder: Path | None,
    timeout: float,
    fault: FaultPlan | None,
) -> dict[str, Any]:
    """Everything that could change a result, apart from the server's own code."""
    name = display_name(server)
    command: Any
    if isinstance(server, StdioServerParameters):
        command = [server.command, *server.args]
        if server.env:
            command.append(server.env)
        name = Path(server.command).name
    else:
        command = server.url
        # Only the names, since login tokens may expire before a run is resumed.
        if server.headers:
            command = [server.url, *sorted(server.headers)]
    return {
        "breakmcp": __version__,
        "model": model,
        "cases": fingerprint([asdict(case) for case in cases]),
        "files": _fingerprint_folder(folder) if folder else None,
        "server": name,
        # Commands and URLs can hold secrets, and traces get shared.
        "server_command": fingerprint(command),
        "timeout": timeout,
        "max_rounds": MAX_ROUNDS,
        "fault": asdict(fault) if fault else None,
    }


def unfinished_jobs(
    jobs: Sequence[Job], folder: Path, settings: dict[str, Any]
) -> list[Job]:
    """Leave out the jobs that already have a good trace in `folder`.

    Mixing runs made with different settings would give a meaningless score, so that
    raises TraceError.
    """
    finished = set()
    for trace in load_traces(folder):
        saved = trace.get("settings")
        if saved is None:
            raise TraceError(f"'{folder}' is from a version that can't be resumed")
        changed = [name for name in settings if saved.get(name) != settings[name]]
        if changed:
            raise TraceError(
                f"can't resume '{folder}', since this changed: {', '.join(changed)}"
            )
        if trace["error"] is None:
            finished.add((trace["case_number"], trace["repeat"]))
    return [job for job in jobs if (job.number, job.repeat) not in finished]


def fingerprint(value: Any) -> str:
    """A short code that changes whenever the value does."""
    text = json.dumps(value, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _fingerprint_folder(folder: Path) -> str:
    try:
        return fingerprint(
            {
                path.relative_to(folder).as_posix(): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for path in folder.rglob("*")
                if path.is_file()
            }
        )
    except OSError as error:
        raise SandboxError(f"could not read '{folder}': {error}") from error
