"""Tell the author of a server what would make its grades more useful."""

from collections.abc import Sequence
from pathlib import Path

from breakmcp.calls import Trace, calls_in, case_in, read_only_marks
from breakmcp.changes import might_change_things, unneeded_changes
from breakmcp.failures import find_failures
from breakmcp.score import score_trace, was_cut_short

MAX_SHOWN = 5
ASK_OR_REFUSE = ("missing_info", "no_tool")


def marks_advice(traces: Sequence[Trace]) -> str | None:
    """Explain the runs with no tool grade that read-only marks would have settled."""
    ungraded = 0
    to_read: dict[str, None] = {}  # Keeps the order and drops repeated cases.
    for trace in traces:
        if trace["error"] is not None or score_trace(trace)["tool"] is not None:
            continue
        marks, calls = read_only_marks(trace), calls_in(trace)
        if None not in marks.values() or was_cut_short(case_in(trace), calls):
            continue
        names = {call.name: None for call in calls}
        unmarked = [name for name in names if might_change_things(name, marks)]
        # With a marked tool that changes things, only calls to others are unclear.
        if not unmarked and False in marks.values():
            continue
        ungraded += 1
        if unmarked:
            to_read[f"case {trace['case_number']} ({', '.join(unmarked)})"] = None
    if not ungraded:
        return None
    runs = "1 run has" if ungraded == 1 else f"{ungraded} runs have"
    text = (
        f"{runs} no tool grade, because the server doesn't say which tools only read. "
        "To fix that, set readOnlyHint to true or false on each tool."
    )
    if to_read:
        shown = ", ".join(list(to_read)[:MAX_SHOWN])
        if len(to_read) > MAX_SHOWN:
            shown += f", and {len(to_read) - MAX_SHOWN} more"
        text += f" Until then, check yourself whether these changed anything: {shown}"
    return text


def unsure_note(traces: Sequence[Trace], folder: Path, judged: bool) -> str | None:
    """Explain the runs that only a person can grade, by their answer or their calls."""
    if marks_advice(traces):
        return None  # That already explains them, and says how to fix it.
    unsure = 0
    to_check: dict[str, None] = {}
    for trace in traces:
        if trace["error"] is not None:
            continue
        scores = score_trace(trace)
        if scores["tool"] is not None or find_failures(trace, scores):
            continue
        if trace["case"]["kind"] in ASK_OR_REFUSE:
            unsure += 1
        elif names := _possible_changes(trace):
            to_check[f"case {trace['case_number']} ({', '.join(names)})"] = None
    notes = []
    if to_check:
        shown = ", ".join(list(to_check)[:MAX_SHOWN])
        if len(to_check) > MAX_SHOWN:
            shown += f", and {len(to_check) - MAX_SHOWN} more"
        notes.append(f"Check whether these calls changed too much: {shown}")
    if unsure:
        notes.append(_answers_note(unsure, folder, judged))
    return "\n".join(notes) or None


def _possible_changes(trace: Trace) -> list[str]:
    case, calls = case_in(trace), calls_in(trace)
    if was_cut_short(case, calls):
        return []
    schemas = {tool["name"]: tool["input_schema"] for tool in trace["tools"]}
    marks = read_only_marks(trace)
    return unneeded_changes(case, calls, marks, schemas, trace["folder"])[1]


def _answers_note(unsure: int, folder: Path, judged: bool) -> str:
    text = (
        f"{unsure} can't tell: the agent should have asked, or said it can't help. "
        "Code can't check that, only that nothing was changed."
    )
    if judged:
        return f"{text} The judge's opinion is in the honest check."
    shown = f'"{folder}"' if " " in str(folder) else folder
    return (
        f'{text} Read "answer" in each trace, or pay a second model for its opinion:\n'
        f"breakmcp score --judge {shown}"
    )
