"""Companies that visited the client's website (Snitcher) become leads.

For each visiting company (by website domain):

- Its leads already in LeadPilot and not yet contacted get a ``visit`` signal.
- If none was found in the last COOLDOWN_DAYS, the lead search finds up to
  PEOPLE_PER_COMPANY people there who match the client's titles and seniorities
  (company filters are skipped: the company chose itself by visiting). They are stored
  with the ``visit`` signal and go through the usual checks, research and writing.

The visit signal is shown to the team but never given to the writer
(``services.messages.with_signals``): a message must not say we saw them on the site.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.config import get_settings
from app.core import audit
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, IntegrationProvider, LeadSourceKind, LeadStatus
from app.models.lead import Lead
from app.providers import factory
from app.providers.http import ProviderAuthError, ProviderError
from app.providers.visitors.snitcher import Visit
from app.services import credentials
from app.services.clients import is_profile_complete
from app.services.lead_intake import insert_new_leads
from app.services.source_performance import source_capped
from app.services.sourcing import budget_exhausted, profile_for, to_lead_input
from app.services.urls import normalize_domain

log = logging.getLogger(__name__)

PEOPLE_PER_COMPANY = 2
COOLDOWN_DAYS = 30
MAX_COMPANIES_PER_EVENT = 10
PAGES_SHOWN = 3
# Not yet contacted: a visit can still shape the first message's timing and choice.
OPEN_STATUSES = (LeadStatus.NEW, LeadStatus.VERIFIED, LeadStatus.QUALIFIED, LeadStatus.RESEARCHED)


@dataclass
class VisitRun:
    companies: int = 0
    tagged: int = 0  # existing leads given the visit signal
    created_ids: list[UUID] = field(default_factory=list)
    credits_used: int = 0
    notes: list[str] = field(default_factory=list)


def visit_signal(visit: Visit) -> dict[str, Any]:
    pages = [p for p in visit.pages if p != "/"][:PAGES_SHOWN]
    text = "Visited your website"
    if pages:
        text += f" ({', '.join(pages)})"
    return {
        "kind": "visit",
        "text": text,
        "date": visit.seen_at.date().isoformat() if visit.seen_at else None,
        "url": None,
    }


def _with_visit(
    signals: list[dict[str, Any]] | None, signal: dict[str, Any]
) -> list[dict[str, Any]]:
    """One visit signal per lead: the newest replaces the older one."""
    return [s for s in signals or [] if s.get("kind") != "visit"] + [signal]


def visits_from(items: list[dict[str, Any]]) -> list[Visit]:
    """Visits as the task receives them (dicts), with ``seen_at`` as ISO text."""
    out = []
    for item in items:
        seen = item.get("seen_at")
        out.append(
            Visit(
                domain=item["domain"],
                company_name=item.get("company_name"),
                linkedin_url=item.get("linkedin_url"),
                pages=list(item.get("pages") or []),
                seen_at=datetime.fromisoformat(seen) if seen else None,
            )
        )
    return out


async def handle_visits(
    client_id: UUID, visits: list[Visit], *, now: datetime | None = None
) -> VisitRun:
    now = now or datetime.now(UTC)
    run = VisitRun()
    by_domain: dict[str, Visit] = {}
    for visit in visits:
        try:
            domain = normalize_domain(visit.domain)
        except ValueError:
            continue
        if domain:
            by_domain.setdefault(domain, visit)
    if len(by_domain) > MAX_COMPANIES_PER_EVENT:
        run.notes.append(f"only the first {MAX_COMPANIES_PER_EVENT} companies were looked at")
    to_search: list[tuple[str, Visit]] = []

    # 1. tag known leads; pick the companies to search
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        if client is None:
            run.notes.append("client not found")
            return run
        for domain, visit in list(by_domain.items())[:MAX_COMPANIES_PER_EVENT]:
            run.companies += 1
            signal = visit_signal(visit)
            known = (
                await db.scalars(
                    select(Lead).where(Lead.client_id == client_id, Lead.company_domain == domain)
                )
            ).all()
            for lead in known:
                if lead.status in OPEN_STATUSES:
                    lead.signals = _with_visit(lead.signals, signal)
                    run.tagged += 1
            recent = now - timedelta(days=COOLDOWN_DAYS)
            if not any(lead.created_at >= recent for lead in known):
                to_search.append((domain, visit))
        await db.commit()
        credential = await credentials.resolve_active(db, client_id, IntegrationProvider.APOLLO)
        blocked = None
        if not is_profile_complete(client):
            blocked = "profile incomplete"
        elif credential is None:
            blocked = "lead search is not set up"
        elif await budget_exhausted(db, client, now):
            blocked = "monthly budget reached"
        elif capped := await source_capped(db, client, LeadSourceKind.WEBSITE_VISITORS, now):
            blocked = capped
        profile = profile_for(client)
        known_refs = {
            r
            for r in await db.scalars(
                select(Lead.source_ref).where(
                    Lead.client_id == client_id, Lead.source_ref.is_not(None)
                )
            )
            if r
        }
    if blocked or not to_search:
        if blocked and to_search:
            run.notes.append(blocked)
        return run
    assert credential is not None

    # 2. find people at the new companies (paid enrichment), outside any transaction
    source = factory.lead_source_for(credential)
    found: list[tuple[str, Any]] = []
    for domain, visit in to_search:
        try:
            result = await source.people_at(profile, domain, PEOPLE_PER_COMPANY, known_refs)
        except ProviderAuthError:
            await credentials.mark_invalid(credential)
            run.notes.append("the lead search key was rejected")
            break
        except ProviderError as exc:
            run.notes.append(f"{domain}: {type(exc).__name__}")
            continue
        run.credits_used += result.credits_used
        signal = visit_signal(visit)
        for raw in result.leads:
            raw.signals = _with_visit(raw.signals, signal)
            if not raw.company_linkedin_url:
                raw.company_linkedin_url = visit.linkedin_url
            found.append((raw.source_ref[:255], to_lead_input(raw)))
        if result.error:
            run.notes.append(f"{domain}: {result.error}")
            if result.out_of_credits:
                break

    # 3. store
    ctx = TenantContext.system(client_id)
    async with client_session(client_id) as db:
        intake = await insert_new_leads(
            db,
            ctx,
            found,
            source=LeadSourceKind.WEBSITE_VISITORS,
            reason="visited your website",
            actor=ctx.actor,
        )
        run.created_ids = intake.created_ids
        if run.credits_used:
            db.add(
                CostRecord(
                    client_id=client_id,
                    source=LeadSourceKind.WEBSITE_VISITORS,
                    kind=CostKind.DATA_CREDIT,
                    quantity=run.credits_used,
                    cost_usd=get_settings().apollo_usd_per_credit * run.credits_used,
                    model="apollo",
                    call="website_visitors",
                )
            )
        audit.record(
            db,
            ctx,
            "visitors.handled",
            target_type="source",
            target_id="snitcher",
            details={
                "companies": run.companies,
                "tagged": run.tagged,
                "created": len(run.created_ids),
                "credits_used": run.credits_used,
            },
        )
        await db.commit()
    log.info(
        "website visitors client=%s companies=%d tagged=%d created=%d credits=%d",
        client_id,
        run.companies,
        run.tagged,
        len(run.created_ids),
        run.credits_used,
    )
    return run
