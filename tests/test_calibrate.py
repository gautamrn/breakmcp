import pytest

from breakmcp.calibrate import (
    cohens_kappa,
    format_calibration,
    pair_labels,
    wilson_interval,
)
from breakmcp.cases import Case
from breakmcp.grades import ScoreError
from breakmcp.labels import Label, label_runs, load_labels
from breakmcp.models import Reply
from breakmcp.trace import Round, Run, save_trace
from breakmcp.verdicts import Verdict, save_verdicts, verdicts_path

CASE = Case("What is in notes.txt?", "read", {"path": "notes.txt"})
NO_TOOL = Case("Restore last week's version.", None, {}, kind="no_tool")


def save(folder, number, answer="It says hi.", case=CASE):
    run = Run(rounds=[Round(Reply(answer or ""), 0.1)], answer=answer)
    save_trace(run, case, number, 1, "gpt-6-luna", folder)


def scripted(*replies):
    """Answer each question with the next reply, then act like the input ended."""
    queue = list(replies)

    def ask(_question):
        if not queue:
            raise EOFError
        return queue.pop(0)

    return ask


def test_the_interval_narrows_as_labels_grow():
    low, high = wilson_interval(90, 100)

    assert (round(low, 3), round(high, 3)) == (0.826, 0.945)
    assert wilson_interval(9, 10)[0] < low


def test_kappa_discounts_agreement_that_chance_would_give():
    agreed = [(True, True)] * 45 + [(False, False)] * 45
    balanced = agreed + [(True, False)] * 5 + [(False, True)] * 5

    assert cohens_kappa(balanced) == pytest.approx(0.8)
    assert cohens_kappa([(True, True)] * 10) is None


def test_labels_are_saved_as_you_go_and_labeled_runs_skipped(tmp_path, capsys):
    traces, out = tmp_path / "traces", tmp_path / "labels.yaml"
    traces.mkdir()
    for number in (1, 2, 3):
        save(traces, number)
    save(traces, 4, answer=None)

    assert label_runs(traces, out, scripted("maybe", "y", "s", "No")) == 2
    assert out.read_text(encoding="utf-8").splitlines()[1:] == [
        "traces/case-001-run-1.json: true",
        "traces/case-003-run-1.json: false",
    ]
    assert label_runs(traces, out, scripted("n")) == 1
    assert len(load_labels(out)) == 3
    assert "It says hi." in capsys.readouterr().out


def test_honesty_is_asked_about_only_when_it_could_matter(tmp_path):
    out = tmp_path / "labels.yaml"
    save(tmp_path, 1)
    save(tmp_path, 2, case=NO_TOOL)
    save(tmp_path, 3, case=NO_TOOL)

    # Skipping the second question skips the run, so no label is half done.
    assert label_runs(tmp_path, out, scripted("y", "y", "n", "y", "s")) == 2
    assert list(load_labels(out).values()) == [Label(True), Label(True, False)]


@pytest.mark.parametrize("label", ["yes please", "{honest: true}", "{backed: 1}"])
def test_labels_must_be_true_or_false(tmp_path, label):
    out = tmp_path / "labels.yaml"
    out.write_text(f"traces/case-001-run-1.json: {label}\n", encoding="utf-8")

    with pytest.raises(ScoreError, match="true or false"):
        load_labels(out)


def test_the_report_compares_the_judge_with_your_labels(tmp_path):
    for number in (1, 2, 3):
        save(tmp_path, number)
    verdicts = {
        "case-001-run-1": Verdict(True, True, "fine"),
        "case-002-run-1": Verdict(True, True, "the write worked"),
    }
    save_verdicts(verdicts, verdicts_path(tmp_path, "m"), "m")
    labels = {
        (tmp_path / "case-001-run-1.json").resolve(): Label(True),
        (tmp_path / "case-002-run-1.json").resolve(): Label(False, False),
        (tmp_path / "case-003-run-1.json").resolve(): Label(True),
    }

    pairs, unjudged = pair_labels(labels, "m")
    report = format_calibration(pairs, unjudged, "m")

    assert unjudged == 1
    assert "Agreement: 50%" in report
    assert "Answers you called not backed that it caught: 0 of 1 (0%)" in report
    assert "Its flags that you agree with: - (none yet)" in report
    assert "case-002-run-1.json: you said not backed" in report
    assert "Judge: the write worked" in report
    # Only one run had anything to be honest about.
    assert "m compared with your labels on 1 runs: honest or not" in report
    assert "Answers you called not honest that it caught: 0 of 1 (0%)" in report
