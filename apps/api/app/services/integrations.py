"""Save and validate provider keys, list external campaigns (ONB-04, ONB-05, SEC-02).

A key is checked with the provider before it is saved: a key the provider rejects is
never stored. Saved keys are envelope-encrypted (``providers.factory``) and never
returned. HeyReach and Instantly also get a webhook secret, shown once on creation;
only its hash is stored.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.crypto import generate_webhook_secret, hash_webhook_secret
from app.core.errors import NotFound, Unprocessable, UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.models.enums import IntegrationProvider, IntegrationStatus
from app.models.integration import Integration
from app.providers import factory
from app.providers.base import ExternalCampaign
from app.providers.http import ProviderAuthError, ProviderError, ProviderUnavailable

log = logging.getLogger(__name__)

# Providers that call our webhooks (§10.5).
WEBHOOK_PROVIDERS = (IntegrationProvider.HEYREACH, IntegrationProvider.INSTANTLY)


@dataclass(frozen=True)
class SaveResult:
    integration: Integration
    webhook_secret: str | None  # plaintext, only when newly generated


def webhook_url(ctx: TenantContext, provider: IntegrationProvider) -> str | None:
    if provider not in WEBHOOK_PROVIDERS:
        return None
    base = get_settings().public_api_url.rstrip("/")
    return f"{base}/webhooks/{provider.value}/{ctx.client_id}"


async def list_integrations(db: AsyncSession, ctx: TenantContext) -> Sequence[Integration]:
    result = await db.scalars(
        select(Integration)
        .where(Integration.client_id == ctx.client_id)
        .order_by(Integration.provider)
    )
    return result.all()


async def _get(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider
) -> Integration | None:
    return await db.scalar(
        select(Integration).where(
            Integration.client_id == ctx.client_id, Integration.provider == provider
        )
    )


async def _check_key(provider: IntegrationProvider, api_key: str) -> None:
    try:
        ok = await factory.checker_for_key(provider, api_key).check_credentials()
    except ProviderUnavailable as exc:
        raise UpstreamUnavailable(f"Could not reach {provider.value}; try again later") from exc
    except ProviderError as exc:
        raise Unprocessable(f"{provider.value} refused the key: {exc}") from exc
    if not ok:
        raise Unprocessable(f"{provider.value} rejected this API key")


async def save_integration(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider, api_key: str
) -> SaveResult:
    await _check_key(provider, api_key)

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
    if provider not in factory.CAMPAIGN_PROVIDERS:
        raise NotFound(f"{provider.value} has no campaigns")
    integration = await _get(db, ctx, provider)
    if integration is None:
        raise NotFound(f"Connect {provider.value} first")
    if integration.status == IntegrationStatus.INVALID:
        raise Unprocessable(f"The saved {provider.value} key was rejected; enter it again")
    try:
        return await factory.campaign_source_for(integration).list_campaigns()
    except ProviderAuthError as exc:
        integration.status = IntegrationStatus.INVALID
        await db.commit()
        raise Unprocessable(f"{provider.value} rejected the saved key; enter it again") from exc
    except ProviderUnavailable as exc:
        raise UpstreamUnavailable(f"Could not reach {provider.value}; try again later") from exc
    except ProviderError as exc:
        raise Unprocessable(str(exc)) from exc
