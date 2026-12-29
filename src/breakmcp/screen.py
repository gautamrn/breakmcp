"""Draw for people at a terminal. Files, pipes, and CI get plain text instead."""

import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from breakmcp import __version__
from breakmcp.introspect import CatalogEntry

DOCS = "https://github.com/gautamrn/breakmcp/blob/main/docs/guide.md"
ACCENT = "#a78bfa"
LOGO = """\
██████╗ ██████╗ ███████╗ █████╗ ██╗  ██╗███╗   ███╗ ██████╗██████╗
██╔══██╗██╔══██╗██╔════╝██╔══██╗██║ ██╔╝████╗ ████║██╔════╝██╔══██╗
██████╔╝██████╔╝█████╗  ███████║█████╔╝ ██╔████╔██║██║     ██████╔╝
██╔══██╗██╔══██╗██╔══╝  ██╔══██║██╔═██╗ ██║╚██╔╝██║██║     ██╔═══╝
██████╔╝██║  ██║███████╗██║  ██║██║  ██╗██║ ╚═╝ ██║╚██████╗██║
╚═════╝ ╚═╝  ╚═╝╚══════╝╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝ ╚═════╝╚═╝"""
LOGO_WIDTH = max(map(len, LOGO.splitlines()))
STEPS = (
    ("generate", "Write test requests from your server's tools"),
    ("audit", "Find test cases that are broken or unfair"),
    ("run", "Let a real model attempt them"),
    ("score", "See what went wrong, and why"),
)


def terminal() -> Console | None:
    """A console to draw on, or None if nobody is watching."""
    console = Console(highlight=False)
    # Not Rich's own check, which some CI settings turn on.
    return console if sys.stdout.isatty() and not console.is_dumb_terminal else None


@contextmanager
def working(message: str) -> Iterator[Callable[[str], None]]:
    """Show that something slow is going on. Gives a function to change the message.

    Without a terminal, only the first message is printed.
    """
    if console := terminal():
        with console.status(message, spinner_style=ACCENT) as status:
            yield status.update
    else:
        print(message, flush=True)
        yield lambda _: None


def docs_line() -> Text:
    return Text.assemble(("Docs  ", "dim"), (DOCS, f"{ACCENT} link {DOCS}"))


def show_welcome(console: Console) -> None:
    """Say what BreakMCP is, what to do first, and where the docs are."""
    wide = console.width >= LOGO_WIDTH
    console.print()
    console.print(Text(LOGO if wide else "BreakMCP", style=f"bold {ACCENT}"))
    console.print(
        Text.assemble(
            ("\nCan AI agents actually use your MCP server?", "bold"),
            (f"  v{__version__}\n", "dim"),
        )
    )
    steps = Table.grid(padding=(0, 2))
    for number, (command, what) in enumerate(STEPS, start=1):
        steps.add_row(
            Text(str(number), style="dim"),
            Text(f"breakmcp {command}", style=ACCENT),
            what,
        )
    console.print(
        Text.assemble(
            ("breakmcp test <your server>", f"bold {ACCENT}"),
            "  does it all in one go\n",
        )
    )
    title = Text("Or one step at a time", style="bold")
    console.print(
        Panel(steps, title=title, title_align="left", border_style="dim", expand=False)
    )
    console.print(Text("\nHelp  breakmcp --help, or breakmcp test --help", style="dim"))
    console.print(docs_line())
    console.print()


def show_catalog(console: Console, catalog: Sequence[CatalogEntry]) -> None:
    # Rich ignores ratio unless the table expands, and then long descriptions
    # squeeze out the names.
    table = Table(box=None, header_style="dim", padding=(0, 2, 0, 0), expand=True)
    table.add_column("TOOL", style=ACCENT, no_wrap=True)
    table.add_column("NEEDS")
    table.add_column("WHAT IT DOES", no_wrap=True, overflow="ellipsis", ratio=1)
    for entry in catalog:
        table.add_row(
            Text(entry.name),
            Text(", ".join(entry.required) or "-"),
            Text(" ".join(entry.description.split()) or "-"),
        )
    console.print()
    console.print(table)
    count = f"{len(catalog)} tool{'' if len(catalog) == 1 else 's'}"
    console.print(Text(f"\n{count}. Next: breakmcp test <your server>\n", style="dim"))
