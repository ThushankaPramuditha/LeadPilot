"""Pricing, cost entries and the retry policy of the LLM layer."""

from decimal import Decimal

import httpx2
import openai
import pytest

from app.agents.llm.costs import TokenUsage, entries_for_call, price_for, token_cost
from app.agents.llm.retry import MAX_DELAY_S, backoff_delay, is_retryable, with_retries
from app.models.enums import CostKind

# ---------------------------------------------------------------- pricing


@pytest.mark.parametrize(
    ("model", "family_input"),
    [
        ("gpt-5", "1.25"),
        ("gpt-5-2025-08-07", "1.25"),
        ("gpt-5-mini", "0.25"),
        ("gpt-5-mini-2025-08-07", "0.25"),
        ("gpt-4.1-mini", "0.40"),
    ],
)
def test_price_for_matches_longest_family(model: str, family_input: str) -> None:
    price = price_for(model)
    assert price is not None and price.input == Decimal(family_input)


def test_unknown_model_costs_zero() -> None:
    assert price_for("gpt-5x") is None
    assert token_cost("mystery-model", TokenUsage(1000, 0, 1000)) == Decimal(0)


def test_cached_tokens_are_billed_at_cached_rate() -> None:
    all_fresh = token_cost("gpt-5", TokenUsage(1_000_000, 0, 0))
    all_cached = token_cost("gpt-5", TokenUsage(1_000_000, 1_000_000, 0))
    assert (all_fresh, all_cached) == (Decimal("1.25"), Decimal("0.125"))


def test_entries_skip_empty_parts() -> None:
    assert entries_for_call("gpt-5", None, 0) == []
    [search] = entries_for_call("gpt-5", TokenUsage(0, 0, 0), 3)
    assert (search.kind, search.quantity, search.cost_usd) == (
        CostKind.WEB_SEARCH,
        3,
        Decimal("0.03"),
    )


# ---------------------------------------------------------------- retry policy


def _status_error(cls: type[openai.APIStatusError], status: int, **body: str) -> Exception:
    request = httpx2.Request("POST", "https://openai.test/v1/responses")
    response = httpx2.Response(status, request=request, headers={"retry-after": "2"})
    return cls("err", response=response, body=body or None)


def test_retryable_classification() -> None:
    request = httpx2.Request("POST", "https://openai.test/v1/responses")
    assert is_retryable(_status_error(openai.RateLimitError, 429))
    assert is_retryable(_status_error(openai.InternalServerError, 500))
    assert is_retryable(openai.APITimeoutError(request=request))
    assert is_retryable(openai.APIConnectionError(request=request))
    assert not is_retryable(_status_error(openai.BadRequestError, 400))
    assert not is_retryable(_status_error(openai.AuthenticationError, 401))
    assert not is_retryable(ValueError("x"))


def test_backoff_honours_retry_after_and_caps() -> None:
    assert backoff_delay(1, _status_error(openai.RateLimitError, 429)) == 2.0
    for attempt in range(1, 12):
        assert 0 <= backoff_delay(attempt) <= MAX_DELAY_S


async def test_with_retries_gives_up_after_max_attempts() -> None:
    calls, sleeps = 0, []

    async def always_500() -> None:
        nonlocal calls
        calls += 1
        raise _status_error(openai.InternalServerError, 500)

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    with pytest.raises(openai.InternalServerError):
        await with_retries(always_500, attempts=3, sleep=fake_sleep)
    assert calls == 3 and len(sleeps) == 2


async def test_with_retries_returns_first_success() -> None:
    attempts = iter([openai.APIConnectionError(request=httpx2.Request("GET", "https://x")), None])

    async def flaky() -> str:
        if (exc := next(attempts)) is not None:
            raise exc
        return "ok"

    async def no_sleep(_: float) -> None:
        return None

    assert await with_retries(flaky, sleep=no_sleep) == "ok"


def test_gpt_5_4_prices() -> None:
    # 1M fresh input + 1M output, per OpenAI's pricing page
    assert token_cost("gpt-5.4-2026-03-05", TokenUsage(1_000_000, 0, 1_000_000)) == Decimal("17.5")
    assert token_cost("gpt-5.4-mini-2026-03-17", TokenUsage(1_000_000, 0, 1_000_000)) == Decimal(
        "5.25"
    )
