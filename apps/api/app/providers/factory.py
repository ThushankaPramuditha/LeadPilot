"""Builds provider adapters for a client from its `integrations` row (§9, SEC-02).

This is the only module that decrypts stored API keys. Keys are bound to their
client and provider (encryption context), so a ciphertext copied to another row
does not decrypt.

Tests swap adapters by replacing entries in ``BUILDERS`` with fakes.
"""

from collections.abc import Callable
from typing import cast
from uuid import UUID

from app.core.crypto import decrypt_secret, encrypt_secret
from app.models.enums import IntegrationProvider
from app.models.integration import Integration
from app.providers.base import (
    CampaignSource,
    CredentialCheck,
    EmailSender,
    EmailVerifier,
    LeadSource,
    LinkedInSender,
)
from app.providers.email.instantly import InstantlyClient
from app.providers.http import ProviderError
from app.providers.linkedin.heyreach import HeyReachClient
from app.providers.notify.slack import SlackWebhook
from app.providers.sources.apollo import ApolloClient
from app.providers.verification.verifier import MillionVerifierClient

BUILDERS: dict[IntegrationProvider, Callable[[str], object]] = {
    IntegrationProvider.HEYREACH: HeyReachClient,
    IntegrationProvider.INSTANTLY: InstantlyClient,
    IntegrationProvider.APOLLO: ApolloClient,
    IntegrationProvider.VERIFIER: MillionVerifierClient,
    IntegrationProvider.SLACK: SlackWebhook,
}

# Providers whose campaigns are mapped to a channel.
CAMPAIGN_PROVIDERS = (IntegrationProvider.HEYREACH, IntegrationProvider.INSTANTLY)


def key_context(client_id: UUID, provider: IntegrationProvider) -> str:
    return f"integration:{client_id}:{provider.value}"


def encrypt_api_key(client_id: UUID, provider: IntegrationProvider, api_key: str) -> str:
    return encrypt_secret(api_key, key_context(client_id, provider))


def _build(provider: IntegrationProvider, api_key: str) -> object:
    builder = BUILDERS.get(provider)
    if builder is None:
        raise ProviderError(provider.value, "this provider is not supported yet")
    return builder(api_key)


def checker_for_key(provider: IntegrationProvider, api_key: str) -> CredentialCheck:
    """An adapter for a key that is not saved yet, to validate it."""
    return cast(CredentialCheck, _build(provider, api_key))


def _decrypted(integration: Integration) -> str:
    return decrypt_secret(
        integration.api_key_encrypted, key_context(integration.client_id, integration.provider)
    )


def checker_for(integration: Integration) -> CredentialCheck:
    return cast(CredentialCheck, _build(integration.provider, _decrypted(integration)))


def campaign_source_for(integration: Integration) -> CampaignSource:
    if integration.provider not in CAMPAIGN_PROVIDERS:
        raise ProviderError(integration.provider.value, "this provider has no campaigns")
    return cast(CampaignSource, _build(integration.provider, _decrypted(integration)))


def linkedin_sender_for(integration: Integration) -> LinkedInSender:
    assert integration.provider == IntegrationProvider.HEYREACH
    return cast(LinkedInSender, _build(integration.provider, _decrypted(integration)))


def email_sender_for(integration: Integration) -> EmailSender:
    assert integration.provider == IntegrationProvider.INSTANTLY
    return cast(EmailSender, _build(integration.provider, _decrypted(integration)))


def lead_source_for(integration: Integration) -> LeadSource:
    assert integration.provider == IntegrationProvider.APOLLO
    return cast(LeadSource, _build(integration.provider, _decrypted(integration)))


def verifier_for(integration: Integration) -> EmailVerifier:
    assert integration.provider == IntegrationProvider.VERIFIER
    return cast(EmailVerifier, _build(integration.provider, _decrypted(integration)))


def slack_for(integration: Integration) -> SlackWebhook:
    assert integration.provider == IntegrationProvider.SLACK
    return cast(SlackWebhook, _build(integration.provider, _decrypted(integration)))
