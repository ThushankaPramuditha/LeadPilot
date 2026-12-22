"""Fake Apollo adapter (LeadSource): serves ``state.people`` as one search result list."""

from collections.abc import Collection

from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.http import ProviderAuthError, ProviderUnavailable
from tests.fakes.providers import FakeProviderState


class FakeApollo:
    name = "apollo"

    def __init__(self, api_key: str, state: FakeProviderState) -> None:
        self.api_key = api_key
        self.state = state

    async def check_credentials(self) -> bool:
        return self.state.check(self.api_key)

    async def search(
        self,
        client: ClientProfile,
        limit: int,
        *,
        start_page: int = 1,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        self.state.calls.append(f"search:{limit}:{start_page}")
        self.state.searched_profiles.append(client)
        if self.state.unavailable:
            raise ProviderUnavailable(self.name, "fake outage")
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        fresh = [p for p in self.state.people if p.source_ref not in exclude_refs]
        leads: list[RawLead] = fresh[:limit]
        return SourcingResult(
            leads=leads,
            credits_used=len(leads),
            next_page=start_page + 1 if len(fresh) > limit else None,
            total_available=len(self.state.people),
        )

    async def people_at(
        self, profile: ClientProfile, domain: str, limit: int, exclude_refs: Collection[str] = ()
    ) -> SourcingResult:
        self.state.calls.append(f"people_at:{domain}:{limit}")
        self.state.searched_profiles.append(profile)
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        at = [
            p
            for p in self.state.people
            if p.company_domain == domain and p.source_ref not in exclude_refs
        ][:limit]
        return SourcingResult(leads=at, credits_used=len(at))

    async def match_linkedin(self, profile_urls: list[str]) -> tuple[list[RawLead], int]:
        self.state.calls.append(f"match_linkedin:{len(profile_urls)}")
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "HTTP 401", 401)
        wanted = set(profile_urls)
        found = [p for p in self.state.people if p.linkedin_url in wanted]
        return found, len(found)
