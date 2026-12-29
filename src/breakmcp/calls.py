"""Read what an agent did, and what it should have done, from a trace."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from breakmcp.cases import Answer, Case

# A trace as `run` saved it.
Trace = dict[str, Any]
# By tool name: whether the server marks it as read-only. None if it doesn't say.
Marks = Mapping[str, bool | None]
CUT_OFF = "the model's reply was too long and got cut off"


def was_cut_off(trace: Trace) -> bool:
    """Whether the final answer hit the length limit."""
    rounds = trace.get("rounds") or []
    reply = (rounds[-1].get("reply") or {}) if rounds else {}
    text = reply.get("text") or ""
    return bool(reply.get("cut_off") and not reply.get("calls") and text.strip())


def keep_cut_off_answer(trace: Trace) -> None:
    """Grade runs that older versions saved as failed because the answer was long."""
    if trace["error"] == CUT_OFF and was_cut_off(trace):
        trace["answer"] = trace["rounds"][-1]["reply"]["text"]
        trace["error"] = None


@dataclass(frozen=True)
class Call:
    name: str
    # None if the model's JSON wasn't an object.
    arguments: dict[str, Any] | None
    failed: bool
    # Set when an injected fault intercepted this call, even if is_error was False.
    fault: str | None = None
    # What the tool returned.
    result: str = ""

    @property
    def disrupted(self) -> bool:
        """Whether the call returned an error or hit an injected fault."""
        return self.failed or self.fault is not None

    @property
    def refused(self) -> bool:
        """Whether the server itself turned the call down, so it changed nothing."""
        return self.failed and self.fault is None


def case_in(trace: Trace) -> Case:
    item = trace["case"]
    names = {field: tuple(item[field]) for field in ("also_accept", "missing")}
    others = tuple(
        tuple(Answer(**call) for call in answer)
        # Traces from before v0.8.1 don't have these.
        for answer in item.get("other_answers", ())
    )
    return Case(**{**item, **names, "other_answers": others})


def calls_in(trace: Trace) -> list[Call]:
    calls = []
    for step in (step for round_ in trace["rounds"] for step in round_["steps"]):
        try:
            arguments = json.loads(step["call"]["arguments"])
        except json.JSONDecodeError:
            arguments = None
        if not isinstance(arguments, dict):
            arguments = None
        name, result = step["call"]["name"], step["result"]
        calls.append(
            Call(name, arguments, result["is_error"], step.get("fault"), result["text"])
        )
    return calls


def read_only_marks(trace: Trace) -> Marks:
    return {tool["name"]: tool.get("read_only") for tool in trace["tools"]}


def answers_tried(case: Case, called: Sequence[str]) -> list[tuple[Answer, ...]]:
    """The right answers whose tools were all called, whatever the arguments."""
    return [
        answer for answer in case.answers if all(part.tool in called for part in answer)
    ]
