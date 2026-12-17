"""Celery task entry points — thin wrappers, idempotent, acks_late (§12).

Tasks are sync functions that run a service coroutine on one event loop per worker
process (``run``): the database engine and HTTP clients are bound to the loop that
created them, so a fresh ``asyncio.run`` per task would break pooled connections.
"""

import asyncio
from collections.abc import Coroutine
from typing import Any

_loop: asyncio.AbstractEventLoop | None = None


def run[T](coro: Coroutine[Any, Any, T]) -> T:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop.run_until_complete(coro)
