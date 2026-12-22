"""Sales Navigator lists: a client's Sales Navigator people search becomes leads.

1. ``start_order``: the search URL is checked and sent to Vayne as a cookieless order
   (Vayne's LinkedIn accounts, never ours). ``limit x 2`` credits are reserved there.
2. ``poll_orders`` (every few minutes): an order that finished is downloaded; its
   people are stored as `new` leads (``sales_nav`` source, duplicates skipped) and go
   through the usual checks, research and writing. Its credits become a cost record.

Cookieless orders bring no emails: qualified leads get one from the email finder
(``services.company_signals``) when it is set up, else they go on LinkedIn only.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.db import client_session, system_session
from app.core.errors import Unprocessable
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, IntegrationProvider, LeadSourceKind
from app.models.sales_nav_order import SalesNavOrder
from app.providers import factory
from app.providers.http import ProviderAuthError, ProviderError
from app.providers.sources.vayne import VayneOrder, check_search_url
from app.services import credentials
from app.services.lead_intake import insert_new_leads
from app.services.sourcing import budget_exhausted, to_lead_input

log = logging.getLogger(__name__)

PENDING = "pending"  # stored, not yet accepted by Vayne
IMPORTED = "imported"  # completed and turned into leads
STOPPED = frozenset({"failed", "invalid_cookie", "cancelled", IMPORTED})
NOT_SET_UP = "Sales Navigator lists are not set up yet"
STUCK_AFTER = timedelta(minutes=10)


async def start_order(
    db: AsyncSession, ctx: TenantContext, search_url: str, limit: int
) -> SalesNavOrder:
    """Send a Sales Navigator people search to be scraped. ``db`` is the caller's tenant
    session. Raises Unprocessable for a bad URL, no key, budget or a refusal."""
    if (problem := check_search_url(search_url)) is not None:
        raise Unprocessable(problem)
    client = await db.get(Client, ctx.client_id)
    credential = await credentials.resolve_active(db, ctx.client_id, IntegrationProvider.VAYNE)
    if client is None or credential is None:
        raise Unprocessable(NOT_SET_UP)
    if await budget_exhausted(db, client):
        raise Unprocessable("The monthly budget is reached")

    order = SalesNavOrder(
        client_id=ctx.client_id,
        search_url=search_url.strip(),
        limit=limit,
        created_by=ctx.user_id,
        status=PENDING,
        scraped=0,
        leads_created=0,
        duplicates=0,
    )
    db.add(order)
    await db.commit()

    try:
        sent = await factory.vayne_for(credential).create_order(
            order.search_url, f"leadpilot-{order.id}", limit
        )
    except ProviderError as exc:
        if isinstance(exc, ProviderAuthError):
            await credentials.mark_invalid(credential)
        order.status, order.error = "failed", str(exc)[:1000]
        order.finished_at = datetime.now(UTC)
        await db.commit()
        log.warning("sales nav order refused client=%s: %s", ctx.client_id, type(exc).__name__)
        raise Unprocessable(f"The search could not be started: {exc}") from None

    _apply(order, sent)
    audit.record(
        db,
        ctx,
        "sales_nav.started",
        target_type="sales_nav_order",
        target_id=order.id,
        details={"limit": limit, "provider_order_id": sent.id},
    )
    await db.commit()
    await db.refresh(order)
    return order


def _apply(order: SalesNavOrder, remote: VayneOrder) -> None:
    order.provider_order_id = remote.id or order.provider_order_id
    order.status = remote.status or order.status
    order.scraped = remote.scraped
    if remote.credits_charged is not None:
        order.credits_charged = remote.credits_charged
    if remote.error:
        order.error = remote.error[:1000]


async def list_orders(db: AsyncSession, client_id: UUID, limit: int = 20) -> list[SalesNavOrder]:
    return list(
        (
            await db.scalars(
                select(SalesNavOrder)
                .where(SalesNavOrder.client_id == client_id)
                .order_by(SalesNavOrder.created_at.desc())
                .limit(limit)
            )
        ).all()
    )


@dataclass
class PollRun:
    checked: int = 0
    imported: int = 0
    created: dict[UUID, list[UUID]] = field(default_factory=dict)  # client -> new lead ids
    errors: int = 0


async def poll_orders(now: datetime | None = None) -> PollRun:
    """Check every open order; import the finished ones."""
    now = now or datetime.now(UTC)
    run = PollRun()
    async with system_session() as db:
        open_orders = (
            await db.scalars(select(SalesNavOrder).where(SalesNavOrder.status.not_in(STOPPED)))
        ).all()
        targets = [(o.client_id, o.id) for o in open_orders]
    for client_id, order_id in targets:
        run.checked += 1
        try:
            created = await _poll_one(client_id, order_id, now)
        except Exception:  # noqa: BLE001 - one bad order never blocks the others
            log.exception("sales nav poll failed order=%s", order_id)
            run.errors += 1
            continue
        if created is not None:
            run.imported += 1
            if created:
                run.created.setdefault(client_id, []).extend(created)
    return run


async def _poll_one(client_id: UUID, order_id: UUID, now: datetime) -> list[UUID] | None:
    """The new lead ids when the order was imported now, else None."""
    async with client_session(client_id) as db:
        order = await db.get(SalesNavOrder, order_id)
        if order is None or order.status in STOPPED:
            return None
        if order.provider_order_id is None:
            # Never accepted (the request died mid-way): give up after a while.
            if now - order.created_at > STUCK_AFTER:
                order.status, order.error = "failed", "the search was not started"
                order.finished_at = now
                await db.commit()
            return None
        credential = await credentials.resolve_active(db, client_id, IntegrationProvider.VAYNE)
        if credential is None:
            return None
        provider_id = order.provider_order_id

    vayne = factory.vayne_for(credential)
    remote = await vayne.get_order(provider_id)
    people = None
    if remote.status == "completed":
        people = await vayne.download(remote.file_url) if remote.file_url else []

    ctx = TenantContext.system(client_id)
    async with client_session(client_id) as db:
        order = await db.get(SalesNavOrder, order_id, with_for_update=True)
        if order is None or order.status in STOPPED:
            return None
        _apply(order, remote)
        if remote.final:
            order.finished_at = now
        if people is None:
            await db.commit()
            return None
        intake = await insert_new_leads(
            db,
            ctx,
            [(raw.source_ref, to_lead_input(raw)) for raw in people],
            source=LeadSourceKind.SALES_NAV,
            reason="found by Sales Navigator search",
            actor=ctx.actor,
        )
        order.status = IMPORTED
        order.leads_created = len(intake.created_ids)
        order.duplicates = intake.duplicates
        if order.credits_charged:
            db.add(
                CostRecord(
                    client_id=client_id,
                    source=LeadSourceKind.SALES_NAV,
                    kind=CostKind.DATA_CREDIT,
                    quantity=order.credits_charged,
                    cost_usd=get_settings().vayne_usd_per_credit * order.credits_charged,
                    model="vayne",
                    call="sales_nav_order",
                )
            )
        audit.record(
            db,
            ctx,
            "sales_nav.imported",
            target_type="sales_nav_order",
            target_id=order.id,
            details={
                "people": len(people),
                "created": order.leads_created,
                "duplicates": order.duplicates,
                "credits_charged": order.credits_charged,
            },
        )
        await db.commit()
    log.info(
        "sales nav imported client=%s order=%s created=%d duplicates=%d",
        client_id,
        order_id,
        len(intake.created_ids),
        intake.duplicates,
    )
    return list(intake.created_ids)
