"""Which key a client uses for each provider, and the platform's own keys (§9).

LeadPilot runs on the platform's keys: a platform admin sets one key per provider
(Apollo, MillionVerifier, HeyReach, Instantly, Monid, Vayne) and every client uses it. A client
row in `integrations` for that provider overrides it (an own key, e.g. a later
enterprise plan); its status is then the client's, with no fallback, because
campaigns and accounts belong to one provider workspace. Slack is always the
client's own (it posts to the client's channel).

A provider that rejects a key marks that key `invalid` (``mark_invalid``): for a
platform key that pauses the provider for every client until a platform admin
saves a new one.
"""

import logging
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.crypto import generate_webhook_secret, hash_webhook_secret
from app.core.db import client_session, system_session
from app.core.errors import Unprocessable, UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.models.enums import IntegrationProvider, IntegrationStatus
from app.models.integration import Integration
from app.models.platform_credential import PlatformCredential
from app.providers import factory
from app.providers.factory import Credential
from app.providers.http import ProviderError, ProviderUnavailable

log = logging.getLogger(__name__)

# Providers the platform holds a key for. Slack is not one: it is the client's channel.
PLATFORM_PROVIDERS: tuple[IntegrationProvider, ...] = (
    IntegrationProvider.APOLLO,
    IntegrationProvider.VERIFIER,
    IntegrationProvider.HEYREACH,
    IntegrationProvider.INSTANTLY,
    IntegrationProvider.MONID,
    IntegrationProvider.VAYNE,
    IntegrationProvider.LOOPSTER,
)
# Providers that call our webhooks (§10.5).
WEBHOOK_PROVIDERS = (IntegrationProvider.HEYREACH, IntegrationProvider.INSTANTLY)


async def platform_credential(provider: IntegrationProvider) -> Credential | None:
    if provider not in PLATFORM_PROVIDERS:
        return None
    async with system_session() as db:
        row = await db.scalar(
            select(PlatformCredential).where(PlatformCredential.provider == provider)
        )
    return Credential.of_platform(row) if row is not None else None


async def resolve(
    db: AsyncSession, client_id: UUID, provider: IntegrationProvider
) -> Credential | None:
    """The key ``client_id`` uses for ``provider``: its own, else the platform's.
    ``db`` must be a session that can read the client's `integrations` rows."""
    own = await db.scalar(
        select(Integration).where(
            Integration.client_id == client_id, Integration.provider == provider
        )
    )
    if own is not None:
        return Credential.of_integration(own)
    return await platform_credential(provider)


async def resolve_all(
    db: AsyncSession, client_id: UUID, providers: Iterable[IntegrationProvider]
) -> dict[IntegrationProvider, Credential]:
    out = {}
    for provider in providers:
        if (credential := await resolve(db, client_id, provider)) is not None:
            out[provider] = credential
    return out


async def resolve_active(
    db: AsyncSession, client_id: UUID, provider: IntegrationProvider
) -> Credential | None:
    credential = await resolve(db, client_id, provider)
    return credential if credential is not None and credential.active else None


async def mark_invalid(credential: Credential) -> None:
    """The provider rejected this key: stop using it until a new one is saved."""
    if credential.owner == "platform":
        async with system_session() as db:
            row = await db.get(PlatformCredential, credential.row_id)
            if row is not None:
                row.status = IntegrationStatus.INVALID
                await db.commit()
        log.error("platform %s key rejected: paused for every client", credential.provider)
        return
    assert credential.client_id is not None
    async with client_session(credential.client_id) as db:
        own = await db.get(Integration, credential.row_id)
        if own is not None:
            own.status = IntegrationStatus.INVALID
            await db.commit()


async def check_key(provider: IntegrationProvider, api_key: str) -> None:
    """Ask the provider whether the key works; a refused key is never stored."""
    try:
        ok = await factory.checker_for_key(provider, api_key).check_credentials()
    except ProviderUnavailable as exc:
        raise UpstreamUnavailable(f"Could not reach {provider.value}; try again later") from exc
    except ProviderError as exc:
        raise Unprocessable(f"{provider.value} refused the key: {exc}") from exc
    if not ok:
        raise Unprocessable(f"{provider.value} rejected this API key")


# ---------------------------------------------------------------- platform keys


async def list_platform() -> Sequence[PlatformCredential]:
    async with system_session() as db:
        rows = await db.scalars(select(PlatformCredential).order_by(PlatformCredential.provider))
        return rows.all()


@dataclass(frozen=True)
class PlatformSaved:
    credential: PlatformCredential
    webhook_secret: str | None  # plaintext, only when newly generated


async def save_platform(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider, api_key: str
) -> PlatformSaved:
    """Check and store the platform's key for ``provider`` (platform admins only; the
    caller checks the role). ``db`` is the admin's own session, for the audit entry."""
    if provider not in PLATFORM_PROVIDERS:
        raise Unprocessable(f"{provider.value} is set by each client, not by the platform")
    await check_key(provider, api_key)

    secret: str | None = None
    async with system_session() as sdb:
        row = await sdb.scalar(
            select(PlatformCredential).where(PlatformCredential.provider == provider)
        )
        created = row is None
        if row is None:
            row = PlatformCredential(provider=provider)
            sdb.add(row)
        row.api_key_encrypted = factory.encrypt_platform_key(provider, api_key)
        row.status = IntegrationStatus.ACTIVE
        if provider in WEBHOOK_PROVIDERS and not row.webhook_secret_hash:
            secret = generate_webhook_secret()
            row.webhook_secret_hash = hash_webhook_secret(secret)
        await sdb.commit()
        await sdb.refresh(row)

    audit.record(
        db,
        ctx,
        "platform_key.saved",
        target_type="platform_credential",
        target_id=provider.value,
        details={
            "provider": provider.value,
            "created": created,
            "webhook_secret_issued": bool(secret),
        },
    )
    await db.commit()
    log.info("platform key saved provider=%s by=%s", provider.value, ctx.actor)
    return PlatformSaved(row, secret)


async def rotate_platform_webhook_secret(
    db: AsyncSession, ctx: TenantContext, provider: IntegrationProvider
) -> str:
    """A new webhook secret for the platform workspace; the old one stops working."""
    if provider not in WEBHOOK_PROVIDERS:
        raise Unprocessable(f"{provider.value} sends no webhooks")
    secret = generate_webhook_secret()
    async with system_session() as sdb:
        row = await sdb.scalar(
            select(PlatformCredential).where(PlatformCredential.provider == provider)
        )
        if row is None:
            raise Unprocessable(f"Save the platform {provider.value} key first")
        row.webhook_secret_hash = hash_webhook_secret(secret)
        await sdb.commit()
    audit.record(
        db,
        ctx,
        "platform_key.webhook_secret_rotated",
        target_type="platform_credential",
        target_id=provider.value,
    )
    await db.commit()
    return secret
