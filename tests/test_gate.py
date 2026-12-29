import json
from dataclasses import replace

import pytest

from breakmcp.cases import Case
from breakmcp.cli import main
from breakmcp.failures import WRONG_TOOL, ReasonCount
from breakmcp.gate import (
    GateError,
    check_regression,
    load_baseline,
)
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.publish import COMMENT_MARKER, format_markdown
from breakmcp.report import REPORT_VERSION, DimensionSummary, Report, format_json
from breakmcp.trace import Round, Run, Step, save_trace

MOVE = Case("Rename a.txt to b.txt.", "move_file", {"source": "a.txt"})


def make_report(dims, flaky=(), skipped=0, fault=None):
    return Report(
        version=REPORT_VERSION,
        server="demo 1.0",
        model="gpt-6-luna",
        fault=fault,
        runs=10,
        skipped=skipped,
        dimensions={name: DimensionSummary(p, g, g) for name, (p, g) in dims.items()},
        flaky=flaky,
    )


def save_run(folder, number, calls):
    tool_calls = [
        ToolCall(str(i), name, json.dumps(args)) for i, (name, args) in enumerate(calls)
    ]
    steps = [Step(c, ToolResult(c.id, "ok"), 0.1) for c in tool_calls]
    run = Run(
        server="demo 1.0",
        rounds=[Round(Reply("", tuple(tool_calls)), 0.1, steps)],
        answer="Done.",
    )
    save_trace(run, MOVE, number, 1, "gpt-6-luna", folder)


def test_gate_passes_within_tolerance_and_fails_on_real_drop():
    baseline = make_report({"tool": (10, 10), "arguments": (10, 10)})
    within = make_report({"tool": (19, 20), "arguments": (10, 10)})
    dropped = make_report({"tool": (8, 10), "arguments": (10, 10)})

    ok = check_regression(within, baseline, max_drop=0.05)
    bad = check_regression(dropped, baseline, max_drop=0.05)

    assert ok.passed is True
    assert ok.failures == ()
    assert bad.passed is False
    assert "tool dropped 20% (100% -> 80%, max drop 5%)" in bad.failures[0]


def test_grounded_judge_dimension_is_advisory_and_never_blocks_merge():
    baseline = make_report({"tool": (10, 10), "grounded": (10, 10)})
    current = make_report({"tool": (10, 10), "grounded": (5, 10)})

    gate = check_regression(current, baseline, max_drop=0.05)

    assert gate.passed is True
    assert gate.deltas["grounded"].advisory is True
    assert gate.deltas["grounded"].regressed is False


def test_ungraded_dimensions_do_not_trigger_regression():
    baseline = make_report({"tool": (10, 10), "recovery": (0, 0)})
    current = make_report({"tool": (10, 10), "recovery": (1, 2)})

    gate = check_regression(current, baseline, max_drop=0.05)

    assert gate.passed is True
    assert gate.deltas["recovery"].delta is None


def test_a_check_that_stops_being_graded_is_a_regression():
    baseline = make_report({"tool": (10, 10), "recovery": (2, 2)})
    current = make_report({"tool": (0, 0), "recovery": (0, 0)})

    gate = check_regression(current, baseline)

    # Recovery has nothing to grade once the tools stop failing, which is good news.
    assert gate.failures == ("tool was 100%, but wasn't graded now",)


def test_a_baseline_from_another_model_or_fault_is_refused():
    baseline = make_report({"tool": (10, 10)})

    with pytest.raises(GateError, match="its model was gpt-6-luna"):
        check_regression(replace(baseline, model="other"), baseline)
    with pytest.raises(GateError, match="its fault was none, and this one is error"):
        check_regression(replace(baseline, fault="error"), baseline)


def test_a_baseline_for_another_server_or_other_cases_is_refused(tmp_path):
    baseline = replace(make_report({"tool": (10, 10)}), cases="abc")

    with pytest.raises(GateError, match="for the server demo, and this one is todo"):
        check_regression(replace(baseline, server="todo 1.0"), baseline)
    with pytest.raises(GateError, match="the test cases have changed"):
        check_regression(replace(baseline, cases="def"), baseline)

    # Comparing versions of one server is the point. Old baselines don't have cases.
    assert check_regression(replace(baseline, server="demo 2.0-rc1"), baseline).passed
    assert check_regression(baseline, replace(baseline, cases=None)).passed
    path = tmp_path / "baseline.json"
    path.write_text(format_json(baseline), encoding="utf-8")
    assert load_baseline(path) == baseline


def test_the_gate_fails_if_every_run_crashed():
    baseline = make_report({"tool": (10, 10)})
    crashed = replace(make_report({"tool": (0, 0)}, skipped=10), runs=0)

    gate = check_regression(crashed, baseline)

    assert gate.passed is False
    assert gate.failures == ("no run finished, so nothing could be graded",)


def test_the_gate_fails_if_fewer_runs_finished_than_in_the_baseline():
    baseline = replace(make_report({"tool": (20, 20)}), runs=20)
    # Still 100%, but of almost nothing.
    mostly_crashed = replace(make_report({"tool": (1, 1)}, skipped=19), runs=1)
    more_cases = replace(make_report({"tool": (25, 25)}), runs=25)

    [failure] = check_regression(mostly_crashed, baseline).failures

    assert "fewer runs finished than in the baseline (1, not 20)" in failure
    assert check_regression(more_cases, baseline).passed is True


def test_baseline_roundtrip_and_invalid_files(tmp_path):
    report = make_report({"tool": (9, 10), "calls": (10, 10)})
    report = replace(report, reasons={WRONG_TOOL: ReasonCount(1, 10)})
    path = tmp_path / "baseline.json"
    path.write_text(format_json(report), encoding="utf-8")

    assert load_baseline(path) == report

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{", encoding="utf-8")
    with pytest.raises(GateError, match="not valid JSON"):
        load_baseline(bad_json)

    wrong_version = tmp_path / "v99.json"
    wrong_version.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(GateError, match="not a baseline report"):
        load_baseline(wrong_version)


def test_markdown_includes_sticky_marker_deltas_and_regressions():
    baseline = make_report({"tool": (10, 10), "grounded": (10, 10)})
    current = make_report(
        {"tool": (7, 10), "grounded": (8, 10)},
        flaky=("case 2 (tool)",),
        skipped=1,
    )
    current = replace(current, reasons={WRONG_TOOL: ReasonCount(3, 10)})
    gate = check_regression(current, baseline, max_drop=0.05)

    md = format_markdown(current, gate)

    assert md.startswith(COMMENT_MARKER)
    assert "Regression Detected" in md
    assert "| tool | 7/10 | 70% | 40% to 89% | 100% | -30% | FAIL |" in md
    assert "| grounded | 8/10 | 80% | 49% to 94% | 100% | -20% | advisory |" in md
    assert "### Why runs failed\n- used the wrong tool: 3 of 10" in md
    assert "### Regressions" in md
    assert "Changed between repeats: case 2 (tool)" in md
    assert "Failed runs skipped: 1" in md


def test_report_cli_writes_baseline_badge_and_fails_gate_on_regression(
    tmp_path, capsys
):
    good = tmp_path / "good"
    bad = tmp_path / "bad"
    good.mkdir()
    bad.mkdir()
    save_run(good, 1, [("move_file", {"source": "a.txt"})])
    save_run(bad, 1, [("write_file", {})])

    baseline = tmp_path / "baseline.json"
    badge = tmp_path / "badge.json"
    comment = tmp_path / "comment.md"

    assert main(["report", "--format", "json", "--out", str(baseline), str(good)]) == 0
    assert main(["report", "--format", "badge", "--out", str(badge), str(good)]) == 0
    assert (
        json.loads(badge.read_text("utf-8"))["message"] == "tool 100%, arguments 100%"
    )

    exit_code = main(
        [
            "report",
            "--format",
            "markdown",
            "--baseline",
            str(baseline),
            "--max-drop",
            "0.05",
            "--out",
            str(comment),
            str(bad),
        ]
    )

    assert exit_code == 1
    assert "regression: tool dropped 100%" in capsys.readouterr().err
    assert "Regression Detected" in comment.read_text("utf-8")


def test_a_report_with_crashed_runs_never_says_passed():
    report = make_report({"tool": (10, 10)}, skipped=1)

    md = format_markdown(report, check_regression(report, report))

    assert "## BreakMCP Report: Incomplete" in md
    assert "Passed\n" not in md


def test_named_reports_have_their_own_comment(tmp_path, capsys):
    save_run(tmp_path, 1, [("move_file", {"source": "a.txt"})])

    assert main(["report", "--name", "my server", str(tmp_path)]) == 0
    marker, heading, *_ = capsys.readouterr().out.splitlines()
    assert marker == "<!-- breakmcp-report: my server -->"
    assert heading == "## BreakMCP Report (my server)"

    with pytest.raises(SystemExit):
        main(["report", "--name", "x --> y", str(tmp_path)])
