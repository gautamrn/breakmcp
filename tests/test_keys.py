import os

import pytest

from breakmcp import keys
from breakmcp.cli import main
from breakmcp.model_choice import models_of
from breakmcp.models import ModelError
from breakmcp.options import build_parser

DEFAULT = keys.DefaultModel("gpt-6-luna")


@pytest.fixture(autouse=True)
def no_keys(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(os, "environ", dict(os.environ))
    for provider in keys.PROVIDERS:
        os.environ.pop(provider.variable, None)


def typing(monkeypatch, key):
    monkeypatch.setattr(keys, "_can_ask", lambda: True)
    monkeypatch.setattr(keys.getpass, "getpass", lambda _: key)
    monkeypatch.setattr("builtins.input", lambda _: "")


def test_only_a_model_nobody_chose_is_the_default():
    parser = build_parser()
    url = "https://example.com/mcp"

    assert isinstance(parser.parse_args(["test", url]).model, keys.DefaultModel)
    chosen = parser.parse_args(["test", "--model", "gpt-6-luna", url]).model
    assert not isinstance(chosen, keys.DefaultModel)


def test_a_pasted_key_is_saved_and_used_next_time(monkeypatch, capsys):
    typing(monkeypatch, "sk-test")

    assert keys.load_keys(DEFAULT) == "gpt-6-luna"
    assert os.environ["OPENAI_API_KEY"] == "sk-test"
    assert "sk-test" not in capsys.readouterr().out

    del os.environ["OPENAI_API_KEY"]
    monkeypatch.setattr(keys, "_can_ask", lambda: False)
    assert keys.load_keys(DEFAULT) == "gpt-6-luna"
    assert os.environ["OPENAI_API_KEY"] == "sk-test"


@pytest.mark.parametrize(
    ("key", "model"),
    [("AQ.test", "gemini-3.5-flash-lite"), ("sk-ant-test", "claude-haiku-5-5")],
)
def test_a_key_from_another_company_picks_its_model(monkeypatch, key, model):
    typing(monkeypatch, key)

    assert keys.load_keys(DEFAULT) == model
    assert keys.load_keys(DEFAULT) == model


def test_the_user_picks_a_model_that_is_remembered(monkeypatch, capsys):
    typing(monkeypatch, "AQ.test")
    answers = iter(["99", "2"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    second = models_of("Gemini", "gemini-3.5-flash-lite")[1]

    assert keys.load_keys(DEFAULT) == second
    shown = capsys.readouterr().out
    assert "gemini-3.6-flash" in shown
    assert "gpt-6-luna" not in shown

    monkeypatch.setattr(keys, "_can_ask", lambda: False)
    os.environ["OPENAI_API_KEY"] = "sk-other"
    assert keys.load_keys(DEFAULT) == second
    assert keys.load_keys("gpt-6-luna") == "gpt-6-luna"


def test_a_chosen_model_is_never_switched(monkeypatch):
    os.environ["GEMINI_API_KEY"] = "AQ.test"
    assert keys.load_keys("gpt-6-luna") == "gpt-6-luna"

    typing(monkeypatch, "AQ.other")
    with pytest.raises(ModelError, match="looks like a Gemini key"):
        keys.load_keys("gpt-6-luna")


def test_an_unknown_kind_of_key_asks_for_its_company(monkeypatch):
    typing(monkeypatch, "mystery")
    answers = iter(["2", ""])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    assert keys.load_keys(DEFAULT) == "gemini-3.5-flash-lite"


def test_an_empty_answer_is_an_error(monkeypatch):
    typing(monkeypatch, "")

    with pytest.raises(ModelError, match="no API key"):
        keys.load_keys(DEFAULT)


def test_a_claude_key_says_when_the_extra_is_missing(monkeypatch, capsys):
    typing(monkeypatch, "sk-ant-test")
    monkeypatch.setattr(keys, "find_spec", lambda _: None)

    assert keys.load_keys(DEFAULT) == "claude-haiku-5-5"
    assert 'pipx install "breakmcp[claude]"' in capsys.readouterr().out


def test_login_replaces_a_saved_key(monkeypatch):
    typing(monkeypatch, "sk-old")
    assert main(["login"]) == 0
    typing(monkeypatch, "sk-new")
    assert main(["login"]) == 0

    assert keys._saved() == {"OPENAI_API_KEY": "sk-new"}
