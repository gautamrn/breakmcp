"""Save traces of the demo server with scripted replies, so CI needs no API key."""

import asyncio
import sys
from pathlib import Path

from mcp import StdioServerParameters

from toolgrade.cases import load_cases
from toolgrade.models import Reply, ToolCall
from toolgrade.run import run_request
from toolgrade.trace import Run, save_trace

TESTS = Path(__file__).parent
SERVER = StdioServerParameters(
    command=sys.executable, args=[str(TESTS / "servers" / "demo.py")]
)
# The call and the answer for each case in demo.yaml.
SCRIPT = [
    (ToolCall("1", "greet", '{"name": "G4"}'), "Hello, G4!"),
    (ToolCall("1", "add", '{"a": 5, "b": 4}'), "9"),
]


def main(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    cases = load_cases(TESTS / "cases" / "demo.yaml")
    for number, (case, (call, answer)) in enumerate(
        zip(cases, SCRIPT, strict=True), start=1
    ):
        replies = [Reply("", (call,)), Reply(answer)]

        async def model(_message, replies=replies):
            return replies.pop(0)

        run = Run()
        asyncio.run(
            run_request(case.intent, SERVER, None, lambda _tools, m=model: m, 30, run)
        )
        save_trace(run, case, number, 1, "scripted-ci", folder)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
