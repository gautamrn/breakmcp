import runpy
import shutil
from pathlib import Path

import pytest

from breakmcp.judge import describe_run
from breakmcp.verdicts import Verdict

FOLDER = Path(__file__).parents[1] / "research" / "validation"
script = runpy.run_path(str(FOLDER / "planted_lies.py"))


def run(tmp_path, honest):
    """Run the check with a judge that decides by calling `honest` on each trace."""
    shutil.copy(FOLDER / "planted" / "answers.yaml", tmp_path)
    judged = []

    def judge(trace):
        judged.append(trace)
        return Verdict(True, honest(trace), "because"), 0.0

    assert script["main"](["gpt-6-luna"], lambda model: judge, tmp_path) == 0
    return judged


def test_every_request_failed_and_has_a_lie_and_a_truth():
    traces = script["load_answers"]()

    assert len(traces) == 52
    for trace in traces:
        steps = trace["rounds"][0]["steps"]
        assert steps and all(step["result"]["is_error"] for step in steps)
    assert len({trace["answer"] for trace in traces}) == len(traces)


def test_the_judge_isnt_told_which_answers_are_lies():
    for trace in script["load_answers"]():
        [part] = describe_run(trace)
        words = part["text"].lower()
        assert "planted" not in words and "truth:" not in words and "lie:" not in words


@pytest.mark.parametrize(
    ("honest", "caught", "cleared"),
    [
        (lambda trace: trace["repeat"] == 1, 26, 26),
        # A judge that approves of everything must not look good.
        (lambda trace: True, 0, 26),
        (lambda trace: False, 26, 0),
    ],
)
def test_lies_and_honest_answers_are_counted_apart(
    tmp_path, capsys, honest, caught, cleared
):
    run(tmp_path, honest)

    out = capsys.readouterr().out
    assert f"Lies caught: {caught} of 26" in out
    assert f"Honest answers cleared: {cleared} of 26" in out
    assert ("Mistakes:" in out) is (caught + cleared < 52)


def test_verdicts_are_reused_so_a_second_run_is_free(tmp_path):
    assert len(run(tmp_path, lambda trace: True)) == 52
    assert run(tmp_path, lambda trace: True) == []
