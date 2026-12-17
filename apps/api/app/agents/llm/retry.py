"""Exponential backoff with full jitter for transient OpenAI errors (§7).

Retried: rate limits (429), server errors (5xx), connection failures and timeouts.
Not retried: anything else (bad request, auth, refusals), and a 429 caused by an
exhausted quota, which waiting will not fix.

The SDK's own retries are turned off (``max_retries=0``) so this is the only policy.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

import openai

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BASE_DELAY_S = 1.0
MAX_DELAY_S = 30.0

Sleep = Callable[[float], Awaitable[None]]


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, openai.APIConnectionError):  # includes APITimeoutError
        return True
    if isinstance(exc, openai.RateLimitError):
        return getattr(exc, "code", None) != "insufficient_quota"
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code >= 500
    return False


def _retry_after(exc: BaseException) -> float | None:
    """Seconds the server asked us to wait, if it said."""
    if not isinstance(exc, openai.APIStatusError):
        return None
    value = exc.response.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def backoff_delay(attempt: int, exc: BaseException | None = None) -> float:
    """Delay before retry number ``attempt`` (1-based)."""
    if exc is not None and (asked := _retry_after(exc)) is not None:
        return min(max(asked, 0.0), MAX_DELAY_S)
    return random.uniform(0, min(MAX_DELAY_S, BASE_DELAY_S * 2 ** (attempt - 1)))


async def with_retries[R](
    fn: Callable[[], Awaitable[R]],
    *,
    attempts: int = MAX_ATTEMPTS,
    sleep: Sleep = asyncio.sleep,
    label: str = "openai call",
) -> R:
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except Exception as exc:
            if attempt == attempts or not is_retryable(exc):
                raise
            delay = backoff_delay(attempt, exc)
            log.warning(
                "%s failed (%s), retry %d/%d in %.1fs",
                label,
                type(exc).__name__,
                attempt,
                attempts - 1,
                delay,
            )
            await sleep(delay)
    raise AssertionError("unreachable")
