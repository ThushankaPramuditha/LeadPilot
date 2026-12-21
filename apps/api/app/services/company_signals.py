"""Company signals from Monid, added to a qualified lead before it is researched.

- Funding: the company's latest round, when announced within FUNDING_DAYS, with amount
  and lead investors. It replaces a plainer funding signal from the lead search.
- Posts: the company's latest LinkedIn post within POST_DAYS (needs the company's
  LinkedIn page, which the lead search gives).

Optional: with no active Monid key nothing happens. A lead is looked up once (a Monid
cost record marks it), and a Monid problem never stops the research.
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agents.llm.costs import CostEntry
from app.core.db import client_session
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, IntegrationProvider
from app.models.lead import Lead
from app.providers import factory
from app.providers.enrichment.monid import (
    NAME,
    CompanyPost,
    FundingRound,
    MonidClient,
    company_slug,
)
from app.providers.http import ProviderAuthError, ProviderError, ProviderOutOfCredits
from app.services import credentials
from app.services.costs import DbCostTracker

log = logging.getLogger(__name__)

FUNDING_DAYS = 365
POST_DAYS = 60
POST_CHARS = 160


def _usd(amount: float) -> str:
    if amount >= 1e9:
        return f"${amount / 1e9:.1f}B".replace(".0B", "B")
    if amount >= 1e6:
        return f"${amount / 1e6:.1f}M".replace(".0M", "M")
    return f"${round(amount / 1e3)}K"


def funding_signal(rounds: list[FundingRound], now: datetime) -> dict[str, Any] | None:
    dated = [r for r in rounds if r.announced is not None]
    if not dated:
        return None
    latest = max(dated, key=lambda r: r.announced or now)
    assert latest.announced is not None
    if latest.announced < now - timedelta(days=FUNDING_DAYS):
        return None
    stage = latest.stage or (latest.name or "").split(" - ")[0].strip() or None
    text = "Raised"
    if latest.amount_usd:
        text += f" {_usd(latest.amount_usd)}"
    text += f" {stage}" if stage else (" new funding" if not latest.amount_usd else "")
    if latest.lead_investors:
        text += f", led by {', '.join(latest.lead_investors[:2])}"
    return {
        "kind": "funding",
        "text": text,
        "date": latest.announced.date().isoformat(),
        "url": None,
    }


def post_signal(posts: list[CompanyPost], now: datetime) -> dict[str, Any] | None:
    recent = [p for p in posts if p.published and p.published >= now - timedelta(days=POST_DAYS)]
    if not recent:
        return None
    latest = max(recent, key=lambda p: p.published or now)
    assert latest.published is not None
    text = latest.text
    if len(text) > POST_CHARS:
        text = text[: POST_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return {
        "kind": "post",
        "text": f"LinkedIn post: “{text}”",
        "date": latest.published.date().isoformat(),
        "url": latest.url,
    }


def merged(
    existing: list[dict[str, Any]] | None, found: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """``existing`` plus ``found``; a found funding signal replaces an older one."""
    kinds = {s["kind"] for s in found}
    keep = [s for s in existing or [] if not (s.get("kind") == "funding" and "funding" in kinds)]
    return keep + [s for s in found if s not in keep]


async def _already_done(client_id: UUID, lead_id: UUID) -> bool:
    async with client_session(client_id) as db:
        return (
            await db.scalar(
                select(CostRecord.id)
                .where(CostRecord.lead_id == lead_id, CostRecord.model == NAME)
                .limit(1)
            )
        ) is not None


async def add_company_signals(
    client_id: UUID, lead_id: UUID, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Look the lead's company up on Monid and store any new signals. Returns them."""
    now = now or datetime.now(UTC)
    async with client_session(client_id) as db:
        credential = await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
        lead = await db.get(Lead, lead_id)
        if credential is None or lead is None:
            return []
        domain, slug = lead.company_domain, company_slug(lead.company_linkedin_url)
    if not (domain or slug) or await _already_done(client_id, lead_id):
        return []

    monid: MonidClient = factory.monid_for(credential)
    costs: list[CostEntry] = []
    found: list[dict[str, Any]] = []
    try:
        if domain:
            try:
                rounds, cost = await monid.funding_rounds(domain)
                costs.append(_cost(cost, "funding_rounds"))
                if (signal := funding_signal(rounds, now)) is not None:
                    found.append(signal)
            except ProviderError as exc:
                if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                    raise
                costs.append(_cost(Decimal(0), "funding_rounds"))  # nothing found: not charged
        if slug:
            try:
                posts, cost = await monid.company_posts(slug)
                costs.append(_cost(cost, "company_posts"))
                if (signal := post_signal(posts, now)) is not None:
                    found.append(signal)
            except ProviderError as exc:
                if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                    raise
                costs.append(_cost(Decimal(0), "company_posts"))
    except ProviderAuthError:
        log.error("monid key rejected: company signals paused")
        await credentials.mark_invalid(credential)
    except ProviderOutOfCredits:
        log.error("monid balance is empty: company signals paused until it is topped up")
    finally:
        await DbCostTracker(client_id, lead_id).record(costs)

    if found:
        async with client_session(client_id) as db:
            lead = await db.get(Lead, lead_id)
            if lead is not None:
                lead.signals = merged(lead.signals, found)
                await db.commit()
    return found


def _cost(amount: Decimal, call: str) -> CostEntry:
    return CostEntry(CostKind.DATA_CREDIT, 1, amount, model=NAME, call=call)
