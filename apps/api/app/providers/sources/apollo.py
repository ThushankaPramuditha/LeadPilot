"""Apollo adapter (lead source). Docs: https://docs.apollo.io/ (checked 2026-12-17).

- Base URL ``https://api.apollo.io/api/v1``, header ``x-api-key: <key>``.
- ``GET /auth/health`` -> ``{"healthy": true, "is_logged_in": true}`` when the key works.

People search (``POST /mixed_people/api_search``) is built with sourcing (milestone 5).
"""

from typing import Any

from app.providers.base import ClientProfile, RawLead
from app.providers.http import ProviderAuthError, ProviderHTTP

BASE_URL = "https://api.apollo.io/api/v1"


class ApolloClient:
    name = "apollo"

    def __init__(self, api_key: str, http: ProviderHTTP | None = None) -> None:
        self._http = http or ProviderHTTP(self.name, BASE_URL, {"x-api-key": api_key})

    async def check_credentials(self) -> bool:
        try:
            response = await self._http.request("GET", "/auth/health")
        except ProviderAuthError:
            return False
        data: dict[str, Any] = response.json()
        return data.get("healthy") is True and data.get("is_logged_in") is True

    async def search(self, client: ClientProfile, limit: int) -> list[RawLead]:
        raise NotImplementedError("Apollo search is built in milestone 5")
