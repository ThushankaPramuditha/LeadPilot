"""Shared state for fake provider adapters: which keys work, what campaigns exist."""

from dataclasses import dataclass, field

from app.providers.base import ExternalCampaign
from app.providers.http import ProviderUnavailable


@dataclass
class FakeProviderState:
    name: str
    valid_keys: set[str] = field(default_factory=set)
    campaigns: list[ExternalCampaign] = field(default_factory=list)
    unavailable: bool = False
    revoked: bool = False  # saved key later rejected
    calls: list[str] = field(default_factory=list)

    def check(self, api_key: str) -> bool:
        self.calls.append("check_credentials")
        if self.unavailable:
            raise ProviderUnavailable(self.name, "fake outage")
        return api_key in self.valid_keys and not self.revoked
