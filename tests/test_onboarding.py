"""Test the first things a new user with their own server runs into."""

import io
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters
from rich.console import Console

from breakmcp.cases import Case
from breakmcp.cli import main
from breakmcp.details import what_happened
from breakmcp.grades import load_traces
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.sandbox import describe_files
from breakmcp.scorecard import show_scores
from breakmcp.trace import Round, Run, Step, save_trace, trace_name
from breakmcp.verdicts import Verdict
from breakmcp.workspace import in_workspace

SERVERS = Path(__file__).parent / "servers"


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    shutil.copy(SERVERS / "files.py", tmp_path / "server.py")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "old.txt").write_text("hi", "utf-8")
    return tmp_path


def test_a_relative_server_path_works_with_files(project, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "fake")

    async def model(_):
        return Reply("Done.")

    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)
    (project / "cases.yaml").write_text(
        "- {intent: Delete old.txt., expected_tool: delete, arguments: {path: old.txt}}",
        "utf-8",
    )

    assert main(["test", "--files", "data", sys.executable, "server.py"]) == 0
    assert "Answer: Done." in capsys.readouterr().out


def test_paths_are_moved_to_where_they_belong(project):
    server = StdioServerParameters(
        command="./server.py", args=["server.py", ".", "old.txt", "data", "--d=data"]
    )
    with in_workspace(server, Path("data")) as moved:
        copy = Path(moved.cwd)
        script = str(project.resolve() / "server.py")
        assert moved.command == script
        assert moved.args == [script, ".", "old.txt", str(copy), f"--d={copy}"]


def test_hidden_files_are_not_sent_to_the_model(project):
    data = project / "data"
    (data / ".env").write_text("SECRET=1", "utf-8")
    (data / ".git").mkdir()
    (data / ".git" / "config").write_text("token", "utf-8")

    assert describe_files(data) == "File old.txt:\nhi"


def test_the_server_is_checked_before_a_key_is_asked_for(project, monkeypatch, capsys):
    monkeypatch.setattr("breakmcp.test_command.load_keys", lambda _: pytest.fail())

    assert main(["test", sys.executable, "server.py"]) == 1
    assert "could change real data" in capsys.readouterr().err


def test_a_missing_info_case_does_not_cover_its_tool(project, monkeypatch, capsys):
    monkeypatch.setenv("OPENAI_API_KEY", "fake")

    async def model(_):
        return Reply("Which one?")

    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)
    (project / "cases.yaml").write_text(
        "- {kind: missing_info, intent: Delete it., expected_tool: delete, "
        "arguments: {}, missing: [path]}",
        "utf-8",
    )

    assert main(["test", "--files", "data", sys.executable, "server.py"]) == 0
    assert "Tools without a case: delete, crash" in capsys.readouterr().out


def test_failures_show_what_happened_and_why_the_judge_failed_them(tmp_path):
    case = Case("Find books.", "find", {"term": "old"})
    call = ToolCall("1", "list", "{}")
    step = Step(call, ToolResult("1", "Dune"), 0.1)
    run = Run(rounds=[Round(Reply("", (call,)), 0.1, [step])], answer="Dune is old.")
    save_trace(run, case, 1, 1, "m", tmp_path)
    traces = load_traces(tmp_path)
    verdicts = {trace_name(1, 1): Verdict(False, True, "Nothing says it is old.")}
    console = Console(file=io.StringIO(), width=120, height=60, highlight=False)

    show_scores(console, traces, tmp_path, verdicts)

    shown = console.file.getvalue()
    for text in ("Find books.", 'find {"term": "old"}', "list {} -> got: Dune"):
        assert text in shown
    assert "Dune is old." in shown
    assert "Nothing says it is old." in shown
    assert "breakmcp page --out results.html" in shown
    assert what_happened(traces[0])[-1] == ("Answer", "Dune is old.")


def test_breakmcp_runs_as_a_module():
    command = [sys.executable, "-m", "breakmcp", "--version"]
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    assert done.stdout.startswith("breakmcp ")
