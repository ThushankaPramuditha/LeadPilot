"""Builds provider adapters from a ``Credential`` (§9, SEC-02).

A credential is either a client's own key (an `integrations` row) or the platform's
key for that provider (a `platform_credentials` row); ``services/credentials.py``
decides which one a client uses. This is the only module that decrypts stored API
keys. Keys are bound to their owner and provider (encryption context), so a
ciphertext copied to another row does not decrypt.

Tests swap adapters by replacing entries in ``BUILDERS`` with fakes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, cast
from uuid import UUID

from app.core.crypto import decrypt_secret, encrypt_secret
from app.models.enums import IntegrationProvider, IntegrationStatus
from app.models.integration import Integration
from app.models.platform_credential import PlatformCredential
from app.providers.base import (
    CampaignSource,
    CredentialCheck,
    EmailSender,
    EmailVerifier,
    LeadSource,
    LinkedInSender,
)
from app.providers.email.instantly import InstantlyClient
from app.providers.enrichment.monid import MonidClient
from app.providers.http import ProviderError
from app.providers.linkedin.heyreach import HeyReachClient
from app.providers.notify.slack import SlackWebhook
from app.providers.sources.apollo import ApolloClient
from app.providers.sources.loopster import LoopsterClient
from app.providers.sources.vayne import VayneClient
from app.providers.verification.verifier import MillionVerifierClient
from app.providers.visitors.snitcher import SnitcherSecret

BUILDERS: dict[IntegrationProvider, Callable[[str], object]] = {
    IntegrationProvider.HEYREACH: HeyReachClient,
    IntegrationProvider.INSTANTLY: InstantlyClient,
    IntegrationProvider.APOLLO: ApolloClient,
    IntegrationProvider.VERIFIER: MillionVerifierClient,
    IntegrationProvider.SLACK: SlackWebhook,
    IntegrationProvider.MONID: MonidClient,
    IntegrationProvider.SNITCHER: SnitcherSecret,
    IntegrationProvider.VAYNE: VayneClient,
    IntegrationProvider.LOOPSTER: LoopsterClient,
}

# Providers whose campaigns are mapped to a channel.
CAMPAIGN_PROVIDERS = (IntegrationProvider.HEYREACH, IntegrationProvider.INSTANTLY)

Owner = Literal["client", "platform"]


@dataclass(frozen=True)
class Credential:
    """A stored key, whoever owns it. ``row_id`` is the `integrations` or
    `platform_credentials` row; ``client_id`` is None for a platform key."""

    provider: IntegrationProvider
    owner: Owner
    row_id: UUID
    client_id: UUID | None
    api_key_encrypted: str
    status: IntegrationStatus
    webhook_secret_hash: str | None = None

    @property
    def active(self) -> bool:
        return self.status == IntegrationStatus.ACTIVE

    @classmethod
    def of_integration(cls, row: Integration) -> "Credential":
        return cls(
            row.provider,
            "client",
            row.id,
            row.client_id,
            row.api_key_encrypted,
            row.status,
            row.webhook_secret_hash,
        )

    @classmethod
    def of_platform(cls, row: PlatformCredential) -> "Credential":
        return cls(
            row.provider,
            "platform",
            row.id,
            None,
            row.api_key_encrypted,
            row.status,
            row.webhook_secret_hash,
        )


def key_context(client_id: UUID, provider: IntegrationProvider) -> str:
    return f"integration:{client_id}:{provider.value}"


def platform_key_context(provider: IntegrationProvider) -> str:
    return f"platform:{provider.value}"


def encrypt_api_key(client_id: UUID, provider: IntegrationProvider, api_key: str) -> str:
    return encrypt_secret(api_key, key_context(client_id, provider))


def encrypt_platform_key(provider: IntegrationProvider, api_key: str) -> str:
    return encrypt_secret(api_key, platform_key_context(provider))


def _build(provider: IntegrationProvider, api_key: str) -> object:
    builder = BUILDERS.get(provider)
    if builder is None:
        raise ProviderError(provider.value, "this provider is not supported yet")
    return builder(api_key)


def checker_for_key(provider: IntegrationProvider, api_key: str) -> CredentialCheck:
    """An adapter for a key that is not saved yet, to validate it."""
    return cast(CredentialCheck, _build(provider, api_key))


def _decrypted(credential: Credential) -> str:
    if credential.owner == "platform":
        context = platform_key_context(credential.provider)
    else:
        assert credential.client_id is not None
        context = key_context(credential.client_id, credential.provider)
    return decrypt_secret(credential.api_key_encrypted, context)


def _adapter(credential: Credential, provider: IntegrationProvider | None = None) -> object:
    if provider is not None:
        assert credential.provider == provider
    return _build(credential.provider, _decrypted(credential))


def checker_for(credential: Credential) -> CredentialCheck:
    return cast(CredentialCheck, _adapter(credential))


def campaign_source_for(credential: Credential) -> CampaignSource:
    if credential.provider not in CAMPAIGN_PROVIDERS:
        raise ProviderError(credential.provider.value, "this provider has no campaigns")
    return cast(CampaignSource, _adapter(credential))


def linkedin_sender_for(credential: Credential) -> LinkedInSender:
    return cast(LinkedInSender, _adapter(credential, IntegrationProvider.HEYREACH))


def email_sender_for(credential: Credential) -> EmailSender:
    return cast(EmailSender, _adapter(credential, IntegrationProvider.INSTANTLY))


def lead_source_for(credential: Credential) -> LeadSource:
    return cast(LeadSource, _adapter(credential, IntegrationProvider.APOLLO))


def verifier_for(credential: Credential) -> EmailVerifier:
    return cast(EmailVerifier, _adapter(credential, IntegrationProvider.VERIFIER))


def monid_for(credential: Credential) -> MonidClient:
    return cast(MonidClient, _adapter(credential, IntegrationProvider.MONID))


def loopster_for(credential: Credential) -> LoopsterClient:
    return cast(LoopsterClient, _adapter(credential, IntegrationProvider.LOOPSTER))


def snitcher_for(credential: Credential) -> SnitcherSecret:
    return cast(SnitcherSecret, _adapter(credential, IntegrationProvider.SNITCHER))


def vayne_for(credential: Credential) -> VayneClient:
    return cast(VayneClient, _adapter(credential, IntegrationProvider.VAYNE))


def slack_for(credential: Credential) -> SlackWebhook:
    return cast(SlackWebhook, _adapter(credential, IntegrationProvider.SLACK))
