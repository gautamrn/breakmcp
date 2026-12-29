"""Read keys from a .env file, however the user's editor or shell saved it."""

import os
from codecs import BOM_UTF16_BE, BOM_UTF16_LE
from io import StringIO
from pathlib import Path

from dotenv import dotenv_values

ENV_FILE = Path(".env")


class EnvFileError(Exception):
    """The .env file could not be read."""


def read_env_file() -> dict[str, str]:
    """Read the variables in .env. Returns none if there is no such file."""
    # Some people name a virtual environment's folder .env.
    if not ENV_FILE.is_file():
        return {}
    try:
        data = ENV_FILE.read_bytes()
        # Windows PowerShell saves text as UTF-16, as in: echo "KEY=value" > .env
        is_utf16 = data.startswith((BOM_UTF16_LE, BOM_UTF16_BE))
        text = data.decode("utf-16" if is_utf16 else "utf-8-sig")
    except OSError as error:
        raise EnvFileError(f"could not read '{ENV_FILE}': {error.strerror}") from error
    except UnicodeDecodeError:
        text = "\0"
    # Adding UTF-16 to the end of a UTF-8 file leaves these behind.
    if "\0" in text:
        raise EnvFileError(f"'{ENV_FILE}' isn't plain text; save it again as UTF-8")
    values = dotenv_values(stream=StringIO(text))
    return {name: value for name, value in values.items() if value is not None}


def load_env_file() -> None:
    """Add the variables in .env to the environment, without replacing any."""
    for name, value in read_env_file().items():
        os.environ.setdefault(name, value)
