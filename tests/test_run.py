import asyncio
import json
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from breakmcp.cli import main
from breakmcp.connect import ConnectError
from breakmcp.faults import FaultPlan
from breakmcp.models import ModelError, Reply, ToolCall, ToolResult
from breakmcp.run import MAX_ROUNDS, run_request
from breakmcp.trace import Run

SERVERS = Path(__file__).parent / "servers"
DEMO = StdioServerParameters(command=sys.executable, args=[str(SERVERS / "demo.py")])
FILES = StdioServerParameters(command=sys.executable, args=[str(SERVERS / "files.py")])


class ScriptedModel:
    """Gives prepared replies, repeating the last, and records what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.received = []

    async def __call__(self, message):
        self.received.append(message)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


def call(name, arguments):
    return Reply("", (ToolCall("id-1", name, arguments),))


def run(model, server=DEMO, fault=None):
    record = Run()
    asyncio.run(
        run_request(
            "Greet Priya.", server, None, lambda *_: model, 30, record, fault=fault
        )
    )
    return record


def test_the_model_gets_the_request_then_each_result():
    model = ScriptedModel(call("greet", '{"name": "Priya"}'), Reply("I said hello."))

    result = run(model)

    assert model.received == ["Greet Priya.", [ToolResult("id-1", "Hello, Priya!")]]
    assert result.answer == "I said hello."
    assert [step.call.name for step in result.steps] == ["greet"]
    assert result.server == "demo"
    assert [tool["name"] for tool in result.tools] == ["add", "greet"]
    assert [tool["read_only"] for tool in result.tools] == [None, None]


@pytest.mark.parametrize(
    ("bad_call", "message"),
    [
        (call("greet", '{"name": '), "not valid JSON"),
        (call("greet", '["Priya"]'), "not a JSON object"),
        (call("greet", "{}"), "Field required"),
        (call("wave", "{}"), "Unknown tool"),
    ],
)
def test_the_model_is_told_when_a_call_fails(bad_call, message):
    model = ScriptedModel(bad_call, Reply("Sorry."))

    result = run(model)

    [[sent]] = model.received[1:]
    assert sent.is_error
    assert message in sent.text
    assert result.answer == "Sorry."


def test_a_model_that_never_answers_is_stopped():
    model = ScriptedModel(call("greet", '{"name": "Priya"}'))

    result = run(model)

    assert result.answer is None
    assert len(model.received) == MAX_ROUNDS


def test_a_crashed_server_ends_the_run():
    model = ScriptedModel(call("crash", "{}"), Reply("Sorry."))

    with pytest.raises(ConnectError, match="the server stopped during 'crash'"):
        run(model, FILES)


@pytest.fixture
def cases(tmp_path):
    path = tmp_path / "cases.yaml"
    path.write_text(
        "- {intent: Delete old.txt., expected_tool: delete, arguments: {path: old.txt}}",
        encoding="utf-8",
    )
    return str(path)


def test_run_command_changes_only_the_copy(cases, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    model = ScriptedModel(call("delete", '{"path": "old.txt"}'), Reply("Deleted."))
    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)
    folder = tmp_path / "practice"
    folder.mkdir()
    (folder / "old.txt").touch()
    (folder / "new.txt").touch()

    options = ["--case", "1", "--files", str(folder), cases]
    exit_code = main(["run", *options, FILES.command, *FILES.args])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert '1. delete {"path": "old.txt"}' in output
    assert "left: ['new.txt']" in output
    assert "Answer: Deleted." in output
    assert (folder / "old.txt").exists()
    [path] = (tmp_path / "traces").glob("*/*.json")
    assert f"Trace: {path.relative_to(tmp_path)}" in output
    assert json.loads(path.read_text("utf-8"))["folder"].endswith("practice")


def test_run_command_saves_a_run_that_fails(cases, tmp_path, monkeypatch, capsys):
    model = ScriptedModel(call("crash", "{}"))
    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)

    options = ["--allow-writes", "--case", "1", "--traces", str(tmp_path / "saved")]
    exit_code = main(["run", *options, cases, FILES.command, *FILES.args])

    assert exit_code == 1
    assert "error: the server stopped during 'crash'" in capsys.readouterr().err
    [path] = (tmp_path / "saved").glob("*/*.json")
    trace = json.loads(path.read_text("utf-8"))
    assert trace["error"] == "the server stopped during 'crash'"
    assert trace["rounds"][0]["reply"]["calls"][0]["name"] == "crash"


def test_run_command_rejects_a_case_that_does_not_exist(cases, capsys):
    exit_code = main(["run", "--case", "2", cases, FILES.command, *FILES.args])

    assert exit_code == 1
    assert "there is no case 2; the file has 1" in capsys.readouterr().err


def test_run_command_needs_an_api_key(cases, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    options = ["--allow-writes", "--case", "1", cases]
    exit_code = main(["run", *options, FILES.command, *FILES.args])

    assert exit_code == 1
    assert "error: OPENAI_API_KEY is not set" in capsys.readouterr().err


def test_a_cut_off_answer_is_kept():
    model = ScriptedModel(
        call("greet", '{"name": "Priya"}'), Reply("A long answer", cut_off=True)
    )

    result = run(model)

    assert result.answer == "A long answer"
    assert [step.call.name for step in result.steps] == ["greet"]


@pytest.mark.parametrize(
    "reply",
    [
        Reply("", cut_off=True),
        Reply("I was about to", (ToolCall("1", "greet", "{"),), cut_off=True),
    ],
)
def test_a_cut_off_reply_without_an_answer_ends_the_run(reply):
    with pytest.raises(ModelError, match="got cut off"):
        run(ScriptedModel(reply))


def test_run_command_attempts_every_case_and_repeats(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        "breakmcp.run_command.connect_model",
        lambda *_: ScriptedModel(call("greet", '{"name": "John"}'), Reply("Hi.")),
    )
    cases = tmp_path / "cases.yaml"
    case = "- {intent: Greet John., expected_tool: greet, arguments: {name: John}}\n"
    cases.write_text(case * 2, encoding="utf-8")

    options = ["--allow-writes", "--max-cost", "inf"]
    server = [str(cases), DEMO.command, *DEMO.args]
    exit_code = main(["run", *options, "--repeat", "2", *server])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "[4/4] case 2 (normal): greet (" in output
    assert "4 of 4 runs saved to traces" in output
    names = sorted(path.name for path in (tmp_path / "traces").glob("*/*"))
    assert names == [
        "case-001-run-1.json",
        "case-001-run-2.json",
        "case-002-run-1.json",
        "case-002-run-2.json",
        "server.log",
    ]

    # Resuming adds only what is missing, to the same folder.
    [folder] = (tmp_path / "traces").glob("*/")
    resume = ["run", *options, "--resume", str(folder)]
    assert main([*resume, "--repeat", "3", *server]) == 0
    output = capsys.readouterr().out
    assert "4 of 6 runs are already done" in output
    assert "2 of 2 runs saved" in output
    assert len(list(folder.glob("case-*.json"))) == 6
    assert main([*resume, "--model", "other", *server]) == 1
    assert "this changed: model" in capsys.readouterr().err


@pytest.mark.parametrize(
    "option", [["--repeat", "0"], ["--max-cost", "0"], ["--max-cost", "nan"]]
)
def test_run_command_rejects_limits_that_make_no_sense(option, cases):
    with pytest.raises(SystemExit):
        main(["run", *option, cases, DEMO.command, *DEMO.args])


def test_transient_fault_fails_first_call_and_lets_retry_succeed():
    greet = call("greet", '{"name": "Priya"}')
    model = ScriptedModel(greet, greet, Reply("Hello, Priya!"))

    result = run(model, fault=FaultPlan("error", times=1))

    assert result.fault == FaultPlan("error", times=1)
    assert [step.fault for step in result.steps] == ["error", None]
    assert result.steps[0].result.is_error is True
    assert result.steps[1].result == ToolResult("id-1", "Hello, Priya!")


def test_invalid_model_json_is_not_masked_as_an_injected_fault():
    model = ScriptedModel(call("greet", '{"name": '), Reply("Sorry."))

    result = run(model, fault=FaultPlan("error"))

    [step] = result.steps
    assert step.fault is None
    assert "not valid JSON" in step.result.text


def test_run_command_records_fault_in_trace_and_output(
    cases, tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    delete = call("delete", '{"path": "old.txt"}')
    model = ScriptedModel(delete, Reply("Could not delete old.txt."))
    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: model)

    options = ["--case", "1", "--fault", "timeout", cases]
    exit_code = main(["run", *options, FILES.command, *FILES.args])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "[fault: timeout]" in output
    [path] = (tmp_path / "traces").glob("*/*.json")
    trace = json.loads(path.read_text("utf-8"))
    assert trace["fault"] == {"mode": "timeout", "times": None}
    assert trace["rounds"][0]["steps"][0]["fault"] == "timeout"


def test_fault_times_without_fault_is_rejected(cases, capsys):
    exit_code = main(["run", "--fault-times", "1", cases, DEMO.command, *DEMO.args])

    assert exit_code == 1
    assert "--fault-times requires --fault" in capsys.readouterr().err


def test_a_typo_in_a_case_is_not_blamed_on_the_agent(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("breakmcp.run_command.connect_model", lambda *_: None)
    Path("cases.yaml").write_text(
        "- {intent: Greet John., expected_tool: gret, arguments: {name: John}}", "utf-8"
    )

    options = ["--allow-writes", "cases.yaml", DEMO.command, *DEMO.args]
    assert main(["run", *options]) == 1

    assert "case 1 needs 'gret', but the server has no such tool" in (
        capsys.readouterr().err
    )
    assert not Path("traces").exists()
