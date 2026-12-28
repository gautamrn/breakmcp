"""Define the commands that read saved traces, and need no server."""

from pathlib import Path
from typing import Any

from breakmcp.gate import DEFAULT_MAX_DROP
from breakmcp.judge import DEFAULT_JUDGE_MODEL
from breakmcp.option_types import dollars, fraction, report_name


def add_trace_commands(commands: Any) -> None:
    score_parser = commands.add_parser("score", help="grade the runs in a trace folder")
    score_parser.add_argument(
        "--judge",
        action="store_true",
        help="ask a model whether each answer is backed by the tool results",
    )
    score_parser.add_argument(
        "--judge-model",
        default=DEFAULT_JUDGE_MODEL,
        help="OpenAI model that judges (default: %(default)s)",
    )
    score_parser.add_argument(
        "--max-cost",
        type=dollars,
        default=0.25,
        metavar="DOLLARS",
        help="stop judging once this much is spent (default: %(default)s)",
    )
    score_parser.add_argument(
        "traces", type=Path, help="folder of traces from one run command"
    )

    label_parser = commands.add_parser(
        "label", help="say yourself whether answers are backed, to check the judge"
    )
    label_parser.add_argument(
        "--out", type=Path, required=True, help="YAML file to add your labels to"
    )
    label_parser.add_argument(
        "traces", type=Path, help="folder of traces from one run command"
    )

    calibrate_parser = commands.add_parser(
        "calibrate", help="measure how often the judge agrees with your labels"
    )
    calibrate_parser.add_argument(
        "--judge-model",
        default=DEFAULT_JUDGE_MODEL,
        help="OpenAI model whose verdicts to check (default: %(default)s)",
    )
    calibrate_parser.add_argument("labels", type=Path, help="YAML file of labels")

    report_parser = commands.add_parser(
        "report", help="format scores for CI, PR comments, and badges"
    )
    report_parser.add_argument(
        "--format",
        choices=("markdown", "json", "badge"),
        default="markdown",
        help="output format (default: %(default)s)",
    )
    report_parser.add_argument(
        "--out", type=Path, help="file to write instead of stdout"
    )
    report_parser.add_argument(
        "--baseline", type=Path, help="saved JSON report to compare against"
    )
    report_parser.add_argument(
        "--max-drop",
        type=fraction,
        default=DEFAULT_MAX_DROP,
        help="maximum allowed drop on deterministic checks (default: %(default)g)",
    )
    report_parser.add_argument(
        "--name",
        type=report_name,
        help="name to show, so that several reports can share a pull request",
    )
    report_parser.add_argument(
        "--judge-model", help="include saved verdicts from this judge model"
    )
    report_parser.add_argument(
        "traces", type=Path, help="folder of traces to report on"
    )
