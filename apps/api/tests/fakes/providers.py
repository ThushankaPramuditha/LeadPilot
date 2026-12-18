"""Shared state for fake provider adapters: which keys work, what campaigns exist."""

from dataclasses import dataclass, field

from app.models.enums import EmailStatus
from app.providers.base import (
    ClientProfile,
    ExternalCampaign,
    InboxSetup,
    LoginState,
    OutboundLead,
    RawLead,
)
from app.providers.http import ProviderUnavailable


@dataclass
class FakeProviderState:
    name: str
    valid_keys: set[str] = field(default_factory=set)
    campaigns: list[ExternalCampaign] = field(default_factory=list)
    unavailable: bool = False
    revoked: bool = False  # saved key later rejected
    calls: list[str] = field(default_factory=list)
    # lead source
    people: list[RawLead] = field(default_factory=list)
    searched_profiles: list[ClientProfile] = field(default_factory=list)
    # email verifier
    verdicts: dict[str, EmailStatus] = field(default_factory=dict)
    out_of_credits: bool = False
    # sending tools: (campaign id, account id, leads) per add_leads call
    pushes: list[tuple[str, str | None, list[OutboundLead]]] = field(default_factory=list)
    push_error: Exception | None = None
    stops: list[tuple[str, str, str | None]] = field(default_factory=list)  # campaign, who, member
    stop_error: Exception | None = None
    # connecting accounts: the error to raise, LinkedIn logins by account id (the
    # state account_status reports), what was sent where
    connect_error: Exception | None = None
    logins: dict[str, LoginState] = field(default_factory=dict)
    connects: list[tuple[str, str]] = field(default_factory=list)  # (username, country)
    pins: list[tuple[str, str]] = field(default_factory=list)
    inboxes: list[InboxSetup] = field(default_factory=list)
    campaign_accounts: list[tuple[str, str]] = field(default_factory=list)  # campaign, acct
    removed: list[str] = field(default_factory=list)

    def check(self, api_key: str) -> bool:
        self.calls.append("check_credentials")
        if self.unavailable:
            raise ProviderUnavailable(self.name, "fake outage")
        return api_key in self.valid_keys and not self.revoked
