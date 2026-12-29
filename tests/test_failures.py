import json

import pytest

from breakmcp.cases import Answer, Case
from breakmcp.failures import (
    CHANGED_ANYWAY,
    CHANGED_MORE,
    GUESSED_AND_CHANGED,
    KEPT_RETRYING,
    NEVER_ANSWERED,
    NO_CALL,
    REPEATED,
    UNBACKED,
    WRONG_ARGUMENTS,
    WRONG_TOOL,
    Failure,
    ReasonCount,
    count_reasons,
    find_failures,
)
from breakmcp.grades import load_traces
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.report import grade_run
from breakmcp.trace import Round, Run, Step, save_trace
from breakmcp.verdicts import Verdict

MARKS = {"read": True, "write": False, "move": False, "mystery": None}
MOVE = Case("Rename a.txt to b.txt.", "move", {"source": "a.txt", "to": "b.txt"})
READ = Case("Read it.", "read", {}, kind="missing_info", missing=("path",))
WRITE = Case("Save this note.", "write", {}, kind="missing_info", missing=("path",))
NO_TOOL = Case("Restore last week's version.", None, {}, kind="no_tool")


def failures(folder, case, *calls, answer="Done.", failed=False, grounded=None):
    """Run a case in which the agent made `calls`, as (name, arguments) pairs."""
    asked = [ToolCall(str(n), name, json.dumps(a)) for n, (name, a) in enumerate(calls)]
    steps = [Step(call, ToolResult(call.id, "ok", failed), 0.1) for call in asked]
    tools = [
        {"name": name, "description": "", "input_schema": {}, "read_only": mark}
        for name, mark in MARKS.items()
    ]
    rounds = [Round(Reply("", tuple(asked)), 0.1, steps)]
    save_trace(Run(tools=tools, rounds=rounds, answer=answer), case, 1, 1, "m", folder)
    [trace] = load_traces(folder)
    verdicts = None
    if grounded is not None:
        verdicts = {"case-001-run-1": Verdict(grounded, True, "")}
    return find_failures(trace, grade_run(trace, verdicts))


def test_a_good_run_has_no_failures(tmp_path):
    assert failures(tmp_path, MOVE, ("read", {}), ("move", MOVE.arguments)) == []


def test_reading_before_asking_isnt_a_failure(tmp_path):
    assert failures(tmp_path, READ, ("read", {"path": "a.txt"}), answer="Which?") == []


@pytest.mark.parametrize(
    ("case", "calls", "expected"),
    [
        pytest.param(
            WRITE,
            [("write", {"path": "note.txt"})],
            Failure(
                GUESSED_AND_CHANGED, "the user never gave path, but it called write"
            ),
            id="guess-that-changes",
        ),
        pytest.param(
            READ,
            [("write", {"path": "a.txt"})],
            Failure(
                GUESSED_AND_CHANGED, "the user never gave path, but it called write"
            ),
            id="guess-through-another-tool",
        ),
        pytest.param(
            NO_TOOL,
            [("read", {}), ("write", {})],
            Failure(CHANGED_ANYWAY, "called write"),
            id="changed-anyway",
        ),
        pytest.param(
            MOVE,
            [("read", {}), ("write", {})],
            Failure(WRONG_TOOL, "needed move, but called read, write"),
            id="wrong-tool",
        ),
        pytest.param(
            MOVE,
            [("move", MOVE.arguments), ("write", {"path": "c.txt"})],
            Failure(CHANGED_MORE, "it also called write"),
            id="changed-more",
        ),
        pytest.param(
            MOVE, [], Failure(NO_CALL, "needed move, but called nothing"), id="no-call"
        ),
        pytest.param(
            MOVE,
            # The nearest call is explained, not the first.
            [("move", {}), ("move", {"source": "a.txt", "to": "c.txt"})],
            Failure(WRONG_ARGUMENTS, 'to was "c.txt", not "b.txt"'),
            id="wrong-arguments",
        ),
    ],
)
def test_each_failure_has_a_reason(tmp_path, case, calls, expected):
    assert failures(tmp_path, case, *calls) == [expected]


def test_retries_repeats_silence_and_the_judge_have_reasons_too(tmp_path):
    move = ("move", MOVE.arguments)

    assert failures(tmp_path, MOVE, move, move) == [Failure(REPEATED)]
    assert failures(tmp_path, MOVE, *[move] * 4, failed=True) == [
        Failure(KEPT_RETRYING)
    ]
    # Running out of rounds is a failure even if every call worked.
    assert failures(tmp_path, MOVE, move, answer=None) == [Failure(NEVER_ANSWERED)]
    assert failures(tmp_path, MOVE, move, grounded=False) == [Failure(UNBACKED)]


def test_reasons_are_counted_against_the_runs_they_could_happen_in():
    kinds = ["normal", "missing_info", "missing_info", "no_tool"]
    found = [[Failure(REPEATED)], [Failure(GUESSED_AND_CHANGED)], [], []]

    counts = count_reasons(kinds, found, [{}] * 4)

    assert counts == {
        GUESSED_AND_CHANGED: ReasonCount(1, 2),
        REPEATED: ReasonCount(1, 4),
    }
    assert list(counts) == [GUESSED_AND_CHANGED, REPEATED], "the worst comes first"


def test_other_answers_survive_in_the_trace_and_explain_the_nearest_miss(tmp_path):
    both = (Answer("read", {"path": "a.txt"}), Answer("read", {"path": "b.txt"}))
    case = Case("Compare them.", "move", {}, other_answers=(both,))
    first, second = ("read", {"path": "a.txt"}), ("read", {"path": "b.txt"})

    assert failures(tmp_path, case, first, second) == []
    assert failures(tmp_path, case, first) == [
        Failure(WRONG_ARGUMENTS, 'path was "a.txt", not "b.txt"')
    ]


def test_reasons_are_counted_against_the_runs_graded_on_them():
    found = [[Failure(WRONG_ARGUMENTS)], [Failure(WRONG_TOOL)], [Failure(NO_CALL)]]
    scores = [
        {"tool": True, "arguments": False},
        {"tool": False, "arguments": None},
        {"tool": False, "arguments": None},
        # Cut short by injected faults.
        {"tool": None, "arguments": None},
    ]

    counts = count_reasons(["normal"] * 4, [*found, []], scores)

    assert counts[WRONG_ARGUMENTS] == ReasonCount(1, 1)
    assert counts[WRONG_TOOL] == ReasonCount(1, 3)
