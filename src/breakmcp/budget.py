"""Keep what a command spends within a limit, in dollars."""

from collections.abc import Sequence

from breakmcp.models import Model, Reply, ToolResult
from breakmcp.prices import PRICES

# Rough on purpose. English has about 4 characters per token, and JSON has fewer.
CHARACTERS_PER_TOKEN = 3
TOKENS_PER_IMAGE = 1500


class BudgetError(Exception):
    """The spending limit was reached, or can't be enforced."""


def count_tokens(message: str | Sequence[ToolResult]) -> int:
    """Estimate how much of a model's input a message takes up."""
    if isinstance(message, str):
        return len(message) // CHARACTERS_PER_TOKEN + 1
    return sum(
        count_tokens(result.text) + TOKENS_PER_IMAGE * len(result.images)
        for result in message
    )


class Budget:
    """Stops all runs together before they spend more than the limit."""

    def __init__(self, limit: float, model: str) -> None:
        if model not in PRICES and limit != float("inf"):
            raise BudgetError(
                f"the price of '{model}' is unknown, so spending can't be limited; "
                "add --max-cost inf to run without a limit"
            )
        self.limit = limit
        self.model = model
        self.spent = 0.0
        self.priced = model in PRICES

    def check(self, new_tokens: int = 0, seen_tokens: int = 0) -> None:
        """Raise BudgetError if the limit is spent, or the next request would pass it.

        `seen_tokens` were in the last request too, so they cost less.
        """
        if self.spent >= self.limit:
            raise BudgetError(
                f"stopped at the spending limit of ${self.limit:g}; "
                "raise it with --max-cost"
            )
        cost = self._estimate(new_tokens, seen_tokens)
        if self.spent + cost > self.limit:
            raise BudgetError(
                f"stopped at the spending limit of ${self.limit:g}: the next request "
                f"would cost about ${cost:.4f} (${self.spent:.4f} is spent already); "
                "raise it with --max-cost"
            )

    def guard(self, model: Model, opening: str = "") -> Model:
        """Check the limit before each request in a conversation.

        `opening` is what the model gets along with the first message, such as the
        tools. A tool can return any amount of text, so its size has to be checked
        before it's sent. Only the reply's cost isn't known until it's there.
        """
        seen = 0

        async def send(message: str | Sequence[ToolResult]) -> Reply:
            nonlocal seen
            new = count_tokens(message) + (0 if seen else count_tokens(opening))
            self.check(new, seen)
            reply = await model(message)
            self.spent += reply.usage.cost or 0
            seen = reply.usage.input_tokens + reply.usage.output_tokens
            return reply

        return send

    def _estimate(self, new_tokens: int, seen_tokens: int) -> float:
        if not self.priced:
            return 0.0
        price = PRICES[self.model]
        dollars = new_tokens * max(price.new, price.saved) + seen_tokens * price.cached
        if new_tokens + seen_tokens > price.long_over:
            dollars *= price.long_input
        return dollars / 1_000_000
