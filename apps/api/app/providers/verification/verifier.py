"""MillionVerifier adapter (EmailVerifier). Docs: https://developer.millionverifier.com/

Checked 2026-12-17 against the docs and the public demo keys (API_KEY_FOR_OK, ...):

- ``GET https://api.millionverifier.com/api/v3/?api=KEY&email=E&timeout=T`` (T: 2-60 s).
  One credit per check. Always HTTP 200; the outcome is in ``result``:
  ``ok`` (1), ``catch_all`` (2), ``unknown`` (3), ``error`` (4), ``disposable`` (5),
  ``invalid`` (6), ``unverified`` (0). On ``error`` the ``error`` field says why:
  "Apikey not found", "Insufficient credits", "Internal error", "IP address blocked".
- ``GET /api/v3/credits?api=KEY``: ``{"credits": N, ...}``; a bad key gives
  ``{"result": "error", "error": "apikey_not_found"}``.
- Occasional Cloudflare 5xx (seen: 520) are retried by ``ProviderHTTP``.

The key travels in the query string (the API's only option), so URLs must never be logged.
"""

import asyncio
from typing import Any

from app.models.enums import EmailStatus
from app.providers.http import (
    ProviderAuthError,
    ProviderError,
    ProviderHTTP,
    ProviderOutOfCredits,
    ProviderUnavailable,
)

BASE_URL = "https://api.millionverifier.com/api/v3"
CHECK_TIMEOUT_S = 20  # MillionVerifier's own default
CONCURRENCY = 8

RESULT_STATUS: dict[str, EmailStatus] = {
    "ok": EmailStatus.VALID,
    "catch_all": EmailStatus.RISKY,  # domain accepts every address: deliverability unknown
    "unknown": EmailStatus.UNKNOWN,
    "unverified": EmailStatus.UNKNOWN,
    "disposable": EmailStatus.INVALID,
    "invalid": EmailStatus.INVALID,
}


def _raise_for_error(message: str) -> None:
    lowered = message.casefold()
    if "apikey" in lowered or "api key" in lowered:
        raise ProviderAuthError("verifier", message)
    if "credit" in lowered:
        raise ProviderOutOfCredits("verifier", message)
    if "internal" in lowered or "blocked" in lowered:
        raise ProviderUnavailable("verifier", message)
    raise ProviderError("verifier", message or "verification failed")


class MillionVerifierClient:
    name = "verifier"

    def __init__(
        self, api_key: str, http: ProviderHTTP | None = None, concurrency: int = CONCURRENCY
    ) -> None:
        self._key = api_key
        self._http = http or ProviderHTTP(self.name, BASE_URL, {})
        self._concurrency = concurrency

    async def check_credentials(self) -> bool:
        data: dict[str, Any] = (
            await self._http.request("GET", "/credits", params={"api": self._key})
        ).json()
        if data.get("result") == "error":
            error = str(data.get("error") or "")
            if "apikey" in error.casefold():
                return False
            raise ProviderError(self.name, error or "credits check failed")
        return "credits" in data

    async def verify_one(self, email: str) -> EmailStatus:
        data: dict[str, Any] = (
            await self._http.request(
                "GET",
                "/",
                params={"api": self._key, "email": email, "timeout": CHECK_TIMEOUT_S},
                # The provider's own timeout plus headroom for the round trip.
            )
        ).json()
        result = str(data.get("result") or "")
        if result == "error":
            _raise_for_error(str(data.get("error") or ""))
        return RESULT_STATUS.get(result, EmailStatus.UNKNOWN)

    async def verify(self, emails: list[str]) -> dict[str, EmailStatus]:
        """Checks run in parallel (bounded). The first account-level error (bad key, no
        credits) is raised; verdicts already obtained are lost to the caller then, so
        callers verify in small batches."""
        semaphore = asyncio.Semaphore(self._concurrency)

        async def one(email: str) -> tuple[str, EmailStatus]:
            async with semaphore:
                return email, await self.verify_one(email)

        unique = list(dict.fromkeys(emails))
        return dict(await asyncio.gather(*(one(e) for e in unique)))
