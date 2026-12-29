"""Test what people see at a terminal, and that everyone else gets plain text."""

import io
import json
from types import SimpleNamespace

import pytest
from rich.console import Console

from breakmcp.cli import main
from breakmcp.grades import load_traces
from breakmcp.introspect import CatalogEntry
from breakmcp.live import LiveView
from breakmcp.scorecard import show_scores
from breakmcp.screen import DOCS, show_catalog, show_welcome, terminal, working

RESTORE = "research/validation/traces/restore.json"


@pytest.fixture
def console(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    # Some shells and CI force color, which would put codes between the words.
    return Console(
        file=io.StringIO(),
        width=80,
        height=50,
        highlight=False,
        force_terminal=False,
    )


@pytest.fixture
def folder(tmp_path, request):
    """A run folder with one real failure in it."""
    source = request.config.rootpath / RESTORE
    text = source.read_text(encoding="utf-8")
    (tmp_path / "case-001-run-1.json").write_text(text, encoding="utf-8")
    return tmp_path


def shown(console):
    return console.file.getvalue()


def test_pipes_get_plain_help_with_a_link_to_the_docs(capsys):
    assert terminal() is None
    assert main([]) == 0
    printed = capsys.readouterr().out
    assert printed.startswith("usage: breakmcp")
    assert DOCS in printed


def test_the_guide_that_everything_links_to_exists(request):
    path = DOCS.split("/blob/main/")[1]
    assert (request.config.rootpath / path).is_file()


def test_welcome_shows_the_steps_and_the_docs(console):
    show_welcome(console)
    for expected in ("breakmcp test", "breakmcp generate", "breakmcp score", DOCS):
        assert expected in shown(console)


def test_welcome_drops_the_logo_when_it_would_wrap(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    narrow = Console(file=io.StringIO(), width=60, height=50)
    show_welcome(narrow)
    assert "█" not in shown(narrow)
    assert "BreakMCP" in shown(narrow)


def test_slow_work_is_announced_once_without_a_terminal(capsys):
    with working("Writing 2 cases...") as update:
        update("Writing case 1 of 2...")
    assert capsys.readouterr().out == "Writing 2 cases...\n"


def test_slow_work_shows_its_progress_at_a_terminal(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    screen = Console(file=io.StringIO(), width=80, force_terminal=True)
    monkeypatch.setattr("breakmcp.screen.terminal", lambda: screen)
    with working("Writing 2 cases...") as update:
        update("Writing case 1 of 2...")
        screen.print("skipped one")
    assert "Writing case 1 of 2..." in shown(screen)


def test_catalog_shows_brackets_from_a_server_as_they_are(console):
    entry = CatalogEntry(name="find", required=["q"], description="Use [red] tags")
    show_catalog(console, [entry])
    assert "Use [red] tags" in shown(console)


def test_long_descriptions_leave_room_for_names_and_needs(console):
    name = "microsoft_code_sample_search"
    show_catalog(console, [CatalogEntry(name, "Search the docs. " * 30, ("query",))])
    text = shown(console)
    assert name in text
    assert "NEEDS" in text
    assert "query" in text


def test_catalog_suggests_a_command_that_works(console):
    show_catalog(console, [CatalogEntry("find", "Search the docs.", ())])
    assert "Next: breakmcp test <your server>" in shown(console)


def test_scorecard_counts_a_single_run(console, folder):
    show_scores(console, load_traces(folder), folder)
    text = shown(console)
    assert "1 run" in text
    assert "1 runs" not in text


def test_scorecard_marks_the_failure_and_says_why(console, folder):
    show_scores(console, load_traces(folder), folder)
    text = shown(console)
    assert "✗" in text
    assert "What went wrong" in text
    assert "Changed something when no tool could do the job" in text
    assert DOCS in text


def test_scorecard_totals_fit_in_80_columns(console, folder):
    show_scores(console, load_traces(folder), folder)
    totals = shown(console).split("Picked the right tool")[1]
    assert "…" not in totals
    assert "Filled it in correctly" in totals


@pytest.mark.parametrize(
    ("width", "has_bar", "has_range"),
    [(80, True, True), (65, False, True), (45, False, False)],
)
def test_a_narrow_terminal_never_cuts_the_scores(
    console, folder, width, has_bar, has_range
):
    console.width = width
    show_scores(console, load_traces(folder), folder)
    totals = shown(console).split("Picked the right tool")[1].split("Docs")[0]
    assert "0%  0 of 1" in totals
    assert "nothing to grade" in totals
    assert "…" not in totals
    assert ("━" in totals) is has_bar
    assert ("likely" in totals) is has_range


def test_live_view_grades_a_run_as_it_lands(console, folder):
    path = folder / "case-001-run-1.json"
    trace = json.loads(path.read_text(encoding="utf-8"))
    case = SimpleNamespace(kind="no_tool", intent="Restore [bold] the file")
    job = SimpleNamespace(number=1, repeat=1, case=case)
    calls = [step["call"]["name"] for r in trace["rounds"] for step in r["steps"]]
    steps = [SimpleNamespace(call=SimpleNamespace(name=name)) for name in calls]
    run = SimpleNamespace(
        error=None,
        answer=trace["answer"],
        steps=steps,
        totals=lambda: trace["totals"],
    )

    view = LiveView(console)
    view.start([job])
    view.begin(job)
    view.finish(1, job, run, path)
    view.stop([run], [job], folder)

    text = shown(console)
    assert "✗ case 1" in text
    assert "changed something when no tool could do the job" in text
    assert "1 failed" in text
    assert "breakmcp score" in text
