import asyncio
from pathlib import Path

import pytest

from breakmcp.batch import plan_jobs, run_batch
from breakmcp.budget import Budget, BudgetError
from breakmcp.cases import Case
from breakmcp.connect import ConnectError
from breakmcp.models import ModelError, Reply, ToolResult, Usage
from breakmcp.trace import Round, Run

CASES = [Case("Greet Priya.", "greet", {}), Case("Greet John.", "greet", {})]


def test_every_case_is_attempted_once_before_any_is_repeated():
    jobs = plan_jobs(CASES, None, 2)

    assert [(job.number, job.repeat) for job in jobs] == [
        (1, 1),
        (2, 1),
        (1, 2),
        (2, 2),
    ]


def test_one_case_can_be_repeated():
    jobs = plan_jobs(CASES, 2, 3)

    assert [(job.number, job.repeat) for job in jobs] == [(2, 1), (2, 2), (2, 3)]


def test_the_budget_is_shared_and_checked_before_each_request():
    requests = []

    async def model(message):
        requests.append(message)
        return Reply("Hi", usage=Usage(cost=0.04))

    budget = Budget(0.10, "gpt-6-luna")

    async def spend():
        # Each case has its own conversation, but they all share the budget.
        while True:
            await budget.guard(model)("Hi")

    with pytest.raises(BudgetError, match=r"spending limit of \$0.1"):
        asyncio.run(spend())
    assert len(requests) == 3


def test_an_unknown_price_needs_an_explicit_choice():
    with pytest.raises(BudgetError, match="price of 'a-new-model' is unknown"):
        Budget(0.25, "a-new-model")

    Budget(float("inf"), "a-new-model")


class Batch:
    """Runs jobs whose outcomes are given: an error to raise, or None for success."""

    def __init__(self, *outcomes, replied=True):
        self.outcomes = list(outcomes)
        self.replied = replied
        self.saved = []

    def attempt(self, job, run):
        outcome = self.outcomes.pop(0)
        if outcome is None or self.replied:
            run.rounds.append(Round(Reply("Hi", usage=Usage(cost=0.01)), 1.0))
        if outcome is not None:
            raise outcome
        run.answer = "Hi"

    def save(self, job, run):
        self.saved.append(run)
        return Path("traces") / "case.json"

    def run(self):
        jobs = plan_jobs(CASES, None, len(self.outcomes) // 2)
        return run_batch(jobs, self.attempt, self.save)


def test_a_broken_run_does_not_stop_the_others(capsys):
    batch = Batch(None, ConnectError("the server stopped"), None, None)

    assert batch.run() == 1

    output = capsys.readouterr().out
    assert "[1/4] case 1 (normal): no calls (1.0s, $0.01000)" in output
    assert "[2/4] case 2 (normal): FAILED: the server stopped" in output
    assert "4 of 4 runs saved to traces\nFailed: 1\nCost: $0.04000" in output


@pytest.mark.parametrize(
    ("batch", "saved"),
    [
        pytest.param(
            Batch(ConnectError("no"), None, replied=False), 0, id="never-started"
        ),
        pytest.param(
            Batch(None, *[ModelError("no")] * 3, None, None), 4, id="three-in-a-row"
        ),
        pytest.param(Batch(None, BudgetError("no"), None, None), 2, id="budget"),
        pytest.param(Batch(None, KeyboardInterrupt(), None, None), 2, id="ctrl-c"),
    ],
)
def test_a_problem_that_affects_every_run_stops_the_batch(batch, saved):
    with pytest.raises((ConnectError, ModelError, BudgetError, KeyboardInterrupt)):
        batch.run()

    assert len(batch.saved) == saved
    assert all(isinstance(run, Run) for run in batch.saved)


def test_one_tool_that_keeps_crashing_does_not_stop_the_batch():
    crash = ConnectError("the server stopped during 'crash'")
    batch = Batch(None, *[crash] * 4, None)

    assert batch.run() == 4
    assert len(batch.saved) == 6


def test_crashes_in_three_different_tools_do_stop_it():
    crashes = [ConnectError(f"the server stopped during '{name}'") for name in "abc"]

    with pytest.raises(ConnectError, match="'c'"):
        Batch(None, *crashes, None, None).run()


def test_a_huge_tool_result_is_stopped_before_it_is_paid_for():
    sent = []

    async def model(message):
        sent.append(message)
        return Reply("Hi", usage=Usage(input_tokens=100, cost=0.0001))

    async def talk(text):
        send = Budget(0.01, "gpt-6-luna").guard(model)
        await send("Read the file.")
        await send([ToolResult("1", text)])

    with pytest.raises(BudgetError, match=r"next request would cost about \$0\."):
        asyncio.run(talk("x" * 5_000_000))
    assert len(sent) == 1

    asyncio.run(talk("x" * 1_000))
    assert len(sent) == 3


def test_a_long_conversation_counts_at_the_lower_price_for_repeats():
    budget = Budget(0.01, "gpt-6-luna")

    budget.check(new_tokens=100, seen_tokens=200_000)
    with pytest.raises(BudgetError):
        budget.check(new_tokens=200_000)
