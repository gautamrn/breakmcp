"""Define the `test` command, which does every step in one go."""

from pathlib import Path
from typing import Any

from breakmcp.generate import DEFAULT_MODEL
from breakmcp.keys import DefaultModel
from breakmcp.option_types import (
    add_fault_options,
    add_server_arguments,
    add_write_option,
    dollars,
    whole_number,
)


def add_test_command(commands: Any) -> None:
    parser = commands.add_parser(
        "test", help="test a server in one go: write cases, run them, and score them"
    )
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("cases.yaml"),
        metavar="FILE",
        help="YAML file of test cases, written first if there is none "
        "(default: %(default)s)",
    )
    parser.add_argument(
        "--files",
        type=Path,
        metavar="FOLDER",
        help="start the server in a temporary copy of this folder; its contents are "
        "sent to the model",
    )
    parser.add_argument(
        "--model",
        default=DefaultModel(DEFAULT_MODEL),
        help="OpenAI, Claude, or Gemini model that writes the cases and attempts them "
        "(default: %(default)s)",
    )
    parser.add_argument(
        "--repeat",
        type=whole_number,
        default=1,
        metavar="TIMES",
        help="attempts at each case, since models vary (default: %(default)s)",
    )
    parser.add_argument(
        "--max-cost",
        type=dollars,
        default=0.25,
        metavar="DOLLARS",
        help="stop once this much is spent, or inf for no limit (default: %(default)s)",
    )
    parser.add_argument(
        "--traces",
        type=Path,
        default=Path("traces"),
        metavar="FOLDER",
        help="where to save a recording of each run (default: %(default)s)",
    )
    add_fault_options(parser)
    add_write_option(parser)
    add_server_arguments(parser)
