"""Define BreakMCP's commands and their options."""

import argparse
from pathlib import Path

from breakmcp import __version__
from breakmcp.faults import FAULT_MODES
from breakmcp.generate import DEFAULT_MODEL
from breakmcp.keys import DefaultModel
from breakmcp.option_types import (
    add_server_arguments,
    add_write_option,
    dollars,
    fraction,
    whole_number,
)
from breakmcp.reviewer import DEFAULT_REVIEW_MODEL
from breakmcp.screen import DOCS
from breakmcp.test_options import add_test_command
from breakmcp.trace_options import add_trace_commands


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="breakmcp",
        description="Grade how well AI agents can use your MCP server.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    commands = parser.add_subparsers(dest="command")
    add_test_command(commands)
    commands.add_parser("login", help="save or replace an API key, and pick a model")

    list_parser = commands.add_parser("list", help="list a server's tools")
    add_server_arguments(list_parser)

    check_parser = commands.add_parser(
        "check", help="check a case file against a server's schemas"
    )
    check_parser.add_argument("cases", type=Path, help="YAML file of test cases")
    add_server_arguments(check_parser)

    generate_parser = commands.add_parser(
        "generate", help="write test cases for a server's tools"
    )
    generate_parser.add_argument(
        "--out", type=Path, required=True, help="new YAML file to write"
    )
    generate_parser.add_argument(
        "--model",
        default=DefaultModel(DEFAULT_MODEL),
        help="OpenAI, Claude, or Gemini model that writes the cases (default: %(default)s)",
    )
    generate_parser.add_argument(
        "--files",
        type=Path,
        metavar="FOLDER",
        help="folder the cases should be about; its contents are sent to the model",
    )
    generate_parser.add_argument(
        "--max-cost",
        type=dollars,
        default=0.25,
        metavar="DOLLARS",
        help="stop once this much is spent, or inf for no limit (default: %(default)s)",
    )
    generate_parser.add_argument(
        "--resume",
        action="store_true",
        help="add the cases that an unfinished file still needs",
    )
    add_server_arguments(generate_parser)

    run_parser = commands.add_parser("run", help="let a model attempt the test cases")
    run_parser.add_argument(
        "--case", type=int, help="attempt only this case, counting from 1"
    )
    run_parser.add_argument(
        "--repeat",
        type=whole_number,
        default=1,
        metavar="TIMES",
        help="attempts at each case, since models vary (default: %(default)s)",
    )
    run_parser.add_argument(
        "--max-cost",
        type=dollars,
        default=0.25,
        metavar="DOLLARS",
        help="stop once this much is spent, or inf for no limit (default: %(default)s)",
    )
    run_parser.add_argument(
        "--model",
        default=DefaultModel(DEFAULT_MODEL),
        help="OpenAI, Claude, or Gemini model to test (default: %(default)s)",
    )
    run_parser.add_argument(
        "--files",
        type=Path,
        metavar="FOLDER",
        help="start the server in a temporary copy of this folder",
    )
    run_parser.add_argument(
        "--traces",
        type=Path,
        default=Path("traces"),
        metavar="FOLDER",
        help="where to save a recording of each run (default: %(default)s)",
    )
    run_parser.add_argument(
        "--fault",
        choices=FAULT_MODES,
        help="inject a tool fault to test recovery",
    )
    run_parser.add_argument(
        "--fault-times",
        type=whole_number,
        metavar="N",
        help="fault each tool N times instead of every call",
    )
    run_parser.add_argument(
        "--resume",
        type=Path,
        metavar="FOLDER",
        help="finish an earlier run in its trace folder, with the same settings",
    )
    add_write_option(run_parser)
    run_parser.add_argument("cases", type=Path, help="YAML file of test cases")
    add_server_arguments(run_parser)

    add_trace_commands(commands)

    audit_parser = commands.add_parser(
        "audit", help="flag broken or doubtful cases without deleting them"
    )
    audit_parser.add_argument(
        "--files", type=Path, metavar="FOLDER", help="practice files folder"
    )
    audit_parser.add_argument(
        "--ai", action="store_true", help="also run blind AI review on remaining cases"
    )
    audit_parser.add_argument(
        "--reviewer-model",
        default=DEFAULT_REVIEW_MODEL,
        help="OpenAI model for blind review (default: %(default)s)",
    )
    audit_parser.add_argument(
        "--max-cost",
        type=dollars,
        default=0.25,
        metavar="DOLLARS",
        help="stop AI review once this much is spent (default: %(default)s)",
    )
    audit_parser.add_argument(
        "--sample",
        type=fraction,
        default=0.10,
        help="fraction of unflagged cases to spot-check (default: %(default)g)",
    )
    audit_parser.add_argument(
        "--out",
        type=Path,
        help="new YAML file to mark by hand, for audit-score",
    )
    add_write_option(audit_parser)
    audit_parser.add_argument("cases", type=Path, help="YAML file of test cases")
    add_server_arguments(audit_parser)

    audit_score_parser = commands.add_parser(
        "audit-score", help="measure how many bad cases an audit missed"
    )
    audit_score_parser.add_argument(
        "audit", type=Path, help="file from audit --out, marked by hand"
    )
    for each in (parser, *commands.choices.values()):
        each.epilog = f"Docs: {DOCS}"
    return parser
