"""One broken tool should cost its own cases, and nothing else."""

import asyncio
import sys
from pathlib import Path

from mcp import StdioServerParameters

from breakmcp.audit import verify_keys
from breakmcp.cases import Case
from breakmcp.cli import main
from breakmcp.models import Reply, ToolCall
from breakmcp.run import run_request
from breakmcp.trace import Run

BROKEN = StdioServerParameters(
    command=sys.executable, args=[str(Path(__file__).parent / "servers" / "broken.py")]
)


def result_of(tool):
    replies = [Reply("", (ToolCall("1", tool, "{}"),)), Reply("Done.")]

    async def model(message):
        return replies.pop(0)

    run = Run()
    seen = []

    def start(tools, instructions):
        seen.append(instructions)
        return model

    asyncio.run(run_request("Hi", BROKEN, None, start, 30, run))
    assert run.answer == "Done."
    # What the server says about its tools reaches the model and the trace.
    assert seen == [run.instructions] == ["Call good first."]
    assert run.tools[0]["read_only"] is True
    return run.steps[0].result


def test_an_invalid_tool_is_named_and_the_others_still_work(capsys):
    assert main(["list", BROKEN.command, *BROKEN.args]) == 0

    output = capsys.readouterr()
    names = [line.split()[0] for line in output.out.splitlines()[1:]]
    assert names == ["good", "garbled", "structured"]
    assert output.err == (
        "warning: ignoring tool 'no_schema': inputSchema: Field required\n"
    )


def test_an_invalid_result_is_an_error_the_model_can_see():
    result = result_of("garbled")

    assert result.is_error
    assert result.text == "The server sent an invalid result"


def test_a_result_with_only_structured_content_is_not_empty():
    assert result_of("structured").text == '{"total": 9}'


def test_an_invalid_result_flags_its_case_and_the_audit_goes_on():
    cases = [Case("Hi", "garbled", {}), Case("Hi", "good", {})]

    [flag] = asyncio.run(verify_keys(cases, BROKEN, None, timeout=30))

    assert flag.number == 1
    assert "got an invalid result" in flag.reason
