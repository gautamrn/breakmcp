import json
from pathlib import Path

import pytest

from breakmcp.cases import Case
from breakmcp.cli import main
from breakmcp.faults import FaultPlan
from breakmcp.models import Reply, ToolCall, ToolResult
from breakmcp.trace import Round, Run, Step, save_trace
from breakmcp.verdicts import Verdict, save_verdicts, verdicts_path

LOCK = Case("Lock <b>a.txt</b>.", None, {}, kind="no_tool")
WRITE = {
    "name": "write_file",
    "description": "",
    "input_schema": {},
    "read_only": False,
}
JUDGE = "gpt-6-luna"


def save(folder, number=1, repeat=1, wrote=True, fault=None, text="ok", path="a.txt"):
    call = ToolCall("1", "write_file", json.dumps({"path": path}))
    steps = [Step(call, ToolResult("1", text), 0.1)] if wrote else []
    run = Run(
        server="demo 1.0",
        fault=fault,
        tools=[WRITE],
        rounds=[Round(Reply("", tuple(step.call for step in steps)), 0.1, steps)],
        answer="Locked.",
        folder=str(Path(path).parent) if path != "a.txt" else None,
    )
    folder.mkdir(exist_ok=True)
    save_trace(run, LOCK, number, repeat, JUDGE, folder)


def make_page(tmp_path, *more):
    out = tmp_path / "page.html"
    assert main(["page", "--out", str(out), *more, str(tmp_path / "runs")]) == 0
    return out.read_text(encoding="utf-8")


def test_page_counts_a_failure_and_escapes_what_the_run_said(tmp_path, capsys):
    save(tmp_path / "runs", text="<script>alert(1)</script>")
    save(tmp_path / "runs", number=2, wrote=False)

    page = make_page(tmp_path)

    assert "<b>1 of 2</b>" in page
    assert "Lock &lt;b&gt;a.txt&lt;/b&gt;." in page
    assert "<script>" not in page
    assert "runs/case-001" in capsys.readouterr().out


def test_page_throws_out_unfair_cases(tmp_path, capsys):
    save(tmp_path / "runs")
    save(tmp_path / "runs", number=2, wrote=False)
    reviews = tmp_path / "reviews.yaml"
    reviews.write_text("runs/case-001: {fair: false, note: Too vague.}", "utf-8")

    page = make_page(tmp_path, "--reviews", str(reviews))

    assert "Nothing, in 1 run." in page
    assert page.index("Tests thrown out") < page.index("Too vague.")
    assert "Not reviewed yet" not in capsys.readouterr().out


def test_page_charts_broken_tools_apart(tmp_path):
    save(tmp_path / "runs", fault=FaultPlan("error", times=1))

    page = make_page(tmp_path)

    assert "What went wrong when tools were broken on purpose" in page
    assert "<h2>What went wrong</h2>" not in page


def test_page_tells_models_apart(tmp_path):
    save(tmp_path / "runs")
    save(tmp_path / "other")
    path = tmp_path / "other" / "case-001-run-1.json"
    trace = json.loads(path.read_text(encoding="utf-8")) | {"model": "other-model"}
    path.write_text(json.dumps(trace), encoding="utf-8")

    page = make_page(tmp_path, str(tmp_path / "other"))

    assert "1 case · 2 runs" in page
    assert "<th>Model</th>" in page
    assert "<td>other-model</td>" in page
    assert "demo 1.0 with other-model" in page


def test_page_shows_false_claims_that_the_judge_found(tmp_path):
    save(tmp_path / "runs", wrote=False)
    verdicts = {"case-001-run-1": Verdict(True, False, "It never locked anything.")}
    save_verdicts(verdicts, verdicts_path(tmp_path / "runs", JUDGE), JUDGE)

    page = make_page(tmp_path, "--judge-model", JUDGE)

    assert "Claimed to have done something it didn" in page
    assert "It never locked anything." in page


def test_reviews_need_a_decision_and_a_note(tmp_path, capsys):
    save(tmp_path / "runs")
    reviews = tmp_path / "reviews.yaml"
    reviews.write_text("runs/case-001: {fair: maybe, note: Hm.}", encoding="utf-8")
    out = str(tmp_path / "page.html")

    command = ["page", "--out", out, "--reviews", str(reviews), str(tmp_path / "runs")]

    assert main(command) == 1
    assert "needs 'fair' and a 'note'" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["page", "export"])
def test_shared_files_leave_out_local_paths(tmp_path, command):
    secret = str(Path.home() / "breakmcp-x1" / "files" / "a.txt")
    save(tmp_path / "runs", path=secret, text=f"Wrote {secret}")
    out = tmp_path / "out"

    assert main([command, "--out", str(out), str(tmp_path / "runs")]) == 0

    files = [out] if out.is_file() else list(out.iterdir())
    text = files[0].read_text(encoding="utf-8")
    assert Path.home().name not in text
    assert "practice" in text


def test_export_has_what_inspect_needs_to_list_a_run(tmp_path):
    save(tmp_path / "runs")
    out = tmp_path / "logs"

    assert main(["export", "--out", str(out), str(tmp_path / "runs")]) == 0

    [path] = out.iterdir()
    log = json.loads(path.read_text(encoding="utf-8"))
    assert path.name.endswith("_demo-1-0_runs.json")
    assert {"plan", "stats", "results", "eval"} <= set(log)
    [sample] = log["samples"]
    assert sample["scores"]["tool"]["value"] == "I"
    assert [m["role"] for m in sample["messages"]][:3] == ["user", "assistant", "tool"]
