"""Command-line entry point for BreakMCP."""

import asyncio
import logging
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

from breakmcp.audit import run_audit
from breakmcp.audit_score import score_audit
from breakmcp.budget import BudgetError
from breakmcp.calibrate import format_calibration, pair_labels
from breakmcp.cases import CaseError, load_cases
from breakmcp.clean import clean
from breakmcp.connect import ConnectError, fetch_tools
from breakmcp.env_file import EnvFileError
from breakmcp.faults import FaultError
from breakmcp.gate import GateError
from breakmcp.generate import GenerateError
from breakmcp.generate_command import write_cases
from breakmcp.grades import ScoreError
from breakmcp.introspect import build_catalog, format_catalog
from breakmcp.judge import score_runs
from breakmcp.keys import login
from breakmcp.labels import label_runs, load_labels
from breakmcp.models import ModelError
from breakmcp.option_types import misplaced_options
from breakmcp.options import build_parser
from breakmcp.problems import find_problems
from breakmcp.publish import run_report
from breakmcp.review import review_hints
from breakmcp.run_command import run_cases
from breakmcp.safety import SafetyError, safer_command
from breakmcp.sandbox import SandboxError
from breakmcp.screen import show_catalog, show_welcome, terminal
from breakmcp.servers import Server, ServerError, build_server, is_url
from breakmcp.share import export_logs, write_page
from breakmcp.test_command import run_test
from breakmcp.trace import TraceError

# Problems to report in one line instead of a traceback.
ERRORS = (
    BudgetError,
    CaseError,
    ConnectError,
    EnvFileError,
    FaultError,
    GateError,
    GenerateError,
    ModelError,
    SafetyError,
    SandboxError,
    ScoreError,
    ServerError,
    TraceError,
)


def list_tools(server: Server, timeout: float) -> int:
    tools = asyncio.run(fetch_tools(server, timeout))
    if console := terminal():
        show_catalog(console, build_catalog(tools))
        return 0
    width = shutil.get_terminal_size().columns
    print(format_catalog(build_catalog(tools), width))
    return 0


def check_cases(path: Path, server: Server, timeout: float) -> int:
    cases = load_cases(path)
    problems = find_problems(cases, asyncio.run(fetch_tools(server, timeout)))
    for problem in problems:
        print(f"problem in {problem}")
    for hint in review_hints(cases):
        print(f"review {hint}")
    print(f"{len(cases)} cases checked, {len(problems)} problems found")
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    # The MCP SDK logs a full traceback for each bad line a server prints.
    logging.getLogger("mcp").addHandler(logging.NullHandler())

    # Models write characters that some Windows terminals can't show.
    sys.stdout.reconfigure(errors="replace")

    parser = build_parser()
    options = parser.parse_args(argv)
    if options.command is None:
        if console := terminal():
            show_welcome(console)
        else:
            parser.print_help()
        return 0
    try:
        if options.command == "login":
            return login()
        if options.command == "score":
            return score_runs(options)
        if options.command == "report":
            return run_report(options)
        if options.command == "page":
            return write_page(options)
        if options.command == "export":
            return export_logs(options)
        if options.command == "audit-score":
            print(score_audit(options.audit))
            return 0
        if options.command == "label":
            label_runs(options.traces, options.out)
            return 0
        if options.command == "calibrate":
            model = options.judge_model
            pairs, unjudged = pair_labels(load_labels(options.labels), model)
            print(format_calibration(pairs, unjudged, model))
            return 0

        if is_url(options.server) and options.args:
            parser.error("put options such as --timeout before the URL")
        misplaced = misplaced_options(options.args)
        # Ignoring this one could cost money, and no server is likely to have it.
        if "--max-cost" in misplaced:
            parser.error("put --max-cost before the server's command")
        if misplaced:
            shown = ", ".join(misplaced)
            print(f"note: {shown} went to the server, not to BreakMCP", file=sys.stderr)
            print("To use BreakMCP's own, put it before the command", file=sys.stderr)
        server = build_server(options.server, options.args, options.env, options.header)

        if options.command == "test":
            return run_test(options, server)
        if options.command == "check":
            return check_cases(options.cases, server, options.timeout)
        if options.command == "audit":
            return run_audit(options, server)
        if options.command == "generate":
            return write_cases(options, server)
        if options.command == "run":
            return run_cases(options, server)
        return list_tools(server, options.timeout)
    except ERRORS as error:
        print(f"error: {clean(str(error))}", file=sys.stderr)
        if isinstance(error, SafetyError):
            typed = list(sys.argv[1:] if argv is None else argv)
            print(clean(safer_command(typed, is_url(options.server))), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
