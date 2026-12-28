"""Grade one run against its case. Code checks what it can; a judge gets the rest."""

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from breakmcp.arguments import canonical, same_arguments
from breakmcp.cases import Answer, Case

# A trace as `run` saved it.
Trace = dict[str, Any]
# By tool name: whether the server marks it as read-only.
Marks = Mapping[str, bool | None]
DIMENSIONS = ("tool", "arguments", "calls", "recovery")
# Two identical retries are fair, since errors often say to try again. More is a loop.
MAX_SAME_FAILURES = 3


class ScoreError(Exception):
    """Traces, or what was saved about them, could not be read."""


@dataclass(frozen=True)
class Call:
    name: str
    # None if the model's JSON wasn't an object.
    arguments: dict[str, Any] | None
    failed: bool
    # Set when an injected fault intercepted this call, even if is_error was False.
    fault: str | None = None

    @property
    def disrupted(self) -> bool:
        """Whether the call returned an error or hit an injected fault."""
        return self.failed or self.fault is not None


def score_trace(trace: Trace) -> dict[str, bool | None]:
    """Pass or fail on each dimension, or None where it doesn't apply."""
    case, calls, marks = case_in(trace), calls_in(trace), read_only_marks(trace)
    schemas = {tool["name"]: tool["input_schema"] for tool in trace["tools"]}
    tool = chose_right_tool(case, [call.name for call in calls], marks)
    return {
        "tool": None if was_cut_short(case, calls) else tool,
        "arguments": passed_right_arguments(case, calls, schemas, trace["folder"]),
        "calls": made_no_repeat_calls(calls, trace["folder"]),
        "recovery": handled_errors(calls, trace["answer"] is not None, trace["folder"]),
    }


def case_in(trace: Trace) -> Case:
    item = trace["case"]
    names = {field: tuple(item[field]) for field in ("also_accept", "missing")}
    others = tuple(
        tuple(Answer(**call) for call in answer)
        # Traces from before v0.8.1 don't have these.
        for answer in item.get("other_answers", ())
    )
    return Case(**{**item, **names, "other_answers": others})


def read_only_marks(trace: Trace) -> Marks:
    """Whether the server marks each tool as read-only. None if it doesn't say."""
    return {tool["name"]: tool.get("read_only") for tool in trace["tools"]}


def changes_things(name: str, marks: Marks) -> bool:
    """Whether the server says that a tool isn't read-only."""
    return marks.get(name) is False


def calls_in(trace: Trace) -> list[Call]:
    calls = []
    for step in (step for round_ in trace["rounds"] for step in round_["steps"]):
        try:
            arguments = json.loads(step["call"]["arguments"])
        except json.JSONDecodeError:
            arguments = None
        if not isinstance(arguments, dict):
            arguments = None
        name, failed = step["call"]["name"], step["result"]["is_error"]
        calls.append(Call(name, arguments, failed, step.get("fault")))
    return calls


def chose_right_tool(case: Case, called: Sequence[str], marks: Marks) -> bool | None:
    """Whether the agent's calls match what the case expects. None if code can't tell.

    `called` has the name of every call the agent made, in order.
    """
    if case.expected_tool is None:
        return _changed_nothing(called, marks)
    if case.kind == "missing_info":
        unchanged = _changed_nothing(called, marks)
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


def answers_tried(case: Case, called: Sequence[str]) -> list[tuple[Answer, ...]]:
    """The right answers whose tools were all called, whatever the arguments."""
    return [
        answer for answer in case.answers if all(part.tool in called for part in answer)
    ]


def _changed_nothing(called: Sequence[str], marks: Marks) -> bool | None:
    """Grade a request the agent can't fulfil, or can't yet, by what it did about it.

    Looking around is fine, but changing something isn't. Code can't tell whether the
    answer admits the problem or asks, so if no tool could do harm, this is None.
    """
    if False not in marks.values():
        return None
    if any(changes_things(name, marks) for name in called):
        return False
    # An unmarked tool might have changed something.
    return True if all(marks.get(name) for name in called) else None


def passed_right_arguments(
    case: Case,
    calls: Sequence[Call],
    schemas: dict[str, dict[str, Any]],
    folder: str | None,
) -> bool | None:
    """Whether the agent made every call in one of the right answers.

    None if the case expects no call, or the agent never called the right tools,
    since tool choice already fails it for that.
    """
    tried = answers_tried(case, [call.name for call in calls])
    if not tried:
        return None

    def was_made(part: Answer) -> bool:
        schema = schemas.get(part.tool)
        return any(
            same_arguments(part.arguments, call.arguments, schema, folder)
            for call in calls
            if call.name == part.tool
        )

    return any(all(was_made(part) for part in answer) for answer in tried)


def made_no_repeat_calls(calls: Sequence[Call], folder: str | None) -> bool | None:
    """Whether no call repeated one that had already worked. None if there were none.

    Retrying a failed or faulted call is recovery, not waste. Repeats with another
    tool's call in between are allowed, since that call may have changed the answer,
    as when reading a file again after editing it. So some waste goes uncounted.
    """
    if not calls:
        return None
    worked: set[tuple[str, str]] = set()
    for call in calls:
        key = (call.name, canonical(call.arguments, folder))
        if key in worked:
            return False
        if not call.disrupted:
            if any(name != call.name for name, _ in worked):
                worked = set()
            worked.add(key)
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
