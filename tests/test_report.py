import json

import pytest

from toolgrade.cases import Case
from toolgrade.faults import FaultPlan
from toolgrade.grades import load_traces
from toolgrade.models import Reply, ToolCall, ToolResult
from toolgrade.report import (
    REPORT_VERSION,
    DimensionSummary,
    Report,
    badge_dict,
    build_report,
    format_badge,
    format_json,
)
from toolgrade.trace import Round, Run, Step, save_trace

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
    assert report.dimensions["tool"] == DimensionSummary(passed=3, graded=4)
    assert report.dimensions["arguments"] == DimensionSummary(passed=3, graded=3)
    assert report.dimensions["calls"] == DimensionSummary(passed=4, graded=4)
    assert report.dimensions["recovery"] == DimensionSummary(passed=0, graded=0)
    assert report.overall == pytest.approx(10 / 11)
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
    assert payload["overall"] == 1.0
    assert payload["dimensions"]["tool"] == {"passed": 1, "graded": 1, "rate": 1.0}
    assert payload["dimensions"]["recovery"] == {"passed": 0, "graded": 0, "rate": None}


def test_build_report_includes_grounded_when_verdicts_are_passed(tmp_path):
    save(tmp_path, 1, [("move_file", {"source": "a.txt"})])

    report = build_report(load_traces(tmp_path), {"case-001-run-1": False})

    assert report.dimensions["grounded"] == DimensionSummary(passed=0, graded=1)


@pytest.mark.parametrize(
    ("passed", "graded", "message", "color"),
    [
        (95, 100, "95%", "brightgreen"),
        (80, 100, "80%", "green"),
        (65, 100, "65%", "yellow"),
        (40, 100, "40%", "red"),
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
        dimensions={"tool": DimensionSummary(passed, graded)},
        flaky=(),
    )

    badge = badge_dict(report)

    assert badge == {
        "schemaVersion": 1,
        "label": "ToolGrade",
        "message": message,
        "color": color,
    }
    assert json.loads(format_badge(report)) == badge
