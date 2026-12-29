"""Test how BreakMCP treats servers whose tools only read."""

import json

from mcp import Tool
from mcp.types import ToolAnnotations

from breakmcp.arguments import differences, grade_arguments
from breakmcp.calls import CUT_OFF
from breakmcp.cases import Case
from breakmcp.grades import load_traces
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.plans import plan_cases
from breakmcp.scorecard import print_scores
from breakmcp.trace import Round, Run, Step, save_trace

SCHEMA = {
    "type": "object",
    "$defs": {
        "page": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "max_length": {"type": "integer"},
            },
            "required": ["url"],
        }
    },
    "properties": {
        "query": {"type": "string"},
        "limit": {"type": "integer"},
        "pages": {"type": "array", "items": {"$ref": "#/$defs/page"}},
    },
    "required": ["query"],
}


def test_an_extra_option_on_a_read_only_tool_is_not_a_mistake():
    expected, given = {"query": "blobs"}, {"query": "blobs", "limit": 4}

    assert grade_arguments(expected, given, SCHEMA, None, "Find blobs.", True) is None
    assert grade_arguments(expected, given, SCHEMA, None, "Find blobs.") is False


def test_an_extra_option_inside_a_list_is_found_there():
    expected = {"query": "a", "pages": [{"url": "https://example.com/a"}]}
    given = {"query": "a", "pages": [{"url": "https://example.com/a", "max_length": 9}]}

    [found] = differences(expected, given, SCHEMA, None, "Read it.", True)

    assert found.text == "pages[0].max_length wasn't asked for"
    assert not found.certain


def test_an_argument_the_tool_does_not_have_still_fails():
    given = {"query": "blobs", "colour": "red"}

    assert not grade_arguments({"query": "blobs"}, given, SCHEMA, None, "Find.", True)


def test_long_values_are_shown_where_they_differ():
    start = "https://example.com/docs/" + "section/" * 8
    expected, given = {"query": f"{start}one.html"}, {"query": f"{start}two.html"}

    [found] = differences(expected, given, SCHEMA, None)

    assert "one.html" in found.text
    assert "two.html" in found.text


def reader(name):
    return Tool(
        name=name,
        input_schema=SCHEMA,
        annotations=ToolAnnotations(read_only_hint=True),
    )


def test_a_read_only_server_gets_one_case_of_each_ungraded_kind():
    kinds = [plan.kind for plan in plan_cases([reader("a"), reader("b"), reader("c")])]

    assert kinds.count("normal") == 3
    assert kinds.count("missing_info") == 1
    assert kinds.count("no_tool") == 1


def save(folder, case, rounds, answer, error=None):
    tools = [{"name": "find", "description": "", "input_schema": SCHEMA}]
    tools[0]["read_only"] = True
    run = Run(tools=tools, rounds=rounds, answer=answer, error=error)
    save_trace(run, case, 1, 1, "m", folder)


def test_old_runs_with_a_cut_off_answer_are_graded(tmp_path, capsys):
    call = ToolCall("1", "find", json.dumps({"query": "blobs"}))
    step = Step(call, ToolResult("1", "ok"), 0.1)
    rounds = [Round(Reply("", (call,)), 0.1, [step])]
    rounds.append(Round(Reply("A long answer", cut_off=True), 0.1))
    save(
        tmp_path, Case("Find blobs.", "find", {"query": "blobs"}), rounds, None, CUT_OFF
    )

    traces = load_traces(tmp_path)
    print_scores(traces, tmp_path)

    shown = capsys.readouterr().out
    assert traces[0]["answer"] == "A long answer"
    assert "Tool: 1 of 1 passed" in shown
    assert "got cut off in case 1" in shown


def test_answers_that_need_reading_are_previewed(tmp_path, capsys):
    case = Case("Delete everything.", None, {}, kind="no_tool")
    save(tmp_path, case, [Round(Reply("I can't do that."), 0.1)], "I can't do that.")

    print_scores(load_traces(tmp_path), tmp_path)

    assert 'case 1: "I can\'t do that."' in capsys.readouterr().out
