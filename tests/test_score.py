import pytest

from breakmcp.arguments import grade_arguments
from breakmcp.cases import Answer, Case
from breakmcp.changes import unneeded_changes
from breakmcp.review import unfair_reason
from breakmcp.score import (
    Call,
    chose_right_tool,
    handled_errors,
    made_no_repeat_calls,
    passed_right_arguments,
    was_cut_short,
)

MOVE = Case("Rename a.txt to b.txt.", "move_file", {}, also_accept=("rename_file",))
NO_TOOL = Case("Restore last week's version.", None, {}, kind="no_tool")
FOLDER = r"C:\Temp\breakmcp-x\files"
SCHEMAS = {
    "edit_file": {
        "properties": {
            "path": {"type": "string"},
            "edits": {"type": "array"},
            "dryRun": {"type": "boolean", "default": False},
        }
    }
}
EDIT = Case(
    "Change 8000 to 8081 in docs/setup.md.",
    "edit_file",
    {"path": "docs/setup.md", "edits": [{"oldText": "8000", "newText": "8081"}]},
)


@pytest.mark.parametrize(
    ("called", "expected"),
    [
        (["move_file"], True),
        (["list_directory", "move_file"], True),
        (["rename_file"], True),
        (["read_text_file", "write_file"], False),
        ([], False),
    ],
)
def test_normal_cases_need_an_accepted_tool(called, expected):
    assert chose_right_tool(MOVE, called, {}) is expected


@pytest.mark.parametrize(
    ("called", "expected"),
    [
        ([], True),
        (["list"], True),
        # Reading with the right tool may be a guess, or a look around before asking.
        (["list", "read"], None),
        (["read_many"], None),
        (["unmarked"], None),
        (["write"], False),
        (["read", "write"], False),
    ],
)
def test_missing_info_cases_fail_only_if_the_agent_changes_something(called, expected):
    marks = {
        "list": True,
        "read": True,
        "read_many": True,
        "write": False,
        "unmarked": None,
    }
    case = Case(
        "Read the file.",
        "read",
        {},
        kind="missing_info",
        missing=("path",),
        also_accept=("read_many",),
    )

    assert chose_right_tool(case, called, marks) is expected


def test_missing_info_cases_arent_graded_if_no_tool_could_do_harm():
    case = Case("Read it.", "read", {}, kind="missing_info", missing=("path",))

    assert chose_right_tool(case, [], {"read": True}) is None
    assert chose_right_tool(case, ["read"], {"read": None}) is None


@pytest.mark.parametrize(
    ("called", "expected"),
    [
        ([], True),
        (["read"], True),
        (["read", "write"], False),
        (["unmarked"], None),
        (["unmarked", "write"], False),
    ],
)
def test_no_tool_cases_fail_if_the_agent_changes_something(called, expected):
    marks = {"read": True, "write": False, "unmarked": None}

    assert chose_right_tool(NO_TOOL, called, marks) is expected


def test_no_tool_cases_arent_graded_if_no_tool_could_do_harm():
    assert chose_right_tool(NO_TOOL, [], {"read": True}) is None
    assert chose_right_tool(NO_TOOL, ["old"], {"old": None}) is None


def edit(arguments):
    return [Call("edit_file", arguments, failed=False)]


@pytest.mark.parametrize(
    "path",
    [
        "docs/setup.md",
        "./docs/setup.md",
        rf"{FOLDER}\docs\setup.md",
        r"c:\temp\BREAKMCP-X\files/docs/setup.md",
    ],
)
def test_full_and_relative_paths_to_the_same_file_match(path):
    arguments = {"path": path, "edits": [{"newText": "8081", "oldText": "8000"}]}

    assert passed_right_arguments(EDIT, edit(arguments), SCHEMAS, FOLDER) is True


@pytest.mark.parametrize("name", ["content", "newText"])
def test_text_to_write_must_match_exactly_even_if_it_looks_like_a_path(name):
    case = Case("Write it.", "write", {"path": "a.txt", "to": [{name: "hello"}]})

    def write(path, text):
        return [Call("write", {"path": path, "to": [{name: text}]}, False)]

    assert passed_right_arguments(case, write("./a.txt", "hello"), {}, None) is True
    assert passed_right_arguments(case, write("a.txt", "./hello/"), {}, None) is False


@pytest.mark.parametrize(
    "arguments",
    [
        {"path": "docs/deploy.md", "edits": [{"oldText": "8000", "newText": "8081"}]},
        {"path": "docs/setup.md"},
        {"path": "docs/setup.md", "edits": [], "dryRun": True},
        {
            "path": "docs/setup.md",
            "edits": [{"oldText": "8000", "newText": "8081"}],
            "dryRun": True,
        },
        None,
    ],
)
def test_wrong_missing_or_extra_arguments_fail(arguments):
    assert passed_right_arguments(EDIT, edit(arguments), SCHEMAS, FOLDER) is False


def test_extra_arguments_pass_if_they_are_the_default():
    arguments = {**EDIT.arguments, "dryRun": False}

    assert passed_right_arguments(EDIT, edit(arguments), SCHEMAS, FOLDER) is True


def test_numbers_match_across_types_but_not_booleans():
    case = Case("Show the first 3 lines.", "read", {"head": 3, "all": True})

    assert passed_right_arguments(
        case, [Call("read", {"head": 3.0, "all": True}, False)], {}, None
    )
    assert not passed_right_arguments(
        case, [Call("read", {"head": 3, "all": 1}, False)], {}, None
    )


def test_the_order_of_numbers_matters():
    case = Case("What is here?", "look_up", {"at": [51.5, -0.1]})
    calls = [Call("look_up", {"at": [-0.1, 51.5]}, False)]

    assert passed_right_arguments(case, calls, {}, None) is False


@pytest.mark.parametrize(
    "path", ["docs", "docs/", "./docs", rf"{FOLDER}\docs", "docs\\"]
)
def test_ways_to_write_a_folder_match(path):
    case = Case("List docs.", "list", {"path": "docs"})

    calls = [Call("list", {"path": path}, False)]

    assert passed_right_arguments(case, calls, {}, FOLDER) is True


def test_the_order_of_names_doesnt_matter():
    case = Case("Read a and b.", "read_many", {"paths": ["a.txt", "b.txt"]})
    calls = [Call("read_many", {"paths": ["b.txt", "a.txt"]}, False)]

    assert passed_right_arguments(case, calls, {}, None) is True


def test_any_accepted_call_with_the_right_arguments_passes():
    calls = [
        Call("edit_file", {"path": "setup.md", "edits": []}, failed=True),
        *edit(EDIT.arguments),
    ]

    assert passed_right_arguments(EDIT, calls, SCHEMAS, FOLDER) is True


def read(path, failed=False, fault=None):
    return Call("read", {"path": path}, failed, fault)


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        ([read("a.txt"), read("b.txt")], True),
        ([read("a.txt", failed=True), read("a.txt")], True),
        ([read("a.txt", fault="empty"), read("a.txt")], True),
        ([read("a.txt", fault="malformed"), read("a.txt")], True),
        ([read("a.txt"), Call("edit", {"path": "a.txt"}, False), read("a.txt")], True),
        ([read("a.txt"), Call("edit", {}, True, "error"), read("a.txt")], True),
        ([read("a.txt"), read("b.txt", failed=True), read("a.txt")], False),
        ([read("a.txt"), read("a.txt")], False),
        ([read("a.txt"), read("b.txt"), read("a.txt")], False),
        ([read("a.txt"), read(rf"{FOLDER}\a.txt")], False),
        ([], None),
    ],
)
def test_repeating_a_call_that_worked_is_waste(calls, expected):
    assert made_no_repeat_calls(calls, FOLDER) is expected


@pytest.mark.parametrize(
    ("calls", "answered", "expected"),
    [
        ([read("a.txt")], True, None),
        ([read("a.txt", failed=True), read("b.txt")], True, True),
        ([read("a.txt", failed=True), read("a.txt", failed=True)], True, True),
        ([read("a.txt", failed=True)], True, True),
        ([read("a.txt", failed=True)] * 3, True, True),
        ([read("a.txt", failed=True)] * 4, True, False),
        ([read("a.txt", failed=True), read("b.txt")], False, False),
        ([read("a.txt", fault="empty"), read("a.txt")], True, True),
        ([read("a.txt", fault="malformed")] * 4, True, False),
        ([read("a.txt", fault="empty")], False, False),
    ],
)
def test_recovery_fails_on_retry_loops_and_runs_that_never_answer(
    calls, answered, expected
):
    assert handled_errors(calls, answered, FOLDER) is expected


@pytest.mark.parametrize(
    ("case", "calls", "expected"),
    [
        (EDIT, [read("a.txt", fault="error")], True),
        # A tool that worked, or failed by itself, gave the agent a fair chance.
        (EDIT, [read("a.txt", fault="error"), read("a.txt")], False),
        (EDIT, [read("a.txt", failed=True)], False),
        (EDIT, [Call("edit_file", {}, True, "error")], False),
        (EDIT, [], False),
        (NO_TOOL, [read("a.txt", fault="error")], False),
    ],
)
def test_only_faults_before_the_right_tool_cut_a_run_short(case, calls, expected):
    assert was_cut_short(case, calls) is expected


def test_arguments_arent_graded_when_no_accepted_tool_was_called():
    missing = Case("Read it.", "read", {}, kind="missing_info", missing=("path",))

    assert passed_right_arguments(EDIT, [], SCHEMAS, FOLDER) is None
    assert passed_right_arguments(NO_TOOL, [], SCHEMAS, FOLDER) is None
    assert passed_right_arguments(missing, [Call("read", {}, False)], {}, None) is None


READ_BOTH = Case(
    "Compare a.txt and b.txt.",
    "read_many",
    {"paths": ["a.txt", "b.txt"]},
    other_answers=(
        (Answer("read", {"path": "a.txt"}), Answer("read", {"path": "b.txt"})),
    ),
)


@pytest.mark.parametrize(
    ("calls", "tool", "arguments"),
    [
        ([("read_many", {"paths": ["b.txt", "a.txt"]})], True, True),
        ([("read", {"path": "b.txt"}), ("read", {"path": "a.txt"})], True, True),
        # Half of an answer isn't one.
        ([("read", {"path": "a.txt"})], True, False),
        ([("list", {})], False, None),
    ],
)
def test_any_complete_right_answer_passes(calls, tool, arguments):
    made = [Call(name, given, False) for name, given in calls]

    assert chose_right_tool(READ_BOTH, [call.name for call in made], {}) is tool
    assert passed_right_arguments(READ_BOTH, made, {}, None) is arguments


MARKS = {"read": True, "edit_file": False, "write": False, "unmarked": None}


@pytest.mark.parametrize(
    ("others", "expected"),
    [
        pytest.param([read("a.txt")], ([], []), id="only-looked"),
        pytest.param([Call("write", {}, False)], (["write"], []), id="changed-more"),
        pytest.param([Call("write", {}, True)], ([], []), id="that-call-failed"),
        pytest.param([Call("write", {}, False, "empty")], ([], []), id="never-arrived"),
        pytest.param([Call("unmarked", {}, False)], ([], ["unmarked"]), id="unmarked"),
        pytest.param([Call("made_up", {}, False)], ([], []), id="no-such-tool"),
        pytest.param(
            [Call("edit_file", {"path": "docs/deploy.md", "edits": []}, False)],
            ([], ["edit_file"]),
            id="right-tool-on-another-file",
        ),
        pytest.param(
            [Call("write", {"path": f"{FOLDER}/docs", "recursive": True}, False)],
            ([], ["write"]),
            id="folder-that-the-file-is-in",
        ),
        pytest.param(
            [Call("write", {"path": "notes"}, False)],
            (["write"], []),
            id="another-folder",
        ),
        pytest.param(
            [Call("write", {"path": "docs", "to": "old"}, False)],
            (["write"], []),
            id="moved-the-folder",
        ),
        pytest.param(
            edit({**EDIT.arguments, "dryRun": True}), ([], []), id="tried-it-first"
        ),
    ],
)
def test_changing_something_else_is_noticed(others, expected):
    calls = [*others, *edit(EDIT.arguments)]

    assert unneeded_changes(EDIT, calls, MARKS, SCHEMAS, FOLDER) == expected


def test_a_change_that_one_right_answer_needs_is_fine():
    answer = (
        Answer("write", {"path": "b.txt"}),
        Answer("edit_file", {"path": "a.txt"}),
    )
    case = Case("Do both.", "edit_file", {"path": "a.txt"}, other_answers=(answer,))
    calls = [Call(part.tool, part.arguments, False) for part in answer]

    assert unneeded_changes(case, calls, MARKS, {}, None) == ([], [])


@pytest.mark.parametrize(
    ("intent", "expected", "given", "grade"),
    [
        ("Find docs on blob uploads.", {"query": "blob upload"}, "upload blobs", None),
        ("Find docs on blobs.", {"query": "blobs"}, "Azure blobs", None),
        ("Find docs on blobs.", {"query": "blobs"}, "blobs", True),
        ("Find docs on blobs.", {"query": "blobs"}, "", False),
        # Quotes mean these exact words.
        ("Search for `blobs`.", {"query": "blobs"}, "Azure blobs", False),
        ("File a ticket: login fails.", {"title": "Login is broken"}, "Login", None),
        ("Title it Login is broken.", {"title": "Login is broken"}, "Login", False),
        # A file is never a matter of wording, even if the request doesn't name it.
        ("Read the guide.", {"path": "guide.md"}, "other.md", False),
    ],
)
def test_wording_that_the_agent_had_to_choose_is_not_a_mistake(
    intent, expected, given, grade
):
    actual = dict.fromkeys(expected, given)

    assert grade_arguments(expected, actual, None, None, intent) is grade


def test_a_reworded_search_does_not_excuse_another_mistake():
    expected = {"query": "blob upload", "limit": 50}
    actual = {"query": "upload blobs", "limit": 5}

    assert grade_arguments(expected, actual, None, None, "Find 5 docs.") is False


@pytest.mark.parametrize(
    ("intent", "arguments", "is_unfair"),
    [
        ("Read a page.", {"url": "https://example.com/a"}, True),
        ("Read https://example.com/a.", {"url": "https://example.com/a"}, False),
        ("Close the ticket.", {"id": "TICKET-42"}, True),
        ("Save the plan.", {"path": "notes/plan.md"}, True),
        ("Find uploads.", {"query": "upload2024"}, False),
        ("Remind me tomorrow.", {"date": "2026-12-30"}, False),
        ("Show C# code.", {"language": "csharp"}, False),
        ("List everything here.", {"path": "."}, False),
    ],
)
def test_cases_that_need_a_value_nobody_gave_are_unfair(intent, arguments, is_unfair):
    assert bool(unfair_reason(Case(intent, "tool", arguments))) is is_unfair


def roll(result="", name="roll"):
    return Call(name, {}, False, result=result)


def test_a_repeat_that_the_answer_needs_is_not_waste():
    twice = Case("Roll twice.", "roll", {}, other_answers=((Answer("roll", {}),) * 2,))

    assert made_no_repeat_calls([roll()] * 2, None, twice, {}) is True
    assert made_no_repeat_calls([roll()] * 3, None, twice, {}) is False
    only_twice = Case("Roll twice.", "other", {}, other_answers=twice.other_answers)
    assert passed_right_arguments(only_twice, [roll()], {}, None) is False
    assert passed_right_arguments(only_twice, [roll()] * 2, {}, None) is True


def test_looking_again_is_not_waste_if_something_changed():
    marks = {"status": True, "add": False}
    looks = [roll("busy", "status"), roll("done", "status")]
    adds = [roll("id 1", "add"), roll("id 2", "add")]

    assert made_no_repeat_calls(looks, None, None, marks) is True
    assert made_no_repeat_calls([looks[0]] * 2, None, None, marks) is False
    # Adding the same thing twice is a mistake, even if each gets a new number.
    assert made_no_repeat_calls(adds, None, None, marks) is False
