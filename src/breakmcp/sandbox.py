"""Give each test case its own copy of a folder of practice files."""

import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

# Keeps a wrong folder, such as a whole project, from being sent to a model.
MAX_DESCRIPTION_LENGTH = 50_000


class SandboxError(Exception):
    """The practice files could not be read or copied."""


@contextmanager
def fresh_copy(folder: Path) -> Iterator[Path]:
    """Copy a folder to a temporary place, and delete the copy afterwards.

    This keeps cases from affecting each other. It isn't a security boundary: a
    server can still reach the rest of the computer.
    """
    _check_links(folder)
    # On Windows, a server that is slow to exit can briefly lock its folder.
    with TemporaryDirectory(prefix="breakmcp-", ignore_cleanup_errors=True) as parent:
        copy = Path(parent).resolve() / folder.resolve().name
        try:
            shutil.copytree(folder, copy)
        except OSError as error:
            raise SandboxError(f"could not copy '{folder}': {error}") from error
        yield copy


def describe_files(folder: Path) -> str:
    """List the files in a folder, with the contents of the text files.

    Hidden files such as .env are left out, since they often hold secrets.
    """
    if not folder.is_dir():
        raise SandboxError(f"'{folder}' is not a folder")
    _check_links(folder)
    parts: list[str] = []
    length = 0
    try:
        for path in sorted(folder.rglob("*")):
            inside = path.relative_to(folder)
            if not path.is_file() or any(p.startswith(".") for p in inside.parts):
                continue
            part = _describe_file(path, inside.as_posix())
            parts.append(part)
            length += len(part)
            if length > MAX_DESCRIPTION_LENGTH:
                raise SandboxError(f"'{folder}' has too much in it; use a small folder")
    except OSError as error:
        raise SandboxError(f"could not read '{folder}': {error}") from error
    if not parts:
        raise SandboxError(f"'{folder}' has no files in it")
    return "\n\n".join(parts)


def _check_links(folder: Path) -> None:
    """Refuse links that lead out of the folder, or nowhere.

    Copying and reading follow links, so a link to a file elsewhere would
    pull its contents into the copy, and into what is sent to a model, even
    though only the folder was chosen. A link to another file in the same
    folder is fine.
    """
    root = folder.resolve()
    try:
        paths = sorted(folder.rglob("*"))
    except OSError as error:
        raise SandboxError(f"could not read '{folder}': {error}") from error
    for path in paths:
        if not path.is_symlink():
            continue
        name = path.relative_to(folder).as_posix()
        target = path.resolve()
        if not target.exists():
            raise SandboxError(f"'{name}' in '{folder}' is a broken link")
        if not target.is_relative_to(root):
            raise SandboxError(
                f"'{name}' in '{folder}' links outside the folder; "
                "replace it with a copy of the file, or choose a folder that holds it"
            )


def _describe_file(path: Path, name: str) -> str:
    size = path.stat().st_size
    if size > MAX_DESCRIPTION_LENGTH:
        return f"File {name} ({size} bytes, contents not shown)"
    try:
        return f"File {name}:\n{path.read_text(encoding='utf-8')}"
    except UnicodeDecodeError:
        return f"File {name} ({size} bytes, not text)"
