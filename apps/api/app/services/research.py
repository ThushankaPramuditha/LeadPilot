"""Research one `qualified` lead and store its brief (RES-01–05, §8.2, §10.2).

1. Read the lead (must be `qualified`, without a brief) and the client; stop if the
   monthly budget is reached. The transaction then ends: no transaction stays open
   during OpenAI calls.
2. Run the research agent (company notes cached per domain for all clients). With
   USE_OPENAI_BATCH the web research still runs now, and the structuring request is
   queued for the Batch API instead (``services/llm_batches.py`` stores the brief).
3. Store the brief (``store_brief``). A do-not-contact flag rejects the lead;
   otherwise it stays `qualified` until the writing step creates its message set (§6.1).

LLM failures leave the lead untouched for a later run.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.agents.llm import LLMClient, LLMError, Source, use_models
from app.agents.research import (
    ClientBrief,
    CompanyNotes,
    LeadFacts,
    ResearchResult,
    gather_notes,
    models_used,
    structure_request,
)
from app.agents.research import research_lead as run_agent
from app.config import get_settings
from app.core.db import client_session, system_session
from app.models.client import Client
from app.models.company_research_cache import CompanyResearchCache
from app.models.enums import LeadStatus
from app.models.lead import Lead
from app.models.research_brief import ResearchBriefRecord
from app.schemas.client import IcpProfile
from app.services.batch_queue import has_active_job, no_active_job, queue_job
from app.services.company_signals import add_company_signals
from app.services.costs import DbCostTracker
from app.services.free_email import find_free_email
from app.services.lead_status import transition
from app.services.source_performance import source_capped
from app.services.sourcing import budget_exhausted

log = logging.getLogger(__name__)

ACTOR = "system:research"


class DbCompanyCache:
    """``CompanyCache`` on ``company_research_cache`` (global, so a system session)."""

    def __init__(self, now: datetime | None = None) -> None:
        self._now = now

    def _clock(self) -> datetime:
        return self._now or datetime.now(UTC)

    async def get(self, domain: str) -> CompanyNotes | None:
        async with system_session() as db:
            row = await db.scalar(
                select(CompanyResearchCache).where(
                    CompanyResearchCache.company_domain == domain,
                    CompanyResearchCache.expires_at > self._clock(),
                )
            )
        if row is None:
            return None
        return CompanyNotes(
            notes=row.notes, sources=[Source(url=s["url"], title=s["title"]) for s in row.sources]
        )

    async def put(self, domain: str, notes: CompanyNotes) -> None:
        values = {
            "company_domain": domain,
            "notes": notes.notes,
            "sources": [{"url": s.url, "title": s.title} for s in notes.sources],
            "expires_at": self._clock() + timedelta(days=get_settings().research_cache_ttl_days),
        }
        stmt = insert(CompanyResearchCache).values(values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[CompanyResearchCache.company_domain],
            set_={k: stmt.excluded[k] for k in ("notes", "sources", "expires_at")},
        )
        async with system_session() as db:
            await db.execute(stmt)
            await db.commit()


@dataclass
class ResearchRun:
    lead_id: UUID
    outcome: str  # researched | rejected | queued (Batch API) | skipped | failed
    reason: str | None = None


def _full_name(lead: Lead) -> str:
    return " ".join(p for p in (lead.first_name, lead.last_name) if p) or "(name unknown)"


def client_brief(client: Client) -> ClientBrief:
    icp = IcpProfile.model_validate(client.icp or {})
    ideal = icp.description or ", ".join([*icp.titles, *icp.industries])
    return ClientBrief(
        name=client.name,
        offer=client.offer or "",
        ideal_customer=ideal,
        pain_points=icp.pain_points,
    )


async def research_lead(
    client_id: UUID,
    lead_id: UUID,
    *,
    llm: LLMClient | None = None,
    now: datetime | None = None,
) -> ResearchRun:
    now = now or datetime.now(UTC)

    # 1. read
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id)
        client = await db.get(Client, client_id)
        if lead is None or client is None or lead.client_id != client_id:
            return ResearchRun(lead_id, "skipped", "lead not found")
        if lead.status != LeadStatus.QUALIFIED:
            return ResearchRun(lead_id, "skipped", f"lead is {lead.status.value}")
        has_brief = await db.scalar(
            select(ResearchBriefRecord.id).where(ResearchBriefRecord.lead_id == lead_id)
        )
        if has_brief:
            return ResearchRun(lead_id, "skipped", "already researched")
        if await has_active_job(db, lead_id):
            return ResearchRun(lead_id, "skipped", "waiting for an OpenAI batch")
        if await budget_exhausted(db, client, now):
            return ResearchRun(lead_id, "skipped", "monthly budget reached")
        if capped := await source_capped(db, client, lead.source, now):
            return ResearchRun(lead_id, "skipped", capped)
        facts = LeadFacts(
            full_name=_full_name(lead),
            title=lead.title,
            company_name=lead.company_name,
            company_domain=lead.company_domain,
            linkedin_url=lead.linkedin_url,
            location=lead.location,
            icp_score=lead.icp_score,
        )
        seller = client_brief(client)
        models = dict(client.ai_models or {})

    # 2. a free work email first (Loopster), then company signals (funding, LinkedIn
    #    posts) and a paid email lookup when still needed, when a Monid key is set; the
    #    writer gets the signals with the brief (services.messages.with_signals)
    await find_free_email(client_id, lead_id)
    await add_company_signals(client_id, lead_id, now=now)

    # 3. research, outside any transaction, with the client's model choices
    costs = DbCostTracker(client_id, lead_id)
    cache = DbCompanyCache(now)
    try:
        with use_models(models):
            if get_settings().use_openai_batch:
                notes = await gather_notes(facts, seller, costs=costs, cache=cache, client=llm)
                model, params = structure_request(facts, seller, notes)
                await queue_job(
                    client_id,
                    lead_id,
                    "structure",
                    model,
                    params,
                    context={
                        "sources": [{"url": s.url, "title": s.title} for s in notes.sources],
                        "models": models_used(notes),
                        "company_cached": notes.company_cached,
                    },
                )
                return ResearchRun(lead_id, "queued", "structuring in an OpenAI batch")
            result = await run_agent(facts, seller, costs=costs, cache=cache, client=llm)
    except LLMError as exc:
        log.warning("research failed client=%s lead=%s: %s", client_id, lead_id, type(exc).__name__)
        return ResearchRun(lead_id, "failed", type(exc).__name__)
    return await store_brief(client_id, lead_id, result)


async def store_brief(client_id: UUID, lead_id: UUID, result: ResearchResult) -> ResearchRun:
    """Step 3: save the brief; a do-not-contact flag rejects the lead."""
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id, with_for_update=True)
        if lead is None or lead.status != LeadStatus.QUALIFIED:
            return ResearchRun(lead_id, "skipped", "lead changed during research")
        stmt = insert(ResearchBriefRecord).values(
            client_id=client_id,
            lead_id=lead_id,
            brief=result.brief.model_dump(mode="json"),
            sources=[{"url": s.url, "title": s.title} for s in result.sources],
            models=result.models | {"company_cached": result.company_cached},
        )
        await db.execute(stmt.on_conflict_do_nothing(index_elements=["lead_id"]))
        flags = result.brief.do_not_contact_flags
        if flags:
            reasons = ", ".join(sorted({f.reason for f in flags}))
            await transition(db, lead, LeadStatus.REJECTED, f"do not contact: {reasons}", ACTOR)
        await db.commit()

    log.info(
        "research done client=%s lead=%s flags=%d dropped=%d cached=%s person=%s",
        client_id,
        lead_id,
        len(flags),
        result.dropped_unsourced,
        result.company_cached,
        result.person_researched,
    )
    if flags:
        return ResearchRun(lead_id, "rejected", reasons)
    return ResearchRun(lead_id, "researched")


async def leads_awaiting_research(
    client_id: UUID, limit: int = 50, *, idle_for: timedelta | None = None
) -> list[UUID]:
    """`qualified` leads without a brief, oldest first. ``idle_for`` skips leads that
    changed recently, whose research may still be running."""
    query = (
        select(Lead.id)
        .outerjoin(ResearchBriefRecord, ResearchBriefRecord.lead_id == Lead.id)
        .where(
            Lead.client_id == client_id,
            Lead.status == LeadStatus.QUALIFIED,
            ResearchBriefRecord.id.is_(None),
            no_active_job(),
        )
    )
    if idle_for is not None:
        query = query.where(Lead.updated_at < datetime.now(UTC) - idle_for)
    async with client_session(client_id) as db:
        rows = await db.scalars(query.order_by(Lead.created_at, Lead.id).limit(limit))
        return list(rows)
