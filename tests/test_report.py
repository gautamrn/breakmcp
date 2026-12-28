import json

import pytest

from breakmcp.cases import Case
from breakmcp.failures import WRONG_TOOL, ReasonCount
from breakmcp.faults import FaultPlan
from breakmcp.grades import load_traces
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.report import (
    REPORT_VERSION,
    DimensionSummary,
    Report,
    build_report,
    format_badge,
    format_json,
)
from breakmcp.trace import Round, Run, Step, save_trace
from breakmcp.verdicts import Verdict

MOVE = Case("Rename a.txt to b.txt.", "move_file", {"source": "a.txt"})


def save(folder, number, calls, repeat=1, error=None, fault=None):
    tool_calls = [
        ToolCall(str(i), name, json.dumps(args)) for i, (name, args) in enumerate(calls)
    ]
    steps = [Step(c, ToolResult(c.id, "ok"), 0.1) for c in tool_calls]
    run = Run(
        server="demo 1.0",
        fault=fault,
        rounds=[Round(Reply("", tuple(tool_calls)), 0.1, steps)],
        answer="Done.",
        error=error,
    )
    save_trace(run, MOVE, number, repeat, "gpt-6-luna", folder)


def test_build_report_aggregates_dimensions_skips_crashes_and_tracks_flaky(tmp_path):
    right = ("move_file", {"source": "a.txt"})
    wrong = ("write_file", {})
    save(tmp_path, 1, [right], repeat=1)
    save(tmp_path, 1, [right], repeat=2)
    save(tmp_path, 2, [right], repeat=1)
    save(tmp_path, 2, [wrong], repeat=2)
    save(tmp_path, 3, [], repeat=1, error="server crashed")

    report = build_report(load_traces(tmp_path))

    assert report.version == REPORT_VERSION
    assert report.server == "demo 1.0"
    assert report.model == "gpt-6-luna"
    assert (report.runs, report.skipped) == (4, 1)
    assert report.dimensions["tool"] == DimensionSummary(passed=3, graded=4, cases=2)
    assert report.dimensions["arguments"] == DimensionSummary(
        passed=3, graded=3, cases=2
    )
    assert report.dimensions["calls"] == DimensionSummary(passed=4, graded=4, cases=2)
    assert report.dimensions["recovery"] == DimensionSummary(passed=0, graded=0)
    assert report.reasons == {WRONG_TOOL: ReasonCount(1, 4)}
    assert report.flaky == ("case 2 (tool, arguments)",)


def test_format_json_serializes_stable_baseline_payload(tmp_path):
    save(
        tmp_path,
        1,
        [("move_file", {"source": "a.txt"})],
        fault=FaultPlan("error", times=1),
    )

    payload = json.loads(format_json(build_report(load_traces(tmp_path))))

    assert payload["version"] == REPORT_VERSION
    assert payload["fault"] == "error (up to 1 per tool)"
    assert payload["reasons"] == {}
    assert payload["dimensions"]["tool"] == {
        "passed": 1,
        "graded": 1,
        "cases": 1,
        "rate": 1.0,
        "interval": [0.2065, 1.0],
    }
    assert payload["dimensions"]["recovery"]["interval"] is None


def test_build_report_includes_grounded_when_verdicts_are_passed(tmp_path):
    save(tmp_path, 1, [("move_file", {"source": "a.txt"})])

    verdicts = {"case-001-run-1": Verdict(False, True, "")}
    report = build_report(load_traces(tmp_path), verdicts)

    assert report.dimensions["grounded"] == DimensionSummary(
        passed=0, graded=1, cases=1
    )


@pytest.mark.parametrize(
    ("passed", "graded", "message", "color"),
    [
        (95, 100, "tool 95%, arguments 100%", "brightgreen"),
        (80, 100, "tool 80%, arguments 100%", "green"),
        (65, 100, "tool 65%, arguments 100%", "yellow"),
        (40, 100, "tool 40%, arguments 100%", "red"),
        (0, 0, "no data", "lightgrey"),
    ],
)
def test_badge_matches_shields_io_endpoint_contract(passed, graded, message, color):
    report = Report(
        version=REPORT_VERSION,
        server="demo",
        model="gpt-6-luna",
        fault=None,
        runs=1,
        skipped=0,
        dimensions={
            "tool": DimensionSummary(passed, graded),
            "arguments": DimensionSummary(graded, graded),
            # Easy to pass, so it must not lift the badge.
            "calls": DimensionSummary(100, 100),
        },
        flaky=(),
    )

    assert json.loads(format_badge(report)) == {
        "schemaVersion": 1,
        "label": "BreakMCP",
        "message": message,
        "color": color,
    }


def test_repeating_a_case_does_not_make_the_range_narrower():
    once = DimensionSummary(passed=5, graded=10, cases=10)
    ten_times = DimensionSummary(passed=50, graded=100, cases=10)

    assert (
        once.interval == ten_times.interval == pytest.approx((0.2366, 0.7634), abs=1e-4)
    )
