"""What an OpenAI call cost, and where to send it (ADM-02).

The LLM layer turns each response's usage into ``CostEntry`` rows and hands them to a
``CostTracker``. Agents stay free of database code: the calling task passes a
tracker (``services.costs.DbCostTracker`` in production, ``MemoryCostTracker`` in
tests), and the tracker decides where the rows go.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Protocol

from app.models.enums import CostKind

log = logging.getLogger(__name__)

_MILLION = Decimal(1_000_000)


@dataclass(frozen=True)
class ModelPrice:
    """USD per million tokens."""

    input: Decimal
    cached_input: Decimal
    output: Decimal


def _price(input_: str, cached: str, output: str) -> ModelPrice:
    return ModelPrice(Decimal(input_), Decimal(cached), Decimal(output))


# OpenAI Standard-tier list prices, from https://developers.openai.com/api/docs/pricing
# (gpt-5.4 family checked 2026-12-17). Prices change: an unknown model is recorded
# at $0 with a warning. gpt-5.4 prompts over 272K input tokens cost more; ours are
# far smaller, so the short-context price is used.
# Keys are model-name prefixes; the longest match wins, so dated snapshots
# ("gpt-5.4-mini-2026-03-17") resolve to their family.
PRICES: dict[str, ModelPrice] = {
    "gpt-5.4": _price("2.50", "0.25", "15.00"),
    "gpt-5.4-mini": _price("0.75", "0.075", "4.50"),
    "gpt-5.4-nano": _price("0.20", "0.02", "1.25"),
    "gpt-5": _price("1.25", "0.125", "10.00"),
    "gpt-5-mini": _price("0.25", "0.025", "2.00"),
    "gpt-5-nano": _price("0.05", "0.005", "0.40"),
    "gpt-4.1": _price("2.00", "0.50", "8.00"),
    "gpt-4.1-mini": _price("0.40", "0.10", "1.60"),
    "gpt-4o": _price("2.50", "1.25", "10.00"),
    "gpt-4o-mini": _price("0.15", "0.075", "0.60"),
}
# "$10.00 / 1k calls"; the search content tokens are billed as normal input tokens.
WEB_SEARCH_USD_PER_CALL = Decimal("0.01")
# Batch API requests are billed at half the Standard token price.
BATCH_DISCOUNT = Decimal("0.5")

_warned_models: set[str] = set()


def price_for(model: str) -> ModelPrice | None:
    for prefix in sorted(PRICES, key=len, reverse=True):
        if model == prefix or model.startswith(prefix + "-"):
            return PRICES[prefix]
    return None


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    cached_input_tokens: int
    output_tokens: int  # includes reasoning tokens

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class CostEntry:
    kind: CostKind
    quantity: int
    cost_usd: Decimal
    model: str | None = None
    call: str | None = None  # which agent call: research_web, write_messages, qa_review...
    input_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None


def token_cost(model: str, usage: TokenUsage) -> Decimal:
    price = price_for(model)
    if price is None:
        if model not in _warned_models:
            _warned_models.add(model)
            log.warning("No price for model %r; recording its token cost as $0", model)
        return Decimal(0)
    uncached = max(usage.input_tokens - usage.cached_input_tokens, 0)
    total = (
        uncached * price.input
        + usage.cached_input_tokens * price.cached_input
        + usage.output_tokens * price.output
    ) / _MILLION
    return total.quantize(Decimal("0.000001"))


def entries_for_call(
    model: str,
    usage: TokenUsage | None,
    web_searches: int,
    *,
    call: str | None = None,
    batch: bool = False,
) -> list[CostEntry]:
    entries: list[CostEntry] = []
    if usage is not None and usage.total > 0:
        cost = token_cost(model, usage)
        if batch:
            cost = (cost * BATCH_DISCOUNT).quantize(Decimal("0.000001"))
        entries.append(
            CostEntry(
                CostKind.LLM_TOKENS,
                usage.total,
                cost,
                model,
                call=call,
                input_tokens=usage.input_tokens,
                cached_tokens=usage.cached_input_tokens,
                output_tokens=usage.output_tokens,
            )
        )
    if web_searches > 0:
        entries.append(
            CostEntry(
                CostKind.WEB_SEARCH,
                web_searches,
                web_searches * WEB_SEARCH_USD_PER_CALL,
                model,
                call=call,
            )
        )
    return entries


class CostTracker(Protocol):
    """Receives the cost of every OpenAI call. Must not raise on normal operation."""

    async def record(self, entries: Sequence[CostEntry]) -> None: ...


@dataclass
class MemoryCostTracker:
    """Collects entries in memory. For tests and for callers that persist in bulk."""

    entries: list[CostEntry] = field(default_factory=list)

    async def record(self, entries: Sequence[CostEntry]) -> None:
        self.entries.extend(entries)

    @property
    def total_usd(self) -> Decimal:
        return sum((e.cost_usd for e in self.entries), Decimal(0))
