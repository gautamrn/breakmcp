import json

import pytest

from breakmcp.cases import Case
from breakmcp.faults import FaultPlan
from breakmcp.grades import ScoreError, format_scores, load_traces
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.scorecard import print_scores
from breakmcp.trace import Round, Run, Step, save_trace

MOVE = Case("Rename a.txt to b.txt.", "move_file", {"source": "a.txt"})
NO_TOOL = Case("Restore last week's version.", None, {}, kind="no_tool")


def save(folder, case, number, calls, repeat=1, error=None):
    """Save a run in which the agent made `calls`, as (name, arguments) pairs."""
    tool_calls = [
        ToolCall(str(index), name, json.dumps(arguments))
        for index, (name, arguments) in enumerate(calls)
    ]
    steps = [Step(call, ToolResult(call.id, "ok"), 0.1) for call in tool_calls]
    rounds = [Round(Reply("", tuple(tool_calls)), 0.1, steps)]
    run = Run(rounds=rounds, answer="Done.", error=error)
    save_trace(run, case, number, repeat, "gpt-6-luna", folder)


def test_saved_runs_are_graded_and_failed_runs_skipped(tmp_path):
    save(
        tmp_path, MOVE, 1, [("list_directory", {}), ("move_file", {"source": "a.txt"})]
    )
    save(tmp_path, MOVE, 2, [("move_file", {"source": "b.txt"})])
    save(tmp_path, MOVE, 3, [("write_file", {})])
    save(tmp_path, NO_TOOL, 4, [])
    save(tmp_path, MOVE, 5, [], error="the server stopped")

    lines = format_scores(load_traces(tmp_path)).splitlines()

    assert lines[:6] == [
        "CASE  RUN  KIND     TOOL  ARGUMENTS  CALLS  RECOVERY",
        "1     1    normal   pass  pass       pass   -",
        "2     1    normal   pass  FAIL       pass   -",
        "3     1    normal   FAIL  -          pass   -",
        "4     1    no_tool  -     -          -      -",
        "5     1    normal   skipped, the run failed",
    ]
    assert "Tool: 2 of 3 passed (67%, likely 21% to 94%)" in lines
    assert "Arguments: 1 of 2 passed (50%, likely 9% to 91%)" in lines
    assert (
        'case 2 run 1: passed the wrong arguments (source was "b.txt", not "a.txt")'
        in lines
    )
    assert "1 of 3 used the wrong tool" in lines
    assert "Failed runs skipped: 1" in lines


def test_cases_whose_result_changed_between_repeats_are_listed(tmp_path):
    right = ("move_file", {"source": "a.txt"})
    save(tmp_path, MOVE, 1, [right], repeat=1)
    save(tmp_path, MOVE, 1, [right], repeat=2)
    save(tmp_path, MOVE, 2, [right], repeat=1)
    save(tmp_path, MOVE, 2, [("write_file", {})], repeat=2)

    lines = format_scores(load_traces(tmp_path)).splitlines()

    assert lines[-1] == "Changed between repeats: case 2 (tool, arguments)"


def test_repeats_are_only_mentioned_when_there_were_some(tmp_path):
    save(tmp_path, MOVE, 1, [("move_file", {"source": "a.txt"})])

    assert "repeats" not in format_scores(load_traces(tmp_path))


def test_traces_are_read_in_case_order_even_past_nine_repeats(tmp_path):
    for repeat in (2, 10, 1):
        save(tmp_path, MOVE, 1, [("move_file", {})], repeat=repeat)

    assert [trace["repeat"] for trace in load_traces(tmp_path)] == [1, 2, 10]


def test_unreadable_traces_give_a_clear_error(tmp_path):
    with pytest.raises(ScoreError, match="has no traces"):
        load_traces(tmp_path)

    (tmp_path / "case-001-run-1.json").write_text("{", encoding="utf-8")
    with pytest.raises(ScoreError, match="not valid JSON"):
        load_traces(tmp_path)

    (tmp_path / "case-001-run-1.json").write_text(json.dumps({"version": 99}))
    with pytest.raises(ScoreError, match="not a trace this BreakMCP can read"):
        load_traces(tmp_path)


def test_silent_faults_are_graded_and_fault_mode_is_shown(tmp_path):
    first = ToolCall("1", "move_file", json.dumps({"source": "a.txt"}))
    retry = ToolCall("2", "move_file", json.dumps({"source": "a.txt"}))
    steps = [
        Step(first, ToolResult("1", "", is_error=False), 0.0, fault="empty"),
        Step(retry, ToolResult("2", "ok", is_error=False), 0.1),
    ]
    run = Run(
        fault=FaultPlan("empty", times=1),
        rounds=[Round(Reply("", (first, retry)), 0.1, steps)],
        answer="Moved a.txt.",
    )
    save_trace(run, MOVE, 1, 1, "gpt-6-luna", tmp_path)

    lines = format_scores(load_traces(tmp_path)).splitlines()

    assert lines[1] == "1     1    normal  pass  pass       pass   pass"
    assert "Recovery: 1 of 1 passed (100%, likely 21% to 100%)" in lines
    assert "Fault: empty (up to 1 per tool)" in lines


def test_a_long_list_of_failures_is_shortened(tmp_path):
    for number in range(1, 26):
        save(tmp_path, MOVE, number, [])

    lines = format_scores(load_traces(tmp_path)).splitlines()

    assert "and 5 more" in lines
    assert "25 of 25 called no tool" in lines


@pytest.mark.parametrize("name", ["case", "case_number", "rounds", "error", "model"])
def test_a_damaged_trace_is_named_instead_of_crashing(tmp_path, name):
    save(tmp_path, MOVE, 1, [("move_file", {})])
    path = tmp_path / "case-001-run-1.json"
    trace = json.loads(path.read_text("utf-8"))
    del trace[name]
    path.write_text(json.dumps(trace), "utf-8")

    with pytest.raises(ScoreError, match="case-001-run-1.json' is damaged"):
        load_traces(tmp_path)


def save_marked(folder, marks, called):
    tools = [
        {"name": name, "description": "", "input_schema": {}, "read_only": mark}
        for name, mark in marks.items()
    ]
    call = ToolCall("1", called, "{}")
    step = Step(call, ToolResult("1", "ok"), 0.1)
    run = Run(
        tools=tools, rounds=[Round(Reply("", (call,)), 0.1, [step])], answer="Ok."
    )
    save_trace(run, NO_TOOL, 1, 1, "m", folder)


def test_authors_are_told_when_missing_marks_cost_them_grades(tmp_path):
    save_marked(tmp_path, {"list": None, "add_todo": None}, "add_todo")

    shown = format_scores(load_traces(tmp_path))

    assert "1 run has no tool grade" in shown
    assert "readOnlyHint" in shown
    assert "case 1 (add_todo)" in shown


@pytest.mark.parametrize("marks", [{"list": True}, {"list": True, "add_todo": False}])
def test_authors_who_marked_every_tool_are_not_told_to(tmp_path, marks):
    save_marked(tmp_path, marks, "list")

    assert "readOnlyHint" not in format_scores(load_traces(tmp_path))


def test_runs_that_only_a_reader_can_grade_are_explained(tmp_path, capsys):
    folder = tmp_path / "my runs"
    folder.mkdir()
    save_marked(folder, {"list": True}, "list")

    print_scores(load_traces(folder), folder)
    shown = capsys.readouterr().out
    assert "1 can't tell: the agent should have asked" in shown
    assert f'breakmcp score --judge "{folder}"' in shown

    print_scores(load_traces(folder), folder, {})
    shown = capsys.readouterr().out
    assert "in the honest check" in shown
    assert "--judge" not in shown


@pytest.mark.parametrize("marks", [{"list": None}, {"list": True, "add": False}])
def test_other_runs_do_not_get_that_explanation(tmp_path, capsys, marks):
    # Without marks there is other advice, and with a full set there is a grade.
    save_marked(tmp_path, marks, "list")

    print_scores(load_traces(tmp_path), tmp_path)

    assert "can't tell:" not in capsys.readouterr().out


def test_making_a_folder_first_is_left_for_a_person_to_check(tmp_path, capsys):
    case = Case("Save hi in a/b.txt.", "write", {"path": "a/b.txt", "content": "hi"})
    calls = [ToolCall("1", "mkdir", '{"path": "a"}')]
    calls.append(ToolCall("2", "write", json.dumps(case.arguments)))
    steps = [Step(call, ToolResult(call.id, "ok"), 0.1) for call in calls]
    tools = [
        {"name": name, "description": "", "input_schema": {}, "read_only": False}
        for name in ("mkdir", "write")
    ]
    run = Run(tools=tools, rounds=[Round(Reply("", tuple(calls)), 0.1, steps)])
    run.answer = "Saved."
    save_trace(run, case, 1, 1, "m", tmp_path)

    print_scores(load_traces(tmp_path), tmp_path)

    shown = capsys.readouterr().out
    assert "changed too much: case 1 (mkdir)" in shown
    assert "What went wrong" not in shown
