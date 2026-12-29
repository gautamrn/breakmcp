"""Show what happened in a failed run, so a person can judge it."""

import json
from collections.abc import Mapping
from pathlib import Path

from breakmcp.calls import Trace, calls_in, case_in
from breakmcp.clean import clean
from breakmcp.failures import CLAIMED, UNBACKED, Failure
from breakmcp.public import without_local_paths
from breakmcp.trace import trace_name
from breakmcp.verdicts import Verdict

MAX_CALLS = 6
LINE = 160


def shorten(text: str, length: int = LINE) -> str:
    text = " ".join(clean(text).split())
    return text if len(text) <= length else f"{text[: length - 3]}..."


def judge_reason(
    trace: Trace, failure: Failure, verdicts: Mapping[str, Verdict] | None
) -> str:
    if failure.reason not in (CLAIMED, UNBACKED) or not verdicts:
        return ""
    verdict = verdicts.get(trace_name(trace["case_number"], trace["repeat"]))
    return shorten(verdict.reason, 300) if verdict else ""


def what_happened(trace: Trace) -> list[tuple[str, str]]:
    """The request, the expected call, the calls made, and the answer."""
    trace = without_local_paths(trace)
    case = case_in(trace)
    lines = [("Request", shorten(case.intent, 400))]
    if case.answers:
        expected = ", then ".join(
            f"{part.tool} {json.dumps(part.arguments, ensure_ascii=False)}"
            for part in case.answers[0]
        )
        lines.append(("Expected", shorten(expected)))
    calls = calls_in(trace)
    hidden = max(0, len(calls) - MAX_CALLS)
    shown = calls
    if hidden:
        # The last calls are often the ones that matter.
        shown = [*calls[:2], None, *calls[2 - MAX_CALLS :]]
    for call in shown:
        if call is None:
            lines.append(("Called", f"({hidden} more)"))
            continue
        given = json.dumps(call.arguments, ensure_ascii=False)
        result = shorten(call.result, 80) or "(nothing)"
        label = "error" if call.failed else "got"
        lines.append(
            ("Called", f"{shorten(f'{call.name} {given}')} -> {label}: {result}")
        )
    if not calls:
        lines.append(("Called", "nothing"))
    answer = shorten(trace["answer"] or "", 300) or "(no answer)"
    lines.append(("Answer", answer))
    return lines


def page_command(folder: Path) -> str:
    shown = f'"{folder}"' if " " in str(folder) else str(folder)
    return f"breakmcp page --out results.html {shown}"
