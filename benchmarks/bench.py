"""Shared pieces: where things live, and how to call BreakMCP for one server."""

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

from launch import CACHE, HERE, manifest
from setup_servers import fixture_for

ROOT = HERE.parent
CASES = HERE / "cases"
TRACES = HERE / "traces"
RESULTS = HERE / "results"
RAW = CACHE / "raw"
LOGS = CACHE / "logs"
LEDGER = RESULTS / "spend.jsonl"
SERVERS = manifest()["servers"]
_lock = threading.Lock()


def target(name: str) -> tuple[list[str], list[str]]:
    """BreakMCP's options for a server, and the command or URL that reaches it."""
    spec = SERVERS[name]
    if "url" in spec:
        return [], [spec["url"]]
    launcher = [sys.executable, str(HERE / "launch.py"), name]
    return ["--files", str(fixture_for(name))], launcher


def breakmcp(*args, log: Path | None = None) -> tuple[int, str]:
    env = os.environ | {"PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    command = [sys.executable, "-m", "breakmcp", *map(str, args)]
    done = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if log:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as file:
            file.write(done.stdout)
    return done.returncode, done.stdout


def cost_in(output: str) -> float:
    found = re.findall(r"[Cc]ost: \$([0-9.]+)", output)
    return float(found[-1]) if found else 0.0


def record(stage: str, what: str, cost: float) -> None:
    """Note spending that no saved trace holds, such as writing cases."""
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"stage": stage, "what": what, "cost": round(cost, 6)})
    with _lock, LEDGER.open("a", encoding="utf-8", newline="\n") as file:
        file.write(line + "\n")


def trace_cost(folder: Path) -> float:
    return sum(
        json.loads(path.read_text(encoding="utf-8"))["totals"]["cost"] or 0
        for path in folder.rglob("case-*-run-*.json")
    )


def spent() -> float:
    extra = 0.0
    if LEDGER.exists():
        lines = LEDGER.read_text(encoding="utf-8").splitlines()
        extra = sum(json.loads(line)["cost"] for line in lines if line)
    return extra + trace_cost(RAW)


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
