"""Test real sample values, faults in `test`, and fairer grades."""

import json
import sys
from pathlib import Path

import pytest

from breakmcp.arguments import grade_arguments
from breakmcp.budget import Budget
from breakmcp.cases import Case
from breakmcp.cli import main
from breakmcp.generate import case_writer
from breakmcp.grades import load_traces
from breakmcp.models import Reply, ToolCall, ToolResult, Usage
from breakmcp.plans import CasePlan
from breakmcp.review import unfair_reason
from breakmcp.safety import safer_command
from breakmcp.samples import collect_samples
from breakmcp.score import score_trace
from breakmcp.servers import build_server
from breakmcp.trace import Round, Run, Step, save_trace
from breakmcp.workspace import tools_of

TRACKER = [sys.executable, str(Path(__file__).parent / "servers" / "tracker.py")]


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")


def test_samples_come_only_from_read_only_tools_without_arguments():
    server = build_server(TRACKER[0], TRACKER[1:], [], [])
    found = collect_samples(server, tools_of(server, None, 30), 30)

    assert found.startswith("list_issues returned:")
    assert "ISS-7" in found
    assert "reset" not in found


def test_the_case_writer_sees_the_samples(monkeypatch):
    seen = []

    def ask(instructions, shared, task, form):
        seen.append(instructions + shared)
        return form(intent="Fly."), Usage(cost=0)

    monkeypatch.setattr("breakmcp.generate.connect_asker", lambda _: ask)
    writer = case_writer("gpt-6-luna", None, Budget(1, "gpt-6-luna"), "ISS-7")
    writer(CasePlan(None, "no_tool", topic="an action"), [])

    assert "What the server holds:\n\nISS-7" in seen[0]
    assert "Don't invent them" in seen[0]


def test_test_can_break_tools_on_purpose(tmp_path, monkeypatch, capsys):
    replies = [Reply("", (ToolCall("1", "list_issues", "{}"),)), Reply("It's down.")]

    async def model(_):
        return replies.pop(0)

    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)
    (tmp_path / "cases.yaml").write_text(
        "- {intent: List issues., expected_tool: list_issues, arguments: {}}", "utf-8"
    )

    assert main(["test", "--fault", "error", *TRACKER]) == 0

    shown = capsys.readouterr().out
    assert "Fault: error" in shown
    assert 'case 1: "It\'s down."' in shown
    assert shown.index("Tools without a case") < shown.index("CASE")


def test_fault_times_needs_a_fault(capsys):
    assert main(["test", "--fault-times", "2", *TRACKER]) == 1
    assert "--fault-times requires --fault" in capsys.readouterr().err


def test_a_larger_limit_passes_except_on_a_boundary():
    expected, given = {"limit": 4}, {"limit": 50}

    assert grade_arguments(expected, given, None, None, "Show all four.") is True
    assert not grade_arguments(expected, given, None, None, "Use 4.", exact=True)
    assert not grade_arguments(given, expected, None, None, "Show fifty.")


def test_a_failed_call_did_not_change_anything(tmp_path):
    call = ToolCall("1", "update", json.dumps({"id": 1}))
    step = Step(call, ToolResult("1", "missing field", True), 0.1)
    tools = [{"name": "update", "description": "", "input_schema": {}}]
    tools[0]["read_only"] = False
    run = Run(tools=tools, rounds=[Round(Reply("", (call,)), 0.1, [step])])
    run.answer = "I can't rename it."
    save_trace(run, Case("Rename it.", None, {}, kind="no_tool"), 1, 1, "m", tmp_path)

    assert score_trace(load_traces(tmp_path)[0])["tool"] is True


def test_a_request_that_is_only_the_tool_name_is_unfair():
    assert unfair_reason(Case("update_issue", "update_issue", {}))
    assert unfair_reason(Case("Delete.", "delete", {})) is None


def test_the_write_guard_shows_a_corrected_command(capsys):
    assert main(["test", *TRACKER]) == 1
    assert "Try: breakmcp test --files <folder> " in capsys.readouterr().err

    url = "https://example.com/mcp"
    assert safer_command(["test", url], True) == (
        f"Try: breakmcp test --allow-writes {url}"
    )
