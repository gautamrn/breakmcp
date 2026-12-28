import sys
from pathlib import Path

import pytest
from mcp import Tool
from mcp.types import ToolAnnotations

from breakmcp.cli import main
from breakmcp.safety import SafetyError, guard_writes

FILES_SERVER = str(Path(__file__).parent / "servers" / "files.py")


def tool(name, **hints):
    annotations = ToolAnnotations(**hints) if hints else None
    return Tool(name=name, input_schema={"type": "object"}, annotations=annotations)


READ = tool("read", read_only_hint=True)
WRITE = tool("write", read_only_hint=False)
UNMARKED = tool("unmarked")


@pytest.mark.parametrize("risky", [WRITE, UNMARKED])
def test_a_tool_that_might_write_is_refused(risky):
    with pytest.raises(SafetyError, match=f"real data: {risky.name}. Use --files"):
        guard_writes([READ, risky], None, None, allowed=False)


@pytest.mark.parametrize(
    ("called", "folder", "allowed"),
    [
        pytest.param({"read"}, None, False, id="only-reads"),
        pytest.param(None, Path("copy"), False, id="works-on-a-copy"),
        pytest.param(None, None, True, id="user-agreed"),
    ],
)
def test_safe_or_agreed_calls_are_allowed(called, folder, allowed):
    guard_writes([READ, WRITE], called, folder, allowed)


def test_a_long_list_of_tools_is_shortened():
    with pytest.raises(SafetyError, match="t0, t1, t2, t3, t4, and 3 more"):
        guard_writes([tool(f"t{n}") for n in range(8)], None, None, allowed=False)


@pytest.mark.parametrize("command", ["audit", "run"])
def test_commands_change_nothing_without_permission(
    command, tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    (tmp_path / "real.txt").touch()
    (tmp_path / "cases.yaml").write_text(
        "- {intent: Delete it., expected_tool: delete, arguments: {path: real.txt}}",
        encoding="utf-8",
    )

    assert main([command, "cases.yaml", sys.executable, FILES_SERVER]) == 1

    assert "could change real data: delete" in capsys.readouterr().err
    assert (tmp_path / "real.txt").exists()
    assert not (tmp_path / "traces").exists()
