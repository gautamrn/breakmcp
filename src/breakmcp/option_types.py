"""Arguments that several commands share, and checks for their values."""

import argparse
import re
from collections.abc import Sequence

from breakmcp.connect import DEFAULT_TIMEOUT
from breakmcp.faults import FAULT_MODES

# Everything after a local server's command goes to the server, even these.
OWN_OPTIONS = frozenset(
    ("--allow-writes", "--cases", "--env", "--fault", "--fault-times", "--files")
    + ("--header", "--max-cost", "--model", "--out", "--repeat", "--resume")
    + ("--timeout", "--traces")
)


def add_server_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="seconds to wait for the server (default: %(default)g)",
    )
    parser.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="NAME[=VALUE]",
        help="variable for a local server; NAME alone is read from your "
        "environment or .env (can be repeated)",
    )
    parser.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="'NAME: VALUE'",
        help="HTTP header for a URL, where ${NAME} is read from your environment "
        "or .env (can be repeated)",
    )
    parser.add_argument(
        "server", help="URL of the server, or the program that starts it"
    )
    parser.add_argument(
        "args",
        nargs=argparse.REMAINDER,
        help="arguments passed to the program",
    )


def misplaced_options(args: Sequence[str]) -> list[str]:
    """Name BreakMCP's options that were typed after a local server's command."""
    names = [arg.partition("=")[0] for arg in args]
    return [name for name in dict.fromkeys(names) if name in OWN_OPTIONS]


def add_fault_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--fault",
        choices=FAULT_MODES,
        help="inject a tool fault to test recovery",
    )
    parser.add_argument(
        "--fault-times",
        type=whole_number,
        metavar="N",
        help="fault each tool N times instead of every call",
    )


def add_write_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--allow-writes",
        action="store_true",
        help="call tools that could change real data, without a copy from --files",
    )


def report_name(text: str) -> str:
    # It goes inside an HTML comment, which some symbols would end early.
    if not re.fullmatch(r"\w+([ .-]\w+)*", text):
        raise argparse.ArgumentTypeError(
            f"'{text}' may only have letters, numbers, and single spaces, dots, or dashes"
        )
    return text


def whole_number(text: str) -> int:
    if not text.isdecimal() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"'{text}' must be a whole number from 1 up")
    return int(text)


def dollars(text: str) -> float:
    try:
        amount = float(text)
    except ValueError:
        amount = 0
    # Written this way round to reject "nan" too, which would never stop a run.
    if not amount > 0:
        raise argparse.ArgumentTypeError(f"'{text}' must be an amount above 0")
    return amount


def fraction(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = -1.0
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError(f"'{text}' must be between 0 and 1")
    return value
