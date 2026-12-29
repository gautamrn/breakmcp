"""What each model costs, in dollars."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    """Dollars per million tokens. `saved` is for input that is put in the cache."""

    new: float
    cached: float
    saved: float
    output: float
    # A request with more input than this costs this many times as much.
    long_over: float = float("inf")
    long_input: float = 1
    long_output: float = 1


_OPENAI_LONG = (272_000, 2, 1.5)
PRICES = {
    # From https://developers.openai.com/api/docs/pricing on 2026-12-24.
    "gpt-6-luna": Price(0.10, 0.01, 0.125, 0.50, *_OPENAI_LONG),
    "gpt-6.1-terra": Price(1.00, 0.05, 1.25, 5.00, *_OPENAI_LONG),
    "gpt-6.2-sol": Price(2.00, 0.10, 2.50, 10.00, *_OPENAI_LONG),
    "gpt-6.3-astra": Price(8.00, 0.40, 10.00, 40.00, *_OPENAI_LONG),
    # From https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-29.
    "claude-haiku-5-5": Price(0.10, 0.01, 0.125, 0.50, 100_000, 5, 5),
    "claude-sonnet-4-6": Price(3.00, 0.30, 3.75, 15.00),
    "claude-sonnet-5": Price(2.00, 0.20, 2.50, 10.00),
    "claude-sonnet-5-5": Price(2.00, 0.10, 2.50, 10.00),
    "claude-sonnet-5-6": Price(2.00, 0.10, 2.50, 10.00),
    "claude-opus-4-6": Price(5.00, 0.50, 6.25, 25.00),
    "claude-opus-4-7": Price(5.00, 0.50, 6.25, 25.00),
    "claude-opus-4-8": Price(5.00, 0.50, 6.25, 25.00),
    "claude-opus-5": Price(5.00, 0.50, 6.25, 25.00),
    "claude-opus-5-5": Price(4.00, 0.20, 5.00, 20.00),
    "claude-opus-5-6": Price(4.00, 0.20, 5.00, 20.00),
    "claude-fable-5": Price(10.00, 1.00, 12.50, 50.00),
    "claude-fable-5-1": Price(10.00, 0.25, 12.50, 50.00),
    "claude-fable-5-2": Price(8.00, 0.20, 10.00, 40.00),
}


def cost_of(
    model: str, total: int, cached: int, saved: int, output: int
) -> float | None:
    """Price one request. `total` is all its input, with the cached and saved tokens."""
    if model not in PRICES:
        return None
    price = PRICES[model]
    new = total - cached - saved
    dollars = new * price.new + cached * price.cached + saved * price.saved
    is_long = total > price.long_over
    dollars *= price.long_input if is_long else 1
    dollars += output * price.output * (price.long_output if is_long else 1)
    return dollars / 1_000_000
