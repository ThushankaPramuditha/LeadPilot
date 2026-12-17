"""Shared HTTP plumbing for provider adapters: timeouts, retries, error mapping (NFR-04).

Adapters call ``ProviderHTTP.request``; it retries 429 / 5xx / network errors with
backoff (``core.retry``) and maps final failures to:

- ``ProviderAuthError``: 401/403, the key is wrong or revoked.
- ``ProviderUnavailable``: the provider could not be reached or kept failing.
- ``ProviderError``: any other refusal (4xx), with the provider's message.
- ``ProviderOutOfCredits``: raised by adapters whose provider reports an empty account.

Never log API keys, request bodies or response bodies: they may hold lead data.
"""

import logging
import ssl
from functools import lru_cache
from typing import Any

import httpx

from app.core.retry import MAX_ATTEMPTS, Sleep, parse_retry_after, retry_async

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


@lru_cache
def _ssl_context() -> ssl.SSLContext:
    """Building a TLS context is slow (~0.2 s); build it once per process."""
    return httpx.create_ssl_context()


class ProviderError(Exception):
    """The provider refused the request."""

    def __init__(self, provider: str, message: str, status_code: int | None = None) -> None:
        super().__init__(f"{provider}: {message}")
        self.provider = provider
        self.status_code = status_code


class ProviderAuthError(ProviderError):
    """The API key was rejected (wrong, revoked or missing permissions)."""


class ProviderUnavailable(ProviderError):
    """The provider could not be reached or kept failing after retries."""


class ProviderOutOfCredits(ProviderError):
    """The account has no credits left; nothing more can be done until it is topped up."""


class _Retryable(Exception):
    def __init__(self, response: httpx.Response) -> None:
        self.response = response


def _should_retry(exc: BaseException) -> bool:
    return isinstance(exc, _Retryable | httpx.TransportError)


def _retry_after(exc: BaseException) -> float | None:
    if isinstance(exc, _Retryable):
        return parse_retry_after(exc.response.headers.get("retry-after"))
    return None


def _error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    if isinstance(body, dict):
        for key in ("message", "errorMessage", "detail", "error", "title"):
            value = body.get(key)
            if isinstance(value, str) and value:
                return f"HTTP {response.status_code}: {value[:300]}"
    return f"HTTP {response.status_code}"


class ProviderHTTP:
    def __init__(
        self,
        provider: str,
        base_url: str,
        headers: dict[str, str],
        *,
        timeout: httpx.Timeout = DEFAULT_TIMEOUT,
        attempts: int = MAX_ATTEMPTS,
        sleep: Sleep | None = None,
    ) -> None:
        self.provider = provider
        self._base_url = base_url.rstrip("/")
        self._headers = headers
        self._timeout = timeout
        self._attempts = attempts
        self._sleep = sleep

    async def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = f"{self._base_url}{path}"

        async def once() -> httpx.Response:
            async with httpx.AsyncClient(
                timeout=self._timeout, headers=self._headers, verify=_ssl_context()
            ) as client:
                response = await client.request(method, url, **kwargs)
            if response.status_code == 429 or response.status_code >= 500:
                raise _Retryable(response)
            return response

        extra = {"sleep": self._sleep} if self._sleep else {}
        try:
            response = await retry_async(
                once,
                should_retry=_should_retry,
                retry_after=_retry_after,
                attempts=self._attempts,
                label=f"{self.provider} {method} {path}",
                **extra,
            )
        except _Retryable as exc:
            raise ProviderUnavailable(
                self.provider, _error_message(exc.response), exc.response.status_code
            ) from None
        except httpx.TransportError as exc:
            raise ProviderUnavailable(self.provider, f"{type(exc).__name__}") from exc

        if response.status_code in (401, 403):
            raise ProviderAuthError(self.provider, _error_message(response), response.status_code)
        if response.status_code >= 400:
            raise ProviderError(self.provider, _error_message(response), response.status_code)
        return response
