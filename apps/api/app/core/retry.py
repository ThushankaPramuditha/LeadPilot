"""Retry with exponential backoff and full jitter (NFR-04).

Generic: callers say which errors are worth retrying and whether the server asked
for a specific wait (``Retry-After``). Used by the OpenAI layer and by providers.
"""

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 5
BASE_DELAY_S = 1.0
MAX_DELAY_S = 30.0

Sleep = Callable[[float], Awaitable[None]]


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header (delta-seconds form only)."""
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def backoff_delay(attempt: int, asked: float | None = None) -> float:
    """Delay before retry number ``attempt`` (1-based), capped at ``MAX_DELAY_S``."""
    if asked is not None:
        return min(max(asked, 0.0), MAX_DELAY_S)
    return random.uniform(0, min(MAX_DELAY_S, BASE_DELAY_S * 2 ** (attempt - 1)))


async def retry_async[R](
    fn: Callable[[], Awaitable[R]],
    *,
    should_retry: Callable[[BaseException], bool],
    retry_after: Callable[[BaseException], float | None] = lambda _: None,
    attempts: int = MAX_ATTEMPTS,
    sleep: Sleep = asyncio.sleep,
    label: str = "call",
) -> R:
    for attempt in range(1, attempts + 1):
        try:
            return await fn()
        except Exception as exc:
            if attempt == attempts or not should_retry(exc):
                raise
            delay = backoff_delay(attempt, retry_after(exc))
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
