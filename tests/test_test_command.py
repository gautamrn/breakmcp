"""Test the `test` command, which writes cases, runs them, and shows the scores."""

import json
import sys
from pathlib import Path

import pytest

from breakmcp.cases import Case, load_cases
from breakmcp.cli import main
from breakmcp.generate import GenerateError
from breakmcp.models import ModelError, Reply, ToolCall

SERVERS = Path(__file__).parent / "servers"
DEMO = [sys.executable, str(SERVERS / "demo.py")]
FILES = [sys.executable, str(SERVERS / "files.py")]
GREET = "- {intent: Greet John., expected_tool: greet, arguments: {name: John}}\n"
WAVE = "- {intent: Wave., expected_tool: wave, arguments: {}}\n"
NO_TOOL = "- {kind: no_tool, intent: Fly.}\n"


@pytest.fixture(autouse=True)
def workspace(tmp_path, monkeypatch):
    """Work in an empty folder, with a model that greets John."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setattr("breakmcp.generate.OpenAI", lambda **_: pytest.fail("paid"))
    use_model(monkeypatch, call("greet", {"name": "John"}), Reply("Hi, John!"))


def call(name, arguments):
    return Reply("", (ToolCall("1", name, json.dumps(arguments)),))


def use_model(monkeypatch, *replies):
    """Replace the model under test. Each run gets the same replies, or errors."""

    def start(*_):
        waiting = list(replies)

        async def model(_message):
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return model

    monkeypatch.setattr("breakmcp.run_command.openai_model", start)


def use_writer(monkeypatch, write_case):
    monkeypatch.setattr(
        "breakmcp.test_command.openai_case_writer", lambda *_: write_case
    )


def write_files_case(plan, tools):
    """Write a good case for `delete`. The one for `crash` stops the server."""
    if plan.tool is None:
        return Case("Fly.", None, {}, kind="no_tool")
    if plan.kind == "missing_info":
        return Case("Delete.", "delete", {}, kind=plan.kind, missing=("path",))
    arguments = {"path": "old.txt"} if plan.tool.name == "delete" else {}
    return Case(f"Please {plan.tool.name} old.txt.", plan.tool.name, arguments)


@pytest.fixture
def practice(tmp_path):
    folder = tmp_path / "practice"
    folder.mkdir()
    (folder / "old.txt").touch()
    return folder


def test_one_command_runs_the_cases_and_scores_them(tmp_path, capsys):
    (tmp_path / "cases.yaml").write_text(GREET, "utf-8")

    assert main(["test", "--allow-writes", *DEMO]) == 0

    output = capsys.readouterr().out
    assert "Using the cases in cases.yaml" in output
    assert "Tool: 1 of 1 passed" in output
    assert "Tools without a case: add" in output
    assert len(list((tmp_path / "traces").glob("*/case-*.json"))) == 1


def test_runs_that_finished_are_scored_even_if_a_later_one_stops_it(
    tmp_path, monkeypatch, capsys
):
    (tmp_path / "cases.yaml").write_text(GREET * 5, "utf-8")
    good = [call("greet", {"name": "John"}), Reply("Hi!")]
    scripts = [good, *[[ModelError("offline")]] * 4]

    def start(tools, *_):
        script = iter(scripts.pop(0) if tools else [])

        async def model(_message):
            reply = next(script)
            if isinstance(reply, Exception):
                raise reply
            return reply

        return model

    monkeypatch.setattr(
        "breakmcp.run_command.openai_model", lambda _, tools, *rest: start(tools)
    )

    assert main(["test", "--allow-writes", *DEMO]) == 1

    captured = capsys.readouterr()
    assert "error: offline" in captured.err
    assert "Tool: 1 of 1 passed" in captured.out
    # The third failure in a row stops it, and has nothing to save.
    assert "Failed runs skipped: 2" in captured.out


def test_missing_cases_are_written_and_unfair_ones_left_out(
    tmp_path, practice, monkeypatch, capsys
):
    use_writer(monkeypatch, write_files_case)
    use_model(monkeypatch, call("delete", {"path": "old.txt"}), Reply("Deleted."))
    command = ["test", "--files", str(practice), *FILES]

    assert main(command) == 0

    output = capsys.readouterr().out
    assert "1 of 5 cases left out" in output
    assert "Tools without a case: crash" in output
    assert "a bug in your server" in output
    names = [case.expected_tool for case in load_cases(Path("cases.yaml"))]
    assert names == ["delete", "delete", None, None]
    [flagged] = load_cases(Path("cases.flagged.yaml"))
    assert flagged.expected_tool == "crash"
    assert Path("cases.flagged.yaml").read_text("utf-8").startswith("# the answer key")
    assert not Path("cases.partial.yaml").exists()
    assert (practice / "old.txt").exists()

    # The next time, the cases are used as they are, without trying the keys again.
    use_writer(monkeypatch, lambda *_: pytest.fail("cases were written again"))
    monkeypatch.setattr(
        "breakmcp.test_command.verify_keys", lambda *_: pytest.fail("checked again")
    )
    assert main(command) == 0
    assert "Using the cases in cases.yaml" in capsys.readouterr().out


def test_an_unfinished_case_file_is_finished_next_time(practice, monkeypatch, capsys):
    asked = []

    def write_two(plan, tools):
        if len(asked) == 2:
            raise GenerateError("rate limit")
        asked.append(plan)
        return write_files_case(plan, tools)

    use_model(monkeypatch, Reply("I can't."))
    use_writer(monkeypatch, write_two)
    command = ["test", "--files", str(practice), *FILES]

    assert main(command) == 1
    captured = capsys.readouterr()
    assert "rate limit" in captured.err
    assert "run this again to write the rest" in captured.out
    assert not Path("cases.yaml").exists()

    use_writer(monkeypatch, write_files_case)
    assert main(command) == 0
    assert "Writing 3 cases" in capsys.readouterr().out
    assert len(load_cases(Path("cases.yaml"))) == 4


def test_a_broken_server_does_not_get_a_case_file(practice, monkeypatch, capsys):
    def write_bad_key(plan, tools):
        case = write_files_case(plan, tools)
        if case.arguments:
            case.arguments["path"] = "gone.txt"
        return case

    use_writer(monkeypatch, write_bad_key)

    assert main(["test", "--files", str(practice), *FILES]) == 1

    assert "every answer key failed" in capsys.readouterr().err
    assert not Path("cases.yaml").exists()
    assert Path("cases.partial.yaml").exists()  # It was paid for.


def test_outdated_cases_are_skipped_out_loud(tmp_path, capsys):
    (tmp_path / "cases.yaml").write_text(WAVE + GREET, "utf-8")

    assert main(["test", "--allow-writes", *DEMO]) == 0

    output = capsys.readouterr().out
    assert "skipping case 1" in output
    assert "no tool named 'wave'" in output
    assert "Out-of-date cases skipped: 1" in output
    # The numbers still match the file.
    assert [path.name for path in tmp_path.glob("traces/*/case-*.json")] == [
        "case-002-run-1.json"
    ]


def test_cases_for_another_server_are_refused(tmp_path, capsys):
    (tmp_path / "cases.yaml").write_text(WAVE + NO_TOOL, "utf-8")

    assert main(["test", "--allow-writes", *DEMO]) == 1

    assert "seems to be for another server" in capsys.readouterr().err
    assert not (tmp_path / "traces").exists()


@pytest.mark.parametrize(
    ("options", "problem"),
    [
        pytest.param([*DEMO], "could change real data: add, greet", id="writes"),
        pytest.param(["--cases", "no/c.yaml", *DEMO], "no folder 'no'", id="folder"),
        pytest.param(
            ["--files", ".", "https://example.com/mcp"], "--files only works", id="url"
        ),
    ],
)
def test_nothing_is_paid_for_if_it_could_not_finish(options, problem, capsys):
    assert main(["test", *options]) == 1
    assert problem in capsys.readouterr().err
    assert not Path("cases.partial.yaml").exists()


def test_a_case_that_never_says_what_it_needs_is_left_out(
    practice, monkeypatch, capsys
):
    def write_vague(plan, tools):
        case = write_files_case(plan, tools)
        return (
            Case("Delete the file.", *CRASH) if case.expected_tool == "crash" else case
        )

    CRASH = ("delete", {"path": "old.txt"})
    use_writer(monkeypatch, write_vague)
    use_model(monkeypatch, Reply("I can't."))

    assert main(["test", "--files", str(practice), *FILES]) == 0

    assert "the request needs path = 'old.txt', but never says it" in (
        capsys.readouterr().out
    )
    assert "never says it" in Path("cases.flagged.yaml").read_text("utf-8")
