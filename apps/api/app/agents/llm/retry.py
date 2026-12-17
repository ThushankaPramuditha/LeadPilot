"""Which OpenAI errors are retried (§7). The backoff itself is ``core.retry``.

Retried: rate limits (429), server errors (5xx), connection failures and timeouts.
Not retried: anything else (bad request, auth, refusals), and a 429 caused by an
exhausted quota, which waiting will not fix.

The SDK's own retries are turned off (``max_retries=0``) so this is the only policy.
"""

import asyncio
from collections.abc import Awaitable, Callable

import openai

from app.core import retry as core_retry
from app.core.retry import MAX_ATTEMPTS, MAX_DELAY_S, Sleep, parse_retry_after

__all__ = ["MAX_ATTEMPTS", "MAX_DELAY_S", "backoff_delay", "is_retryable", "with_retries"]


def is_retryable(exc: BaseException) -> bool:
    if isinstance(exc, openai.APIConnectionError):  # includes APITimeoutError
        return True
    if isinstance(exc, openai.RateLimitError):
        return getattr(exc, "code", None) != "insufficient_quota"
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code >= 500
    return False


def _retry_after(exc: BaseException) -> float | None:
    if not isinstance(exc, openai.APIStatusError):
        return None
    return parse_retry_after(exc.response.headers.get("retry-after"))


def backoff_delay(attempt: int, exc: BaseException | None = None) -> float:
    return core_retry.backoff_delay(attempt, _retry_after(exc) if exc else None)


async def with_retries[R](
    fn: Callable[[], Awaitable[R]],
    *,
    attempts: int = MAX_ATTEMPTS,
    sleep: Sleep | None = None,
    label: str = "openai call",
) -> R:
    return await core_retry.retry_async(
        fn,
        should_retry=is_retryable,
        retry_after=_retry_after,
        attempts=attempts,
        sleep=sleep or asyncio.sleep,
        label=label,
    )
