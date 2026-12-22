"""Competitor engagement: find competitors when due, check their posts weekly, then check
and research the new leads. Runs daily; each step only acts when it is due."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select

from app.core.db import client_session, system_session
from app.models.client import Client
from app.models.enums import IntegrationProvider
from app.services import credentials
from app.services.competitors import (
    check_engagers,
    competitors_due,
    engagers_due,
    refresh_competitors,
)
from app.services.validation import validate_leads
from app.tasks import run
from app.tasks.research import research_lead
from app.worker import celery_app


async def clients_for_competitors() -> list[UUID]:
    """Started clients finding leads daily, with working Monid and Apollo keys."""
    async with system_session() as db:
        ids = list(
            await db.scalars(
                select(Client.id).where(Client.daily_lead_quota > 0, Client.started_at.is_not(None))
            )
        )
        return [
            client_id
            for client_id in ids
            if await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
            and await credentials.resolve_active(db, client_id, IntegrationProvider.APOLLO)
        ]


async def engage(client_id: UUID) -> dict[str, object]:
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        if client is None:
            return {"skipped": "no client"}
        now = datetime.now(UTC)
        find, check = competitors_due(client, now), engagers_due(client, now)
    result: dict[str, object] = {}
    if find:
        found = await refresh_competitors(client_id, now=now)
        result["competitors"] = found.kept
        if found.skipped:
            result["competitors_skipped"] = found.skipped
    if check or find:
        engaged = await check_engagers(client_id, now=now)
        result["created"] = len(engaged.created_ids)
        if engaged.skipped:
            result["engagers_skipped"] = engaged.skipped
        if engaged.created_ids:
            validated = await validate_leads(
                client_id, engaged.created_ids, limit=len(engaged.created_ids)
            )
            for lead_id in validated.qualified_ids:
                research_lead.delay(str(client_id), str(lead_id))
            result["qualified"] = validated.qualified
    return result


@celery_app.task(name="app.tasks.competitors.competitor_engagement_client")
def competitor_engagement_client(client_id: str) -> dict[str, object]:
    return run(engage(UUID(client_id)))


@celery_app.task(name="app.tasks.competitors.run_competitor_engagement")
def run_competitor_engagement() -> int:
    ids = run(clients_for_competitors())
    for client_id in ids:
        competitor_engagement_client.delay(str(client_id))
    return len(ids)
