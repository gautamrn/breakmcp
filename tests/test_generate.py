import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp import Tool

from breakmcp.budget import Budget, BudgetError
from breakmcp.cases import Case, CaseError, append_case, load_cases
from breakmcp.cli import main
from breakmcp.generate import GenerateError, case_writer, generate_cases
from breakmcp.plans import CasePlan

DEMO_SERVER = Path(__file__).parent / "servers" / "demo.py"


def generate(plans, tools, write_case):
    cases = []
    return cases, generate_cases(plans, tools, write_case, cases.append)


GREET = Tool(
    name="greet",
    input_schema={
        "type": "object",
        "properties": {"name": {"type": "string"}, "times": {"type": "integer"}},
        "required": ["name"],
    },
)
PING = Tool(name="ping", input_schema={"type": "object"})


@pytest.fixture(autouse=True)
def no_real_api_calls(monkeypatch):
    def fail(*args, **kwargs):
        pytest.fail("tests must not call OpenAI")

    monkeypatch.setattr("breakmcp.openai_api.OpenAI", fail)


def test_generate_keeps_valid_cases_and_explains_skipped_ones():
    def write_case(plan, tools):
        if plan.tool.name == "ping":
            raise CaseError("the model didn't write a case")
        return Case("Say hello to Priya.", "greet", {"name": "Priya"})

    plans = [CasePlan(GREET), CasePlan(PING)]
    cases, skipped = generate(plans, [GREET, PING], write_case)

    assert cases == [Case("Say hello to Priya.", "greet", {"name": "Priya"})]
    assert skipped == ["ping (normal): the model didn't write a case"]


@pytest.mark.parametrize(
    ("plan", "case", "reason"),
    [
        pytest.param(
            CasePlan(GREET),
            Case("Say hello to Priya.", "greet", {"username": "Priya"}),
            "greet (normal): unknown argument 'username'; "
            "'name' is a required property",
            id="wrong-argument",
        ),
        pytest.param(
            CasePlan(GREET, "boundary", "times", 3),
            Case("Greet Priya twice.", "greet", {"name": "Priya", "times": 2}),
            "greet (boundary): 'times' should be 3",
            id="missed-boundary",
        ),
        pytest.param(
            CasePlan(GREET, "missing_info", "name"),
            Case(
                "Greet Priya.",
                "greet",
                {"name": "Priya"},
                kind="missing_info",
                missing=("name",),
            ),
            "greet (missing_info): 'name' is marked missing but has a value",
            id="nothing-missing",
        ),
    ],
)
def test_generate_skips_cases_that_miss_their_goal(plan, case, reason):
    cases, skipped = generate([plan], [GREET], lambda plan, tools: case)

    assert cases == []
    assert skipped == [reason]


def test_the_model_can_decline_to_write_an_unfair_case(monkeypatch):
    declined = SimpleNamespace(intent="", arguments_json="{}", also_accept=[])
    details = SimpleNamespace(cached_tokens=0, cache_write_tokens=0)
    usage = SimpleNamespace(
        input_tokens=0, input_tokens_details=details, output_tokens=1000
    )
    reply = SimpleNamespace(output_parsed=declined, usage=usage)
    client = SimpleNamespace(responses=SimpleNamespace(parse=lambda **_: reply))
    monkeypatch.setattr("breakmcp.openai_api.OpenAI", lambda **_: client)
    monkeypatch.setenv("OPENAI_API_KEY", "test")

    budget = Budget(1, "gpt-6-luna")
    plan = CasePlan(GREET, "missing_info", "name")
    cases, skipped = generate([plan], [GREET], case_writer("gpt-6-luna", None, budget))

    assert cases == []
    assert skipped == ["greet (missing_info): the model found no fair request to write"]
    # A case that gets skipped still has to be paid for.
    assert budget.spent == pytest.approx(0.0005)


def test_generate_never_accepts_a_deprecated_tool():
    old = Tool(
        name="old_greet",
        description="DEPRECATED: Use greet instead.",
        input_schema=GREET.input_schema,
    )
    wave = Tool(name="wave", input_schema=GREET.input_schema)

    def write_case(plan, tools):
        return Case("Greet Priya.", "greet", {"name": "Priya"}, ("old_greet", "wave"))

    [case], _ = generate([CasePlan(GREET)], [GREET, old, wave], write_case)

    assert case.also_accept == ("wave",)


def test_saved_cases_load_back_unchanged(tmp_path):
    path = tmp_path / "cases.yaml"
    cases = [
        Case("Say hello to Zoë.", "greet", {"name": "Zoë"}),
        Case("Say hello.", "greet", {}, kind="missing_info", missing=("name",)),
        Case("Forget that I exist.", None, {}, kind="no_tool"),
    ]

    for case in cases:
        append_case(case, path)

    assert load_cases(path) == cases


def test_generate_command_saves_every_kind_of_case(tmp_path, monkeypatch, capsys):
    def write_case(plan, tools):
        if plan.tool is None:
            return Case("Hi", None, {}, kind=plan.kind)
        arguments = {"a": 5, "b": 4} if plan.tool.name == "add" else {"name": "Priya"}
        missing = ()
        if plan.kind == "missing_info":
            del arguments[plan.argument]
            missing = (plan.argument,)
        return Case("Hi", plan.tool.name, arguments, kind=plan.kind, missing=missing)

    seen_files = []

    def fake_writer(model, files, budget):
        seen_files.append(files)
        return write_case

    monkeypatch.setattr("breakmcp.generate_command.case_writer", fake_writer)
    path = tmp_path / "cases.yaml"
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "todo.txt").write_text("buy milk", encoding="utf-8")

    options = ["--out", str(path), "--files", str(folder)]
    exit_code = main(["generate", *options, sys.executable, str(DEMO_SERVER)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert seen_files == ["File todo.txt:\nbuy milk"]
    assert "Writing 6 cases" in output
    assert "review case 1: the request never says a = 5" in output
    assert "6 cases saved" in output
    kinds = [case.kind for case in load_cases(path)]
    assert kinds == ["normal", "missing_info"] * 2 + ["no_tool"] * 2


def test_generate_command_never_overwrites_a_file(tmp_path, capsys):
    path = tmp_path / "cases.yaml"
    path.write_text("my edits", encoding="utf-8")

    exit_code = main(["generate", "--out", str(path), sys.executable, str(DEMO_SERVER)])

    assert exit_code == 1
    assert "already exists" in capsys.readouterr().err
    assert path.read_text(encoding="utf-8") == "my edits"


def test_generate_command_needs_an_api_key(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    exit_code = main(
        ["generate", "--out", "new.yaml", sys.executable, str(DEMO_SERVER)]
    )

    assert exit_code == 1
    assert "OPENAI_API_KEY is not set" in capsys.readouterr().err


def test_an_error_keeps_the_cases_already_paid_for(tmp_path, monkeypatch, capsys):
    asked = []

    def write_case(plan, tools):
        if len(asked) == 2:
            raise GenerateError("OpenAI request failed: rate limit")
        asked.append(plan)
        if plan.tool is None:
            return Case("Hi", None, {}, kind="no_tool")
        arguments = {"a": 5, "b": 4} if plan.tool.name == "add" else {"name": "Priya"}
        missing = (plan.argument,) if plan.kind == "missing_info" else ()
        arguments = {k: v for k, v in arguments.items() if k not in missing}
        return Case("Hi", plan.tool.name, arguments, kind=plan.kind, missing=missing)

    monkeypatch.setattr("breakmcp.generate_command.case_writer", lambda *_: write_case)
    path = tmp_path / "cases.yaml"
    command = ["generate", "--out", str(path), "--resume"]
    command += [sys.executable, str(DEMO_SERVER)]

    assert main(command) == 1
    output = capsys.readouterr()
    assert "rate limit" in output.err
    assert "2 cases saved" in output.out
    assert len(load_cases(path)) == 2

    # Each resume picks up where the last one stopped, without repeating a case.
    for total in (4, 6):
        asked.clear()
        main(command)
        assert len(load_cases(path)) == total
    kinds = [case.kind for case in load_cases(path)]
    assert kinds == ["normal", "missing_info"] * 2 + ["no_tool"] * 2


def test_the_writer_stops_at_the_spending_limit(monkeypatch):
    monkeypatch.setattr("breakmcp.openai_api.OpenAI", lambda **_: None)
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    budget = Budget(0.25, "gpt-6-luna")
    budget.spent = 0.25
    writer = case_writer("gpt-6-luna", None, budget)

    with pytest.raises(BudgetError, match=r"spending limit of \$0.25"):
        writer(CasePlan(GREET), [GREET])
