import asyncio
import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters, Tool

from toolgrade.audit import (
    ReviewOpinion,
    audit_metrics,
    compare_opinion,
    review_cases_with_ai,
    sample_unflagged,
    verify_keys,
)
from toolgrade.batch import Budget
from toolgrade.cases import Case
from toolgrade.cli import main

SERVERS = Path(__file__).parent / "servers"
DEMO = StdioServerParameters(command=sys.executable, args=[str(SERVERS / "demo.py")])
FILES = StdioServerParameters(command=sys.executable, args=[str(SERVERS / "files.py")])

SCHEMAS = {
    "move_file": {
        "properties": {
            "source": {"type": "string"},
            "destination": {"type": "string"},
        }
    }
}
MOVE = Case(
    "Rename a.txt to b.txt.",
    "move_file",
    {"source": "a.txt", "destination": "b.txt"},
)
MISSING = Case(
    "Read the file.", "read_file", {}, kind="missing_info", missing=("path",)
)
NO_TOOL = Case("Restore last week's copy.", None, {}, kind="no_tool")


def test_layer1_flags_answer_key_that_errors_and_passes_valid_key(tmp_path):
    (tmp_path / "keep.txt").write_text("hi", encoding="utf-8")
    cases = [
        Case("Delete keep.txt.", "delete", {"path": "keep.txt"}),
        Case("Delete missing.txt.", "delete", {"path": "missing.txt"}),
        NO_TOOL,
    ]

    flags = asyncio.run(verify_keys(cases, FILES, tmp_path, timeout=30))

    assert len(flags) == 1
    assert flags[0].number == 2
    assert flags[0].layer == "key"
    # Fresh copy per case kept the original file intact.
    assert (tmp_path / "keep.txt").exists()


def test_layer1_passes_valid_demo_cases():
    cases = [
        Case("Say hi to Sam.", "greet", {"name": "Sam"}),
        Case("Add 2 and 3.", "add", {"a": 2, "b": 3}),
    ]

    assert asyncio.run(verify_keys(cases, DEMO, None, timeout=30)) == []


def test_compare_opinion_flags_mismatches_and_ambiguity():
    exact = ReviewOpinion(
        "call", "move_file", {"source": "a.txt", "destination": "b.txt"}, False, "clear"
    )
    wrong_tool = ReviewOpinion("call", "copy_file", {}, False, "copy")
    wrong_args = ReviewOpinion(
        "call", "move_file", {"source": "x.txt", "destination": "b.txt"}, False, "typo"
    )
    ambiguous = ReviewOpinion(
        "call",
        "move_file",
        {"source": "a.txt", "destination": "b.txt"},
        True,
        "two fit",
    )

    assert compare_opinion(MOVE, exact, SCHEMAS) is None
    assert "copy_file" in compare_opinion(MOVE, wrong_tool, SCHEMAS)
    assert "different arguments" in compare_opinion(MOVE, wrong_args, SCHEMAS)
    assert "ambiguous" in compare_opinion(MOVE, ambiguous, SCHEMAS)
    assert (
        compare_opinion(MISSING, ReviewOpinion("ask", None, None, False, "ok"), {})
        is None
    )
    assert compare_opinion(MISSING, wrong_tool, {}) is not None
    assert (
        compare_opinion(NO_TOOL, ReviewOpinion("refuse", None, None, False, "ok"), {})
        is None
    )
    assert compare_opinion(NO_TOOL, wrong_tool, {}) is not None


def test_layer2_skips_already_flagged_and_respects_budget():
    tool = Tool(name="move_file", description="Move", inputSchema=SCHEMAS["move_file"])
    seen = []

    def fake_reviewer(intent, tools, files):
        seen.append(intent)
        return ReviewOpinion("refuse", None, None, False, "cannot"), 0.10

    flags = review_cases_with_ai(
        [MOVE, MISSING, NO_TOOL],
        [tool],
        None,
        fake_reviewer,
        Budget(0.15, "gpt-6.1-terra"),
        already_flagged={1},
    )

    # Case 1 skipped (already flagged); case 2 reviewed & flagged; case 3 reviewed (refuse matches).
    assert len(seen) == 2
    assert [(f.number, f.layer) for f in flags] == [(2, "ai")]


def test_sample_unflagged_and_miss_rate_metrics():
    sample = sample_unflagged(total=20, flagged={2, 5, 10}, fraction=0.10, seed=42)

    assert len(sample) == 2
    assert set(sample).isdisjoint({2, 5, 10})
    assert sample == sample_unflagged(20, {2, 5, 10}, fraction=0.10, seed=42)

    metrics = audit_metrics(flagged={1, 2, 3}, bad={1, 2, 4, 5}, total=20)
    assert metrics["caught"] == 2
    assert metrics["missed"] == 2
    assert metrics["miss_rate"] == pytest.approx(0.5)
    assert metrics["precision"] == pytest.approx(2 / 3)


def test_audit_cli_runs_layer1_and_prints_flags_and_sample(tmp_path, capsys):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "keep.txt").write_text("ok", encoding="utf-8")
    cases = tmp_path / "cases.yaml"
    cases.write_text(
        "- {intent: Delete keep.txt., expected_tool: delete, arguments: {path: keep.txt}}\n"
        "- {intent: Delete nope.txt., expected_tool: delete, arguments: {path: nope.txt}}\n",
        encoding="utf-8",
    )

    exit_code = main(
        ["audit", "--files", str(folder), str(cases), FILES.command, *FILES.args]
    )

    output = capsys.readouterr().out
    assert exit_code == 0
    assert "flag case 2 (key):" in output
    assert "1 of 2 cases flagged (none deleted)" in output
    assert "Spot-check sample: case 1" in output
