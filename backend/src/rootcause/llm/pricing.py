"""What a call costs, and the most that it can cost."""

from dataclasses import dataclass
from decimal import ROUND_UP, Decimal

_MILLION = Decimal(1_000_000)
_PRECISION = Decimal("0.000001")
# Above this size, a request is billed at a higher rate. We never need that much.
MAX_INPUT_TOKENS = 272_000
# Markers around messages, and text that OpenAI adds itself.
_OVERHEAD_TOKENS = 1_000


@dataclass(frozen=True)
class Price:
    """USD per million tokens."""

    input: Decimal
    cached: Decimal
    cache_write: Decimal  # with the default lifetime of 30 minutes
    output: Decimal


def _price(*values: str) -> Price:
    return Price(*map(Decimal, values))


# Standard tier, read on 2026-12-25: https://developers.openai.com/api/docs/pricing
# Projects with data residency pay 10% more, which is not included.
PRICES = {
    "gpt-6-luna": _price("0.10", "0.01", "0.125", "0.50"),
    "gpt-6.1-terra": _price("1.00", "0.05", "1.25", "5.00"),
    "gpt-6.2-sol": _price("2.00", "0.10", "2.50", "10.00"),
    "gpt-6.3-astra": _price("8.00", "0.40", "10.00", "40.00"),
}
# From the model's own page on the same day, because the price list leaves embeddings out:
# https://developers.openai.com/api/docs/models/text-embedding-3-small
EMBEDDING_PRICE = _price("0.02", "0.02", "0.02", "0")


@dataclass(frozen=True)
class Usage:
    input_tokens: int  # includes the cached and the written ones
    cached_tokens: int
    cache_write_tokens: int
    output_tokens: int  # includes the reasoning tokens
    reasoning_tokens: int


def cost(price: Price, usage: Usage) -> Decimal:
    """Rounded up to a millionth of a dollar."""
    plain = usage.input_tokens - usage.cached_tokens - usage.cache_write_tokens
    total = (
        plain * price.input
        + usage.cached_tokens * price.cached
        + usage.cache_write_tokens * price.cache_write
        + usage.output_tokens * price.output
    )
    return (total / _MILLION).quantize(_PRECISION, ROUND_UP)


def highest_cost(price: Price, request_bytes: int, max_output_tokens: int) -> Decimal:
    """An upper bound that needs no tokenizer and no network.

    A token stands for at least one byte, so there are never more tokens than bytes.
    For English text the bound is about four times too high.
    """
    tokens = request_bytes + _OVERHEAD_TOKENS
    if tokens > MAX_INPUT_TOKENS:
        raise ValueError(f"the request is too large: {request_bytes} bytes")
    # Writing to the cache is the most expensive thing that can happen to an input token.
    return cost(price, Usage(tokens, 0, tokens, max_output_tokens, 0))
