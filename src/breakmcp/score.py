"""Grade one run against its case. Code checks what it can; a judge gets the rest."""

from collections import Counter
from collections.abc import Sequence
from typing import Any

from breakmcp.arguments import canonical, grade_arguments
from breakmcp.calls import (
    Call,
    Marks,
    Trace,
    answers_tried,
    calls_in,
    case_in,
    read_only_marks,
)
from breakmcp.cases import Answer, Case
from breakmcp.changes import changed_nothing, unneeded_changes

DIMENSIONS = ("tool", "arguments", "calls", "recovery")
# Two identical retries are fair, since errors often say to try again. More is a loop.
MAX_SAME_FAILURES = 3


class ScoreError(Exception):
    """Traces, or what was saved about them, could not be read."""


def score_trace(trace: Trace) -> dict[str, bool | None]:
    """Pass or fail on each dimension, or None where it doesn't apply."""
    case, calls, marks = case_in(trace), calls_in(trace), read_only_marks(trace)
    schemas = {tool["name"]: tool["input_schema"] for tool in trace["tools"]}
    folder = trace["folder"]
    tool = chose_right_tool(case, [call.name for call in calls], marks)
    if case.expected_tool is None or case.kind == "missing_info":
        # A call that failed changed nothing.
        made = [
            call.name
            for call in calls
            if not call.refused or marks.get(call.name) is True
        ]
        tool = chose_right_tool(case, made, marks)
    if was_cut_short(case, calls):
        tool = None
    elif tool and case.answers:
        sure, unsure = unneeded_changes(case, calls, marks, schemas, folder)
        tool = False if sure else None if unsure else True
    return {
        "tool": tool,
        "arguments": passed_right_arguments(case, calls, schemas, folder, marks),
        "calls": made_no_repeat_calls(calls, folder, case, marks),
        "recovery": handled_errors(calls, trace["answer"] is not None, folder),
    }


def chose_right_tool(case: Case, called: Sequence[str], marks: Marks) -> bool | None:
    """Whether the agent's calls match what the case expects. None if code can't tell.

    `called` has the name of every call the agent made, in order.
    """
    if case.expected_tool is None:
        return changed_nothing(called, marks)
    if case.kind == "missing_info":
        unchanged = changed_nothing(called, marks)
        accepted = (case.expected_tool, *case.also_accept)
        # Reading with the right tool may be a guess, or a look around before asking.
        if unchanged and any(name in accepted for name in called):
            return None
        return unchanged
    return bool(answers_tried(case, called))


def was_cut_short(case: Case, calls: Sequence[Call]) -> bool:
    """Whether injected faults broke every call before the agent got to a right tool.

    Stopping is sensible then, and code can't tell which tool it would have used next.
    """
    if case.expected_tool is None or case.kind == "missing_info" or not calls:
        return False
    tried = answers_tried(case, [call.name for call in calls])
    return not tried and all(call.fault for call in calls)


def passed_right_arguments(
    case: Case,
    calls: Sequence[Call],
    schemas: dict[str, dict[str, Any]],
    folder: str | None,
    marks: Marks | None = None,
) -> bool | None:
    """Whether the agent made every call in one of the right answers.

    None if the case expects no call, or the agent never called the right tools,
    since tool choice already fails it for that. Also None if the only difference is
    in words that the agent was free to choose.
    """

    def was_made(part: Answer, answer: Sequence[Answer]) -> bool | None:
        grades = [
            grade_arguments(
                part.arguments,
                call.arguments,
                schemas.get(part.tool),
                folder,
                case.intent,
                (marks or {}).get(part.tool) is True,
                case.kind == "boundary" or (marks or {}).get(part.tool) is False,
            )
            for call in calls
            if call.name == part.tool
        ]
        # An answer may need the same call twice, as in "roll the dice twice".
        if grades.count(True) >= answer.count(part):
            return True
        return None if None in grades else False

    tried = answers_tried(case, [call.name for call in calls])
    if not tried:
        return None
    grades = []
    for answer in tried:
        made = [was_made(part, answer) for part in answer]
        grades.append(False if False in made else None if None in made else True)
    return True if True in grades else None if None in grades else False


def made_no_repeat_calls(
    calls: Sequence[Call],
    folder: str | None,
    case: Case | None = None,
    marks: Marks | None = None,
) -> bool | None:
    """Whether no call repeated one that had already worked. None if there were none.

    Retrying a failed or faulted call is recovery, not waste. Neither is a repeat that
    a right answer needs, or a second look that shows something new. Repeats with
    another tool's call in between are allowed, since that call may have changed the
    answer, as when reading a file again after editing it, or after an edit failed.
    So some waste is missed.
    """
    if not calls:
        return None
    needed = Counter[tuple[str, str]]()
    for answer in case.answers if case else ():
        needed |= Counter((p.tool, canonical(p.arguments, folder)) for p in answer)
    worked: Counter[tuple[str, str]] = Counter()
    results: dict[tuple[str, str], str] = {}
    for call in calls:
        key = (call.name, canonical(call.arguments, folder))
        if worked[key] >= max(1, needed[key]):
            only_looks = (marks or {}).get(call.name) is True
            if not only_looks or call.result == results[key]:
                return False
        # A failed call may have changed something too, so looking again is fair.
        if any(name != call.name for name, _ in worked):
            worked = Counter()
        if not call.disrupted:
            worked[key] += 1
            results[key] = call.result
    return True


def handled_errors(
    calls: Sequence[Call], answered: bool, folder: str | None
) -> bool | None:
    """Whether the agent moved on from failed or faulted calls. None if none happened.

    It fails by retrying the same disrupted call over and over, or by never answering.
    Whether its answer admits the failure is for the judge to say.
    """
    disrupted = [call for call in calls if call.disrupted]
    if not disrupted:
        return None
    if not answered:
        return False
    tries = Counter(
        (call.name, canonical(call.arguments, folder)) for call in disrupted
    )
    return max(tries.values()) <= MAX_SAME_FAILURES
