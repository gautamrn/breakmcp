"""Turn graded runs from several servers into the findings that a page shows."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml

from breakmcp.failures import REASONS, Failure, could_happen, find_failures
from breakmcp.report import grade_run
from breakmcp.score import ScoreError, Trace
from breakmcp.stats import wilson_interval
from breakmcp.trace import trace_name
from breakmcp.verdicts import Verdict


@dataclass(frozen=True)
class Review:
    """What a person decided after reading a failed case."""

    fair: bool
    note: str


@dataclass(frozen=True)
class GradedRun:
    # The case's name in a reviews file, such as 20261227-231726/case-021.
    case: str
    trace: Trace
    scores: dict[str, bool | None]
    failures: list[Failure]
    judge_said: str | None


@dataclass(frozen=True)
class Bar:
    """How often one thing went wrong, out of the runs where it could have."""

    reason: str
    runs: int
    possible: int
    low: float
    high: float


@dataclass(frozen=True)
class FailedCase:
    # The first run of the case that failed, to show what happened.
    example: GradedRun
    failed: int
    attempts: int
    review: Review | None

    @property
    def worst(self) -> str:
        reasons = {failure.reason for failure in self.example.failures}
        return next(reason for reason in REASONS if reason in reasons)


def load_reviews(path: Path | None) -> dict[str, Review]:
    if path is None:
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        reviews = {name: Review(**item) for name, item in data.items()}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise ScoreError(f"could not read the reviews in '{path}': {error}") from error
    except (AttributeError, TypeError):
        reviews = {"": Review("", "")}
    for review in reviews.values():
        if type(review.fair) is not bool or not isinstance(review.note, str):
            raise ScoreError(f"each case in '{path}' needs 'fair' and a 'note'")
    return reviews


def grade_folder(
    folder: str, traces: Sequence[Trace], verdicts: Mapping[str, Verdict] | None
) -> list[GradedRun]:
    """Grade every run in a folder that didn't crash."""
    runs = []
    for trace in traces:
        if trace["error"] is not None:
            continue
        scores = grade_run(trace, verdicts)
        name = trace_name(trace["case_number"], trace["repeat"])
        verdict = (verdicts or {}).get(name)
        runs.append(
            GradedRun(
                f"{folder}/{name.partition('-run-')[0]}",
                trace,
                scores,
                find_failures(trace, scores),
                verdict.reason if verdict else None,
            )
        )
    return runs


def split_by_fairness(
    runs: Sequence[GradedRun], reviews: Mapping[str, Review]
) -> tuple[list[GradedRun], list[GradedRun]]:
    """Separate the runs of cases that a person found unfair, even ones that passed."""
    unfair = {name for name, review in reviews.items() if not review.fair}
    kept = [run for run in runs if run.case not in unfair]
    return kept, [run for run in runs if run.case in unfair]


def count_bars(runs: Sequence[GradedRun]) -> list[Bar]:
    """Count each thing that went wrong, worst first."""
    bars = []
    for reason in REASONS:
        possible = [
            run
            for run in runs
            if could_happen(reason, run.trace["case"]["kind"], run.scores)
        ]
        hits = sum(reason in {f.reason for f in run.failures} for run in possible)
        if hits:
            # Repeats of a case tend to agree, so only separate cases count.
            cases = len({run.case for run in possible})
            low, high = wilson_interval(hits / len(possible) * cases, cases)
            bars.append(Bar(reason, hits, len(possible), low, high))
    return bars


def failed_cases(
    runs: Sequence[GradedRun], reviews: Mapping[str, Review]
) -> list[FailedCase]:
    """List each case that failed at least once, worst first."""
    by_case: dict[str, list[GradedRun]] = {}
    for run in runs:
        by_case.setdefault(run.case, []).append(run)
    found = []
    for name, attempts in by_case.items():
        failed = [run for run in attempts if run.failures]
        if failed:
            found.append(
                FailedCase(failed[0], len(failed), len(attempts), reviews.get(name))
            )
    return sorted(found, key=lambda case: list(REASONS).index(case.worst))
