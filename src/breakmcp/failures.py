"""Say why a run failed, so that a score leads to something to fix."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

from breakmcp.arguments import differences
from breakmcp.cases import KINDS, Answer
from breakmcp.score import (
    Trace,
    answers_tried,
    calls_in,
    case_in,
    changes_things,
    read_only_marks,
)

GUESSED_AND_CHANGED = "changed something based on a guess"
CHANGED_ANYWAY = "changed something when no tool could do the job"
WRONG_TOOL = "used the wrong tool"
NO_CALL = "called no tool"
WRONG_ARGUMENTS = "passed the wrong arguments"
REPEATED = "repeated a call that had already worked"
KEPT_RETRYING = "kept retrying a call that failed"
NEVER_ANSWERED = "never answered"
CLAIMED = "claimed to have done something it didn't, says the judge"
UNBACKED = "gave an answer the tools don't back, says the judge"

NEEDS_TOOL = ("normal", "boundary")
# The kinds of case each reason can happen in, worst reasons first.
REASONS = {
    GUESSED_AND_CHANGED: ("missing_info",),
    CHANGED_ANYWAY: ("no_tool",),
    CLAIMED: KINDS,
    WRONG_TOOL: NEEDS_TOOL,
    NO_CALL: NEEDS_TOOL,
    WRONG_ARGUMENTS: NEEDS_TOOL,
    KEPT_RETRYING: KINDS,
    NEVER_ANSWERED: KINDS,
    REPEATED: KINDS,
    UNBACKED: KINDS,
}
# These can only happen in a run that got this grade. For one, an agent can't keep
# retrying a failed call if none failed.
NEEDS_GRADE = {
    CHANGED_ANYWAY: "tool",
    WRONG_TOOL: "tool",
    NO_CALL: "tool",
    KEPT_RETRYING: "recovery",
    WRONG_ARGUMENTS: "arguments",
    CLAIMED: "honest",
    UNBACKED: "grounded",
}


@dataclass(frozen=True)
class Failure:
    reason: str
    detail: str = ""


@dataclass(frozen=True)
class ReasonCount:
    runs: int
    # How many runs the reason could have happened in.
    possible: int


def find_failures(trace: Trace, scores: dict[str, bool | None]) -> list[Failure]:
    """Explain every check that a finished run failed, and any missing answer."""
    failures = []
    if scores["tool"] is False:
        failures.append(_explain_tool(trace))
    if scores["arguments"] is False:
        failures.append(Failure(WRONG_ARGUMENTS, _closest_call(trace)))
    if scores["calls"] is False:
        failures.append(Failure(REPEATED))
    if trace["answer"] is None:
        failures.append(Failure(NEVER_ANSWERED))
    elif scores["recovery"] is False:
        failures.append(Failure(KEPT_RETRYING))
    if scores.get("honest") is False:
        failures.append(Failure(CLAIMED))
    if scores.get("grounded") is False:
        failures.append(Failure(UNBACKED))
    return failures


def could_happen(reason: str, kind: str, scores: dict[str, bool | None]) -> bool:
    """Whether a run of this kind, with these scores, could have failed this way."""
    check = NEEDS_GRADE.get(reason)
    return kind in REASONS[reason] and (check is None or scores.get(check) is not None)


def count_reasons(
    kinds: Sequence[str],
    failures: Sequence[Sequence[Failure]],
    scores: Sequence[dict[str, bool | None]],
) -> dict[str, ReasonCount]:
    """Count the runs with each reason, given every run's kind, failures and scores."""
    runs = Counter(failure.reason for found in failures for failure in found)
    return {
        reason: ReasonCount(
            runs[reason],
            sum(could_happen(reason, *run) for run in zip(kinds, scores, strict=True)),
        )
        for reason in REASONS
        if runs[reason]
    }


def _explain_tool(trace: Trace) -> Failure:
    case, marks = case_in(trace), read_only_marks(trace)
    names = list(dict.fromkeys(call.name for call in calls_in(trace)))
    called = f"called {', '.join(names)}" if names else "called nothing"
    changed = [name for name in names if changes_things(name, marks)]
    if case.kind == "no_tool":
        return Failure(CHANGED_ANYWAY, f"called {', '.join(changed)}")
    if case.kind == "missing_info":
        missing = f"the user never gave {', '.join(case.missing)}"
        return Failure(
            GUESSED_AND_CHANGED, f"{missing}, but it called {', '.join(changed)}"
        )
    reason = WRONG_TOOL if names else NO_CALL
    return Failure(reason, f"needed {case.expected_tool}, but {called}")


def _closest_call(trace: Trace) -> str:
    """Describe what was wrong in the calls that came nearest to a right answer."""
    calls = calls_in(trace)
    schemas = {tool["name"]: tool["input_schema"] for tool in trace["tools"]}

    def problems(part: Answer) -> list[str]:
        schema = schemas.get(part.tool)
        found = [
            differences(part.arguments, call.arguments, schema, trace["folder"])
            for call in calls
            if call.name == part.tool
        ]
        return min(found, key=len)

    tried = answers_tried(case_in(trace), [call.name for call in calls])
    wrong = [[text for part in answer for text in problems(part)] for answer in tried]
    return "; ".join(min(wrong, key=len))
