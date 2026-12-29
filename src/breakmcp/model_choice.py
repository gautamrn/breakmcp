"""Let the user pick one of a company's models, and remember it."""

from pathlib import Path

from breakmcp.env_file import EnvFileError
from breakmcp.models import ModelError
from breakmcp.prices import PRICES

PREFIXES = {"Claude": "claude-", "Gemini": "gemini-", "OpenAI": "gpt-"}


def models_of(company: str, default: str) -> list[str]:
    """The models whose prices BreakMCP knows, with the default first."""
    others = [
        name
        for name in PRICES
        if name.startswith(PREFIXES[company]) and name != default
    ]
    return [default, *others]


def choose_model(company: str, default: str, saved: Path) -> str:
    """List a company's models, and save the one the user picks."""
    models = models_of(company, default)
    print(f"Which {company} model should BreakMCP use?")
    print("Prices are in dollars per million tokens, input / output.")
    width = max(map(len, models))
    for number, name in enumerate(models, start=1):
        price = PRICES[name]
        note = "  (default)" if number == 1 else ""
        cost = f"${price.new:.2f} / ${price.output:.2f}"
        print(f"  {number:>2}  {name:<{width}}  {cost}{note}")
    while True:
        try:
            answer = input("Pick a number, or press Enter for 1: ").strip() or "1"
        except EOFError:
            raise ModelError("no model was chosen") from None
        if answer.isdecimal() and 1 <= int(answer) <= len(models):
            break
        print(f"Type a number from 1 to {len(models)}.")
    model = models[int(answer) - 1]
    try:
        saved.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        saved.write_text(model, encoding="utf-8")
    except OSError as error:
        raise EnvFileError(f"could not save '{saved}': {error.strerror}") from error
    print(f"Using {model}. Add --model to try another one.\n")
    return model


def saved_model(saved: Path) -> str | None:
    try:
        model = saved.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return model if model in PRICES else None
