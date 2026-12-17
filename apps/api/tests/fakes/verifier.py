"""Fake MillionVerifier (EmailVerifier): verdicts from ``state.verdicts``, else VALID."""

from app.models.enums import EmailStatus
from app.providers.http import ProviderAuthError, ProviderOutOfCredits, ProviderUnavailable
from tests.fakes.providers import FakeProviderState


class FakeVerifier:
    name = "verifier"

    def __init__(self, api_key: str, state: FakeProviderState) -> None:
        self.api_key = api_key
        self.state = state

    async def check_credentials(self) -> bool:
        return self.state.check(self.api_key)

    async def verify(self, emails: list[str]) -> dict[str, EmailStatus]:
        self.state.calls.extend(f"verify:{e}" for e in emails)
        if self.state.unavailable:
            raise ProviderUnavailable(self.name, "fake outage")
        if self.state.out_of_credits:
            raise ProviderOutOfCredits(self.name, "Insufficient credits")
        if self.state.revoked or self.api_key not in self.state.valid_keys:
            raise ProviderAuthError(self.name, "Apikey not found")
        return {e: self.state.verdicts.get(e, EmailStatus.VALID) for e in emails}
