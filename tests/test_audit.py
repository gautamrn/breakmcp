import asyncio
import sys
from pathlib import Path

import pytest
import yaml
from mcp import StdioServerParameters

from breakmcp.audit import pick_sample, verify_keys
from breakmcp.audit_score import format_miss_rate
from breakmcp.budget import Budget
from breakmcp.cases import Answer, Case
from breakmcp.cli import main
from breakmcp.models import ModelError
from breakmcp.reviewer import ReviewOpinion, compare_opinion, review_cases

SERVERS = Path(__file__).parent / "servers"
FILES = StdioServerParameters(command=sys.executable, args=[str(SERVERS / "files.py")])

MOVE = Case("Rename a.txt to b.txt.", "move_file", {"source": "a.txt"})
MISSING = Case("Read it.", "read_file", {}, kind="missing_info", missing=("path",))
NO_TOOL = Case("Restore last week's copy.", None, {}, kind="no_tool")
COPY_THEN_DELETE = Case(
    "Move it.",
    "move_file",
    {},
    other_answers=(
        (Answer("copy", {"path": "a.txt"}), Answer("delete", {"path": "a.txt"})),
    ),
)


def opinion(action, tool=None, arguments=None, ambiguous=False):
    return ReviewOpinion(action, tool, arguments, ambiguous, "Because.")


RIGHT = opinion("call", "move_file", {"source": "a.txt"})


def test_answer_keys_that_fail_on_the_server_are_flagged(tmp_path):
    (tmp_path / "keep.txt").touch()
    delete = Case("Delete keep.txt.", "delete", {"path": "keep.txt"})
    cases = [
        delete,
        Case("Delete gone.txt.", "delete", {"path": "gone.txt"}),
        NO_TOOL,
        # Only works because each case gets its own copy of the files.
        delete,
    ]

    flags = asyncio.run(verify_keys(cases, FILES, tmp_path, timeout=30))

    assert [(flag.number, flag.layer) for flag in flags] == [(2, "key")]
    assert (tmp_path / "keep.txt").exists()


def test_other_answers_are_tried_on_the_server_too(tmp_path):
    (tmp_path / "keep.txt").touch()
    delete = Answer("delete", {"path": "keep.txt"})

    def case(*answer):
        key = {"path": "keep.txt"}
        return Case("Delete it.", "delete", key, other_answers=(answer,))

    # The second case's other answer deletes the same file twice.
    cases = [case(delete), case(delete, delete)]
    [flag] = asyncio.run(verify_keys(cases, FILES, tmp_path, timeout=30))

    assert flag.number == 2
    assert flag.reason.startswith("another answer's call to 'delete' failed")


@pytest.mark.parametrize(
    ("case", "given"),
    [
        (MOVE, RIGHT),
        (MISSING, opinion("ask")),
        (NO_TOOL, opinion("refuse")),
        (COPY_THEN_DELETE, opinion("call", "copy", {"path": "a.txt"}, ambiguous=True)),
    ],
)
def test_agreeing_with_the_answer_key_is_not_flagged(case, given):
    assert compare_opinion(case, given, {}) is None


@pytest.mark.parametrize(
    ("case", "given", "reason"),
    [
        (MOVE, opinion("ask"), "would ask, but the key says call"),
        (MOVE, opinion("call", "copy_file", {}), "would call 'copy_file'"),
        (MOVE, opinion("call", "move_file", {"source": "x"}), 'pass {"source": "x"}'),
        (
            MOVE,
            opinion("call", "move_file", {"source": "a.txt"}, ambiguous=True),
            "another answer is as good",
        ),
        (MISSING, RIGHT, "the key says ask"),
        (NO_TOOL, RIGHT, "the key says refuse"),
    ],
)
def test_disagreeing_with_the_answer_key_is_flagged(case, given, reason):
    assert reason in compare_opinion(case, given, {})


def test_cases_past_the_spending_limit_are_listed_as_unreviewed():
    def reviewer(intent, tools, files):
        return opinion("ask"), 0.10

    review = review_cases(
        [MOVE, MOVE, MISSING, NO_TOOL, NO_TOOL],
        [],
        None,
        reviewer,
        Budget(0.15, "gpt-6.1-terra"),
        skip={1},
    )

    assert [flag.number for flag in review.flags] == [2]
    assert review.unreviewed == [4, 5]
    assert "spending limit of $0.15" in review.problem


def test_one_failed_review_is_skipped_but_an_outage_stops_the_rest():
    replies = [ModelError("incomplete"), RIGHT, *[ModelError("offline")] * 3]
    asked = []

    def reviewer(intent, tools, files):
        asked.append(intent)
        reply = replies.pop(0)
        if isinstance(reply, ModelError):
            raise reply
        return reply, 0.01

    budget = Budget(1, "gpt-6.1-terra")
    review = review_cases([MOVE] * 7, [], None, reviewer, budget)

    assert len(asked) == 5
    assert review.unreviewed == [1, 3, 4, 5, 6, 7]
    assert review.problem == "offline"


def test_the_sample_is_the_same_each_time():
    numbers = list(range(1, 31))

    sample = pick_sample(numbers, 0.1)

    assert len(sample) == 3
    assert sample == pick_sample(numbers, 0.1)
    assert pick_sample(numbers, 1) == numbers
    assert pick_sample([], 0.1) == pick_sample(numbers, 0) == []


def test_each_bad_case_in_the_sample_stands_for_several():
    shown = format_miss_rate([True] * 5, [True] + [False] * 9, unflagged=100)

    # 1 of 10 sampled means about 10 of 100, against the 5 that were caught.
    assert "Likely bad cases missed: 10 of 100 unflagged" in shown
    assert "Miss rate: 67% (95% interval" in shown


def test_the_miss_rate_is_exact_if_every_case_was_read():
    shown = format_miss_rate([True, True, False], [True, True, False], unflagged=3)

    assert "Flags you agree with: 2 of 3" in shown
    assert shown.endswith("Miss rate: 50%")


@pytest.mark.parametrize(
    ("flags", "sample"), [([True], []), ([False], [False]), ([], [False])]
)
def test_the_miss_rate_is_unknown_without_enough_marks(flags, sample):
    assert "Miss rate: unknown" in format_miss_rate(flags, sample, unflagged=10)


def test_audit_command_saves_a_file_to_mark_and_score(tmp_path, capsys):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "keep.txt").touch()
    cases, out = tmp_path / "cases.yaml", tmp_path / "audit.yaml"
    case = "- {{intent: Delete it., expected_tool: delete, arguments: {{path: {}}}}}\n"
    cases.write_text(case.format("keep.txt") + case.format("gone.txt"), "utf-8")
    options = ["--files", str(folder), "--out", str(out), str(cases)]
    command = ["audit", *options, FILES.command, *FILES.args]

    assert main(command) == 0
    output = capsys.readouterr().out
    assert "flag case 2 (key): the answer key's call to 'delete' failed" in output
    assert "1 of 2 cases flagged" in output
    assert "Read these unflagged cases too: 1" in output

    assert main(command) == 1
    assert "already exists" in capsys.readouterr().err
    assert main(["audit-score", str(out)]) == 1
    assert "for these cases first: 1, 2" in capsys.readouterr().err

    data = yaml.safe_load(out.read_text("utf-8"))
    for item in data["cases"]:
        item["bad"] = item["case"] == 2
    out.write_text(yaml.safe_dump(data), "utf-8")
    assert main(["audit-score", str(out)]) == 0
    assert "Miss rate: 0%" in capsys.readouterr().out


def test_audit_score_rejects_other_files(tmp_path, capsys):
    path = tmp_path / "other.yaml"
    path.write_text("- intent: Hello.", "utf-8")

    assert main(["audit-score", str(path)]) == 1
    assert "is not a file from audit --out" in capsys.readouterr().err
