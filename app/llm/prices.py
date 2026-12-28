"""What the tokens of an answer cost, in US dollars."""

from typing import Annotated

from pydantic import BaseModel, Field

from app.llm.provider import Usage

Dollars = Annotated[float, Field(ge=0, le=10_000, allow_inf_nan=False)]


class Price(BaseModel):
    """US dollars per million tokens. Without a price of its own, cache is billed as input."""

    input: Dollars
    output: Dollars
    cache_read: Dollars | None = None
    cache_write: Dollars | None = None

    def cost(self, usage: Usage) -> float:
        """Return the price of one answer in US dollars."""
        read = self.input if self.cache_read is None else self.cache_read
        write = self.input if self.cache_write is None else self.cache_write
        dollars = (
            usage.input * self.input
            + usage.cache_read * read
            + usage.cache_write * write
            + usage.output * self.output
        )
        return dollars / 1_000_000


# Official standard prices, read on PRICES_DATE from
#   https://platform.claude.com/docs/en/about-claude/pricing (cache write: 5 minutes;
#   Haiku 5.5: up to 100,000 input tokens, so a zone with more than about 25 large photos costs more
#   than we show)
#   https://developers.openai.com/api/docs/pricing (up to 272,000 input tokens, cache write: 30 min)
#   https://aistudio.google.com/docs/pricing (cache writes on Gemini 4 cost 1.25x of the input from
#   2027-01-12 on)
# The older Claude models are those that may answer after a refusal, see fallbacks in claude.py.
PRICES_DATE = "27.12.2026"
KNOWN_PRICES = {
    model: Price(input=price[0], output=price[1], cache_read=price[2], cache_write=price[3])
    for model, price in {
        "claude-opus-5-6": (4, 20, 0.2, 5),
        "claude-opus-5-5": (4, 20, 0.2, 5),
        "claude-opus-5": (5, 25, 0.5, 6.25),
        "claude-opus-4-8": (5, 25, 0.5, 6.25),
        "claude-sonnet-5-6": (2, 10, 0.1, 2.5),
        "claude-sonnet-5-5": (2, 10, 0.1, 2.5),
        "claude-sonnet-5": (2, 10, 0.2, 2.5),
        "claude-haiku-5-5": (0.1, 0.5, 0.01, 0.125),
        "gpt-6.3-astra": (8, 40, 0.4, 10),
        "gpt-6.2-sol": (2, 10, 0.1, 2.5),
        "gemini-helium": (1.5, 7.5, 0.075, None),
        "gemini-4-carbon": (4, 20, 0.2, None),
    }.items()
}


def find_price(model: str, own: dict[str, Price]) -> Price | None:
    """Return the price that the admin has set, or else the official one, if it is known."""
    return own.get(model) or KNOWN_PRICES.get(model)
