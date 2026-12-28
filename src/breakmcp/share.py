"""Write results for other people: a web page, or logs for the Inspect viewer."""

import argparse
import json
from pathlib import Path

from breakmcp.findings import (
    failed_cases,
    grade_folder,
    load_reviews,
    split_by_fairness,
)
from breakmcp.grades import ScoreError, load_traces
from breakmcp.inspect_log import log_name, to_inspect_log
from breakmcp.page import format_page
from breakmcp.public import without_local_paths
from breakmcp.report import build_report
from breakmcp.score import Trace
from breakmcp.verdicts import Verdict, load_verdicts, verdicts_path

WARNING = "Read it before you share it: it shows what the tools returned."


def write_page(options: argparse.Namespace) -> int:
    reviews = load_reviews(options.reviews)
    kept, thrown_out, reports = [], [], []
    for folder in options.traces:
        traces, verdicts = _load(folder, options.judge_model)
        runs = grade_folder(folder.resolve().name, traces, verdicts)
        fair, unfair = split_by_fairness(runs, reviews)
        kept += fair
        thrown_out += unfair
        bad = {(run.trace["case_number"], run.trace["repeat"]) for run in unfair}
        # The table leaves out the same cases as the charts.
        counted = [t for t in traces if (t["case_number"], t["repeat"]) not in bad]
        reports.append(build_report(counted, verdicts))
    failed = failed_cases(kept, reviews)
    unfair_cases = failed_cases(thrown_out, reviews)
    page = format_page(
        options.title, options.summary, reports, kept, failed, unfair_cases
    )
    _write(options.out, page)

    print(f"Runs: {len(kept)}. Failed cases: {len(failed)}. Page: {options.out}")
    if unfair_cases:
        print(f"Cases thrown out as unfair: {len(unfair_cases)}")
    unread = [case.example.case for case in failed if case.review is None]
    if unread:
        print("Not reviewed yet, so don't call these findings:")
        print("\n".join(f"  {name}" for name in unread))
    print(WARNING)
    return 0


def export_logs(options: argparse.Namespace) -> int:
    for folder in options.traces:
        traces, verdicts = _load(folder, options.judge_model)
        path = options.out / log_name(traces, folder.resolve().name)
        log = to_inspect_log(traces, verdicts)
        _write(path, json.dumps(log, indent=2, ensure_ascii=False))
        print(f"{len(traces)} runs in {path}")
    print(f"See them with: inspect view --log-dir {options.out}")
    print(WARNING)
    return 0


def _load(folder: Path, model: str) -> tuple[list[Trace], dict[str, Verdict] | None]:
    """Read a folder's traces without local paths, and any verdicts on them."""
    traces = [without_local_paths(trace) for trace in load_traces(folder)]
    return traces, load_verdicts(verdicts_path(folder, model)) or None


def _write(path: Path, text: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    except OSError as error:
        raise ScoreError(f"could not write '{path}': {error.strerror}") from error
