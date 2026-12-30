"""Find the API key a model needs, or ask for one and remember it."""

import getpass
import os
import sys
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path

from dotenv import dotenv_values

from breakmcp.env_file import EnvFileError, load_env_file
from breakmcp.model_choice import choose_model, saved_model
from breakmcp.models import ModelError

SAVED_KEYS = Path.home() / ".breakmcp" / "keys.env"


@dataclass(frozen=True)
class Provider:
    name: str
    variable: str
    model: str
    prefixes: tuple[str, ...]
    page: str


# Anthropic comes first, since its keys also start with OpenAI's prefix.
PROVIDERS = (
    Provider(
        "Claude",
        "ANTHROPIC_API_KEY",
        "claude-haiku-5-5",
        ("sk-ant-",),
        "https://platform.claude.com/settings/keys",
    ),
    Provider(
        "OpenAI",
        "OPENAI_API_KEY",
        "gpt-6-luna",
        ("sk-",),
        "https://platform.openai.com/api-keys",
    ),
    Provider(
        "Gemini",
        "GEMINI_API_KEY",
        "gemini-3.5-flash-lite",
        ("AIza", "AQ."),
        "https://aistudio.google.com/apikey",
    ),
)
CLAUDE, OPENAI, GEMINI = PROVIDERS


class DefaultModel(str):
    """The model used when the user didn't choose one."""


def provider_for(model: str) -> Provider:
    if model.startswith("claude-"):
        return CLAUDE
    return GEMINI if model.startswith("gemini-") else OPENAI


def load_keys(model: str) -> str:
    """Make the key for `model` available, asking a person at a terminal if needed.

    Returns the model to use. If the user didn't choose one with --model, that's the
    one they picked when they saved their key.
    """
    load_env_file()
    for name, value in _saved().items():
        os.environ.setdefault(name, value)
    chosen = not isinstance(model, DefaultModel)
    remembered = None if chosen else saved_model(_model_file())
    if remembered and os.environ.get(provider_for(remembered).variable):
        print(f"Using {remembered}. Add --model to try another one.")
        _say_if_claude_extra_is_missing(remembered)
        return remembered
    wanted = provider_for(model)
    if os.environ.get(wanted.variable):
        _say_if_claude_extra_is_missing(model)
        return model
    if not chosen:
        for other in (GEMINI, CLAUDE):
            if os.environ.get(other.variable):
                return _switch(other)
    if not _can_ask():
        return model  # The model then says which key is missing.
    print("BreakMCP needs an API key to talk to an AI model.")
    provider = _ask_and_save(wanted if chosen else None)
    if chosen:
        _say_if_claude_extra_is_missing(model)
        return model
    picked = choose_model(provider.name, provider.model, _model_file())
    _say_if_claude_extra_is_missing(picked)
    return picked


def login() -> int:
    """Save a key, replacing one saved before, and pick a model."""
    provider = _ask_and_save(None)
    picked = choose_model(provider.name, provider.model, _model_file())
    _say_if_claude_extra_is_missing(picked)
    return 0


def _model_file() -> Path:
    return SAVED_KEYS.with_name("model")


def _switch(provider: Provider) -> str:
    print(f"Using {provider.name}'s {provider.model}, since that's the key you have.")
    _say_if_claude_extra_is_missing(provider.model)
    return provider.model


def _say_if_claude_extra_is_missing(model: str) -> None:
    """Warn before a Claude run if the optional library isn't installed."""
    if provider_for(model) is CLAUDE and find_spec("anthropic") is None:
        print(
            "Claude models need an extra. Install it with: "
            'pipx install "breakmcp[claude]"'
        )


def _can_ask() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ask_and_save(provider: Provider | None) -> Provider:
    choices = (provider,) if provider else (OPENAI, GEMINI, CLAUDE)
    print("Get one here:")
    for choice in choices:
        print(f"  {choice.name:<7} {choice.page}")
    label = f"{provider.name} API key" if provider else "API key"
    try:
        key = getpass.getpass(f"Paste your {label} (it stays hidden): ").strip()
    except EOFError:
        key = ""
    if not key:
        raise ModelError("no API key was given")
    if any(char.isspace() or char in "'\"#\\" for char in key):
        raise ModelError("that doesn't look like an API key")
    found = next((p for p in PROVIDERS if key.startswith(p.prefixes)), None)
    if provider and found and found is not provider:
        raise ModelError(f"that looks like a {found.name} key, not {provider.name}'s")
    provider = provider or found or _ask_provider()
    _save(provider.variable, key)
    os.environ[provider.variable] = key
    print(f"Saved your {provider.name} key in {SAVED_KEYS}")
    print("To change it later, run: breakmcp login\n")
    return provider


def _ask_provider() -> Provider:
    choices = {"1": OPENAI, "2": GEMINI, "3": CLAUDE}
    menu = "  ".join(f"{number} {p.name}" for number, p in choices.items())
    try:
        answer = input(f"Which company is this key from? {menu}: ").strip()
    except EOFError:
        answer = ""
    if answer not in choices:
        raise ModelError("no company was chosen for the API key")
    return choices[answer]


def _saved() -> dict[str, str]:
    if not SAVED_KEYS.is_file():
        return {}
    try:
        values = dotenv_values(SAVED_KEYS, interpolate=False)
    except (OSError, UnicodeDecodeError) as error:
        raise EnvFileError(f"could not read '{SAVED_KEYS}': {error}") from error
    known = {provider.variable for provider in PROVIDERS}
    return {name: value for name, value in values.items() if name in known and value}


def _save(name: str, key: str) -> None:
    keys = {**_saved(), name: key}
    text = "".join(f"{variable}='{value}'\n" for variable, value in keys.items())
    try:
        SAVED_KEYS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Only this user may read it.
        handle = os.open(SAVED_KEYS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(text)
    except OSError as error:
        raise EnvFileError(
            f"could not save '{SAVED_KEYS}': {error.strerror}"
        ) from error
