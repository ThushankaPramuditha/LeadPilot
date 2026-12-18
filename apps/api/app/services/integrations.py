"""A client's provider keys, and external campaigns (ONB-04, ONB-05, SEC-02, §9).

Apollo, MillionVerifier, HeyReach and Instantly run on the platform's keys
(``services/credentials.py``); only a platform admin can store a client's own key for
them. Client admins connect Slack (their own channel). A key is checked with the
provider before it is saved: a key the provider rejects is never stored. Saved keys
are envelope-encrypted (``providers.factory``) and never returned. A client's own
HeyReach and Instantly keys also get a webhook secret, shown once on creation; only
its hash is stored.
"""

import logging
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.crypto import generate_webhook_secret, hash_webhook_secret
from app.core.errors import NotFound, PermissionDenied, Unprocessable, UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.models.enums import IntegrationProvider, IntegrationStatus, UserRole
from app.models.integration import Integration
from app.providers import factory
from app.providers.base import ExternalCampaign
from app.providers.factory import Owner
from app.providers.http import ProviderAuthError, ProviderError, ProviderUnavailable
from app.services import credentials
from app.services.credentials import PLATFORM_PROVIDERS, WEBHOOK_PROVIDERS

log = logging.getLogger(__name__)

# Providers a client admin may connect with their own key.
CLIENT_PROVIDERS = (IntegrationProvider.SLACK,)


@dataclass(frozen=True)
class SaveResult:
    integration: Integration
    webhook_secret: str | None  # plaintext, only when newly generated


@dataclass(frozen=True)
class ProviderView:
    """What a client sees for one provider: who holds the key and whether it works."""

    provider: IntegrationProvider
    owner: Owner
    status: IntegrationStatus
    updated_at: datetime | None
    has_webhook_secret: bool


def webhook_url(ctx: TenantContext, provider: IntegrationProvider) -> str | None:
    if provider not in WEBHOOK_PROVIDERS:
        return None
    base = get_settings().public_api_url.rstrip("/")
    return f"{base}/webhooks/{provider.value}/{ctx.client_id}"


async def list_integrations(db: AsyncSession, ctx: TenantContext) -> list[ProviderView]:
    """Every provider the client has a key for: its own, or the platform's."""
    own = {
        i.provider: i
        for i in await db.scalars(select(Integration).where(Integration.client_id == ctx.client_id))
    }
    platform = {c.provider: c for c in await credentials.list_platform()}
    views = []
    for provider in IntegrationProvider:
        if (row := own.get(provider)) is not None:
            views.append(
                ProviderView(
                    provider,
                    "client",
                    row.status,
                    row.updated_at,
                    row.webhook_secret_hash is not None,
                )
            )
        elif provider in PLATFORM_PROVIDERS and (key := platform.get(provider)) is not None:
            views.append(
                ProviderView(
                    provider,
                    "platform",
                    key.status,
                    key.updated_at,
                    key.webhook_secret_hash is not None,
                )
            )
    return views


async def _get(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider
) -> Integration | None:
    return await db.scalar(
        select(Integration).where(
            Integration.client_id == ctx.client_id, Integration.provider == provider
        )
    )


async def save_integration(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider, api_key: str
) -> SaveResult:
    """Store the client's own key. Client admins: Slack only; platform admins: any."""
    if provider not in CLIENT_PROVIDERS and ctx.role != UserRole.PLATFORM_ADMIN:
        raise PermissionDenied(f"{provider.value} is managed by LeadPilot")
    await credentials.check_key(provider, api_key)

    integration = await _get(db, ctx, provider)
    created = integration is None
    if integration is None:
        integration = Integration(client_id=ctx.client_id, provider=provider)
        db.add(integration)
    integration.api_key_encrypted = factory.encrypt_api_key(ctx.client_id, provider, api_key)
    integration.status = IntegrationStatus.ACTIVE

    secret: str | None = None
    if provider in WEBHOOK_PROVIDERS and not integration.webhook_secret_hash:
        secret = generate_webhook_secret()
        integration.webhook_secret_hash = hash_webhook_secret(secret)

    audit.record(
        db,
        ctx,
        "integration.saved",
        target_type="integration",
        target_id=provider.value,
        details={
            "provider": provider.value,
            "created": created,
            "webhook_secret_issued": bool(secret),
        },
    )
    await db.commit()
    await db.refresh(integration)
    log.info("integration saved client=%s provider=%s", ctx.client_id, provider.value)
    return SaveResult(integration=integration, webhook_secret=secret)


async def list_campaigns(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider
) -> list[ExternalCampaign]:
    """Campaigns in the workspace this client sends from (its own or the platform's)."""
    if provider not in factory.CAMPAIGN_PROVIDERS:
        raise NotFound(f"{provider.value} has no campaigns")
    credential = await credentials.resolve(db, ctx.client_id, provider)
    if credential is None:
        raise NotFound(f"{provider.value} is not set up yet")
    if credential.owner == "platform" and ctx.role != UserRole.PLATFORM_ADMIN:
        # The platform workspace holds every client's campaigns: never list them to a client.
        raise PermissionDenied(f"{provider.value} campaigns are set up by LeadPilot")
    if credential.status == IntegrationStatus.INVALID:
        raise Unprocessable(f"The {provider.value} key was rejected; it needs a new key")
    try:
        return await factory.campaign_source_for(credential).list_campaigns()
    except ProviderAuthError as exc:
        await credentials.mark_invalid(credential)
        raise Unprocessable(f"{provider.value} rejected the key; it needs a new key") from exc
    except ProviderUnavailable as exc:
        raise UpstreamUnavailable(f"Could not reach {provider.value}; try again later") from exc
    except ProviderError as exc:
        raise Unprocessable(str(exc)) from exc
