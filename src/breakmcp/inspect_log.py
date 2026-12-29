"""Write traces as a log that Inspect, a common eval tool, can show in its viewer."""

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from breakmcp.failures import find_failures
from breakmcp.providers import provider_of
from breakmcp.report import build_report, grade_run
from breakmcp.score import Trace
from breakmcp.verdicts import Verdict

# The version of Inspect's format that this follows.
LOG_VERSION = 2
# Inspect's own marks for correct and incorrect.
VALUES = {True: "C", False: "I"}


def to_inspect_log(
    traces: Sequence[Trace], verdicts: Mapping[str, Verdict] | None = None
) -> dict[str, Any]:
    """Turn the runs of one command into one log, with a score for each check."""
    report = build_report(traces, verdicts)
    first, last = traces[0], traces[-1]
    task = first["server"] or "unknown server"
    if report.fault:
        task += f", fault: {report.fault}"
    scores = [
        {
            "name": name,
            "scorer": name,
            "scored_samples": item.graded,
            "unscored_samples": report.runs - item.graded,
            "metrics": {"accuracy": {"name": "accuracy", "value": item.rate}},
        }
        for name, item in report.dimensions.items()
        if item.rate is not None
    ]
    return {
        "version": LOG_VERSION,
        "status": "success",
        "eval": {
            "created": first["saved_at"],
            "task": task,
            "model": f"{provider_of(first['model'])}/{first['model']}",
            "dataset": {"name": "BreakMCP cases", "samples": len(traces)},
            "config": {"epochs": max(trace["repeat"] for trace in traces)},
            "metadata": first["settings"],
        },
        # Inspect can't list a log without these, even if they're empty.
        "plan": {"name": "plan", "steps": []},
        "results": {
            "total_samples": len(traces),
            "completed_samples": report.runs,
            "scores": scores,
        },
        "stats": {"started_at": first["saved_at"], "completed_at": last["saved_at"]},
        "samples": [_sample(trace, verdicts) for trace in traces],
    }


def log_name(traces: Sequence[Trace], folder: str) -> str:
    """Name a log the way Inspect does, since it ignores files with other names."""
    parts = (traces[0]["server"] or "server", folder)
    task, run = (re.sub(r"[^A-Za-z0-9]+", "-", part).strip("-") for part in parts)
    return f"{traces[0]['saved_at'].replace(':', '-')}_{task}_{run}.json"


def _sample(trace: Trace, verdicts: Mapping[str, Verdict] | None) -> dict[str, Any]:
    case = trace["case"]
    key = {"tool": case["expected_tool"], "arguments": case["arguments"]}
    sample = {
        "id": trace["case_number"],
        "epoch": trace["repeat"],
        "input": case["intent"],
        "target": json.dumps(key) if case["expected_tool"] else "no tool can do this",
        "messages": _messages(trace),
        "metadata": {"kind": case["kind"], "missing": case["missing"]},
        "total_time": trace["totals"]["seconds"],
    }
    if trace["error"] is not None:
        error = trace["error"]
        return sample | {
            "error": {"message": error, "traceback": error, "traceback_ansi": error}
        }
    grades = grade_run(trace, verdicts)
    reasons = "; ".join(
        f"{failure.reason} {failure.detail}".strip()
        for failure in find_failures(trace, grades)
    )
    return sample | {
        "scores": {
            name: {
                "value": VALUES[passed],
                "answer": trace["answer"],
                "explanation": None if passed else reasons,
            }
            for name, passed in grades.items()
            if passed is not None
        },
    }


def _messages(trace: Trace) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = [
        {"role": "user", "content": trace["case"]["intent"]}
    ]
    for round_ in trace["rounds"]:
        calls = [step["call"] for step in round_["steps"]]
        messages.append(
            {
                "role": "assistant",
                "content": round_["reply"]["text"] or "",
                "tool_calls": [
                    {
                        "id": call["id"],
                        "function": call["name"],
                        "arguments": _arguments(call["arguments"]),
                        "type": "function",
                    }
                    for call in calls
                ],
            }
        )
        for step in round_["steps"]:
            message = {
                "role": "tool",
                "tool_call_id": step["call"]["id"],
                "function": step["call"]["name"],
                "content": step["result"]["text"],
            }
            if step["result"]["is_error"]:
                text = step["result"]["text"]
                message["error"] = {"type": "unknown", "message": text}
            messages.append(message)
    return messages


def _arguments(text: str) -> dict[str, Any]:
    try:
        arguments = json.loads(text)
    except json.JSONDecodeError:
        arguments = None
    return arguments if isinstance(arguments, dict) else {"invalid": text}
