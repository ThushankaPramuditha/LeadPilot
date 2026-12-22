"""Plans: the packages clients buy, and what a plan allows (placeholders for now).

A platform admin edits plans. A client chooses its own plan (onboarding, settings);
there is no payment step yet, so the choice applies at once. A platform admin can also
put a client on any plan (an override). On a plan:

- the daily lead quota, monthly budget and AI models are the plan's: they are copied
  onto the client on assignment and whenever the plan changes, so the pipeline reads
  them where it always has (``clients``); the client cannot change them;
- sourcing stops at the plan's leads per month (``remaining_leads``);
- messages are written and sent only on the plan's channels (``allowed_channels``);
- users are limited to the plan's seats (``scripts/users.py add``).

A client with no plan keeps limits set by hand (the MVP behaviour).
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm.catalog import MODEL_IDS, STEPS
from app.core import audit
from app.core.db import system_session, tenant_session
from app.core.errors import Conflict, NotFound, Unprocessable
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.enums import Channel, LeadSourceKind
from app.models.lead import Lead
from app.models.plan import Plan
from app.models.user import User
from app.schemas.plan import ClientPlanOut, PlanIn, PlanOut
from app.services.costs import _month_start, month_to_date_spend

_KEY = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
CHANNELS = {c.value for c in Channel}


def _validate(body: PlanIn) -> None:
    if not _KEY.match(body.key):
        raise Unprocessable("Plan key: 2-40 lowercase letters, digits or dashes")
    if not body.channels or set(body.channels) - CHANNELS:
        raise Unprocessable("Channels: linkedin and/or email")
    unknown_steps = set(body.ai_models) - set(STEPS)
    if unknown_steps:
        raise Unprocessable(f"Unknown pipeline step: {', '.join(sorted(unknown_steps))}")
    unknown = sorted({m for m in body.ai_models.values() if m not in MODEL_IDS})
    if unknown:
        raise Unprocessable(f"Unknown model: {', '.join(unknown)}")
    if body.daily_lead_quota > body.leads_per_month:
        raise Unprocessable("The daily lead quota cannot be above the leads per month")


def apply_plan(client: Client, plan: Plan) -> None:
    """Copy the plan's limits onto the client (where the pipeline reads them)."""
    client.plan_id = plan.id
    client.daily_lead_quota = plan.daily_lead_quota
    client.monthly_budget_usd = plan.monthly_budget_usd
    client.ai_models = dict(plan.ai_models)


async def list_plans(db: AsyncSession, *, active_only: bool = False) -> Sequence[Plan]:
    query = select(Plan).order_by(Plan.sort_order, Plan.price_usd_month)
    if active_only:
        query = query.where(Plan.active.is_(True))
    return (await db.scalars(query)).all()


async def plan_of(db: AsyncSession, client: Client) -> Plan | None:
    return await db.get(Plan, client.plan_id) if client.plan_id else None


def _fill(plan: Plan, body: PlanIn) -> None:
    for field, value in body.model_dump().items():
        setattr(plan, field, value)
    plan.ai_models = {s: m for s, m in body.ai_models.items() if m}
    plan.channels = sorted(set(body.channels))


async def create_plan(db: AsyncSession, ctx: TenantContext, body: PlanIn) -> Plan:
    """``db`` is the platform admin's own session (for the audit entry)."""
    _validate(body)
    async with system_session() as sdb:
        if await sdb.scalar(select(Plan.id).where(Plan.key == body.key)):
            raise Conflict(f"A plan with key {body.key!r} exists")
        plan = Plan()
        _fill(plan, body)
        sdb.add(plan)
        await sdb.commit()
        await sdb.refresh(plan)
    audit.record(db, ctx, "plan.created", target_type="plan", target_id=plan.key)
    await db.commit()
    return plan


async def update_plan(db: AsyncSession, ctx: TenantContext, plan_id: UUID, body: PlanIn) -> Plan:
    """Change a plan and re-apply it to every client on it."""
    _validate(body)
    async with system_session() as sdb:
        plan = await sdb.get(Plan, plan_id)
        if plan is None:
            raise NotFound("Plan not found")
        clash = await sdb.scalar(select(Plan.id).where(Plan.key == body.key, Plan.id != plan_id))
        if clash:
            raise Conflict(f"A plan with key {body.key!r} exists")
        _fill(plan, body)
        clients = (await sdb.scalars(select(Client).where(Client.plan_id == plan_id))).all()
        for client in clients:
            apply_plan(client, plan)
        await sdb.commit()
        await sdb.refresh(plan)
    audit.record(
        db,
        ctx,
        "plan.updated",
        target_type="plan",
        target_id=plan.key,
        details={"clients_updated": len(clients)},
    )
    await db.commit()
    return plan


async def assign_plan(
    ctx: TenantContext, plan_id: UUID | None, *, check_seats: bool = False
) -> Client:
    """Put ``ctx.client_id`` on a plan, or take it off one (``None``: the current limits
    stay and can be set by hand). ``ctx`` is the client's own user choosing a plan, or a
    platform admin acting for the client. ``check_seats``: refuse a plan with fewer
    seats than the client has users (a client choosing; an admin may override)."""
    async with tenant_session(ctx) as db:
        client = await db.get(Client, ctx.client_id)
        if client is None:
            raise NotFound("Client not found")
        before = client.plan_id
        if plan_id is None:
            client.plan_id = None
            plan_key = None
        else:
            plan = await db.get(Plan, plan_id)
            if plan is None:
                raise NotFound("Plan not found")
            if not plan.active and plan.id != before:
                raise Unprocessable("This plan is no longer offered")
            if check_seats:
                users = await db.scalar(
                    select(func.count()).select_from(User).where(User.client_id == client.id)
                )
                if (users or 0) > plan.seats:
                    raise Unprocessable(
                        f"You have {users} users; the {plan.name} plan allows {plan.seats}"
                    )
            apply_plan(client, plan)
            plan_key = plan.key
        audit.record(
            db,
            ctx,
            "client.plan_changed",
            target_type="client",
            target_id=client.id,
            details={"to": plan_key},
        )
        await db.commit()
        await db.refresh(client)
        return client


# ---------------------------------------------------------------- what a plan allows


async def leads_this_month(db: AsyncSession, client_id: UUID, now: datetime) -> int:
    """New leads found by sourcing since the 1st (uploads and other sources do not count)."""
    return (
        await db.scalar(
            select(func.count())
            .select_from(Lead)
            .where(
                Lead.client_id == client_id,
                Lead.source.in_(
                    (
                        LeadSourceKind.APOLLO,
                        LeadSourceKind.LOOPSTER,
                        LeadSourceKind.HIRING,
                        LeadSourceKind.WEBSITE_VISITORS,
                    )
                ),
                Lead.created_at >= _month_start(now),
            )
        )
    ) or 0


async def remaining_leads(db: AsyncSession, client: Client, now: datetime) -> int | None:
    """Leads the plan still allows this month; None when the client has no plan."""
    plan = await plan_of(db, client)
    if plan is None:
        return None
    return max(plan.leads_per_month - await leads_this_month(db, client.id, now), 0)


async def allowed_channels(db: AsyncSession, client: Client) -> set[Channel] | None:
    """The plan's channels; None when the client has no plan (every channel)."""
    plan = await plan_of(db, client)
    return {Channel(c) for c in plan.channels} if plan else None


async def seats_left(db: AsyncSession, client_id: UUID) -> int | None:
    client = await db.get(Client, client_id)
    plan = await plan_of(db, client) if client else None
    if plan is None:
        return None
    used = await db.scalar(
        select(func.count()).select_from(User).where(User.client_id == client_id)
    )
    return plan.seats - (used or 0)


@dataclass(frozen=True)
class Usage:
    leads_this_month: int
    spend_this_month: Decimal
    users: int


async def usage(db: AsyncSession, ctx: TenantContext, now: datetime) -> Usage:
    spend = await month_to_date_spend(db, ctx, now)
    users = await db.scalar(
        select(func.count()).select_from(User).where(User.client_id == ctx.client_id)
    )
    return Usage(
        leads_this_month=await leads_this_month(db, ctx.client_id, now),
        spend_this_month=sum(spend.values(), Decimal(0)),
        users=users or 0,
    )


async def client_plan(
    db: AsyncSession, ctx: TenantContext, now: datetime | None = None
) -> ClientPlanOut:
    """The client's plan with this month's usage (``db`` scoped to ``ctx.client_id``)."""
    now = now or datetime.now(UTC)
    client = await db.get(Client, ctx.client_id)
    if client is None:
        raise NotFound("Client not found")
    plan = await plan_of(db, client)
    used = await usage(db, ctx, now)
    return ClientPlanOut(
        plan=PlanOut.model_validate(plan) if plan else None,
        leads_this_month=used.leads_this_month,
        spend_this_month=used.spend_this_month,
        users=used.users,
    )
