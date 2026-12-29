"""Test how BreakMCP copes with what users type and what servers send."""

import os
import sys
from pathlib import Path

import pytest
from mcp import Tool

from breakmcp.clean import clean
from breakmcp.cli import main
from breakmcp.env_file import EnvFileError, load_env_file, read_env_file
from breakmcp.introspect import build_catalog
from breakmcp.option_types import misplaced_options

DEMO = [sys.executable, str(Path(__file__).parent / "servers" / "demo.py")]


@pytest.fixture(autouse=True)
def clean_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_keys_are_read_however_the_file_was_saved(encoding, monkeypatch):
    # PowerShell's `echo ... > .env` saves UTF-16.
    Path(".env").write_text("DEMO_KEY=abc\r\n", encoding=encoding)
    monkeypatch.setenv("DEMO_KEY", "from-shell")

    assert read_env_file() == {"DEMO_KEY": "abc"}
    load_env_file()
    monkeypatch.delenv("DEMO_KEY")
    load_env_file()
    assert os.environ["DEMO_KEY"] == "abc"


@pytest.mark.parametrize("data", [b"A=b\n" + "C=d".encode("utf-16-le"), b"A=\xff\xfa"])
def test_a_garbled_env_file_gets_a_clear_error(data):
    Path(".env").write_bytes(data)

    with pytest.raises(EnvFileError, match="save it again as UTF-8"):
        read_env_file()


def test_a_folder_named_env_is_not_a_file_of_keys():
    Path(".env").mkdir()

    assert read_env_file() == {}


def test_a_limit_after_the_server_command_is_an_error(capsys):
    for limit in (["--max-cost", "1"], ["--max-cost=1"]):
        with pytest.raises(SystemExit):
            main(["list", *DEMO, *limit])
        assert "put --max-cost before the server's command" in capsys.readouterr().err


def test_other_options_after_the_server_command_are_pointed_out():
    # These are often meant for the server, as in: docker run --env KEY
    args = ["run", "-i", "--env", "KEY", "--repeat=3", "--env", "B", "--verbose"]

    assert misplaced_options(args) == ["--env", "--repeat"]


def test_servers_cannot_send_codes_to_the_terminal():
    evil = "\x1b[2J\x1b]0;pwned\x07\x9b31m\u202eok\tyes\r\nno\rgone"

    assert clean(evil) == "[2J]0;pwned31mok\tyes\nnogone"
    [entry] = build_catalog(
        [Tool(name="a\x1b[1m", description=evil, input_schema={"type": "object"})]
    )
    assert "\x1b" not in entry.name + entry.description
