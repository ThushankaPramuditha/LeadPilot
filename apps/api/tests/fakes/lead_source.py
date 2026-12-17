"""Fake Apollo adapter (LeadSource). Search arrives with milestone 5."""

from app.providers.base import ClientProfile, RawLead
from tests.fakes.providers import FakeProviderState


class FakeApollo:
    name = "apollo"

    def __init__(self, api_key: str, state: FakeProviderState) -> None:
        self.api_key = api_key
        self.state = state

    async def check_credentials(self) -> bool:
        return self.state.check(self.api_key)

    async def search(self, client: ClientProfile, limit: int) -> list[RawLead]:
        raise NotImplementedError
