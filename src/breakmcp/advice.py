"""Tell the author of a server what would make its grades more useful."""

from collections.abc import Sequence

from breakmcp.calls import Trace, calls_in, case_in, read_only_marks
from breakmcp.changes import might_change_things
from breakmcp.score import score_trace, was_cut_short

MAX_SHOWN = 5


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
