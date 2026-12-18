"""Write and check a lead's messages (WRT-01–05, QA-01–04, §8.3–8.4, §10.2).

For a `qualified` lead with a research brief and no messages yet:

1. Read the lead, brief and client (then the transaction ends; no transaction stays
   open during OpenAI calls).
2. Write → QA. On a QA fail, rewrite once with the issues → QA again.
3. Store every attempt as a message-set version and move the lead to `researched`.
   Autopilot + QA passed: approve the last version and move to `approved`. Otherwise
   (copilot, or QA failed twice) the lead waits in the review queue.

LLM failures leave the lead `qualified` for a later run.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm import CostTracker, LLMClient, LLMError
from app.agents.qa import QAResult, review_messages
from app.agents.research.schemas import ResearchBrief
from app.agents.writing import (
    MessageVariables,
    WritingClient,
    WritingLead,
    variables_for,
    write_messages,
)
from app.core.db import client_session
from app.models.client import Client
from app.models.enums import Channel, ClientMode, EmailStatus, LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.research_brief import ResearchBriefRecord
from app.schemas.client import IcpProfile
from app.services.costs import DbCostTracker
from app.services.lead_status import transition
from app.services.sourcing import budget_exhausted

log = logging.getLogger(__name__)

ACTOR = "system:writing"
AUTOPILOT = "system:autopilot"
MAX_ATTEMPTS = 2  # write, then one rewrite (§8.4)


def channels_for(lead: Lead) -> list[Channel]:
    channels = []
    if lead.linkedin_url:
        channels.append(Channel.LINKEDIN)
    if lead.email and lead.email_status != EmailStatus.INVALID:
        channels.append(Channel.EMAIL)
    return channels


@dataclass(frozen=True)
class WritingContext:
    lead: WritingLead
    seller: WritingClient
    brief: ResearchBrief
    channels: list[Channel]

    @property
    def expected(self) -> tuple[str, ...]:
        return variables_for(self.channels)


async def load_context(db: AsyncSession, client: Client, lead: Lead) -> WritingContext | None:
    """Everything the agents need about one lead; None when it has no brief."""
    record = await db.scalar(
        select(ResearchBriefRecord).where(
            ResearchBriefRecord.lead_id == lead.id, ResearchBriefRecord.client_id == client.id
        )
    )
    if record is None:
        return None
    icp = IcpProfile.model_validate(client.icp or {})
    return WritingContext(
        lead=WritingLead(
            first_name=lead.first_name,
            last_name=lead.last_name,
            title=lead.title,
            company_name=lead.company_name,
        ),
        seller=WritingClient(
            name=client.name,
            offer=client.offer or "",
            brand_voice=client.brand_voice or "",
            banned_phrases=list(client.banned_phrases or []),
            pain_points=icp.pain_points,
        ),
        brief=ResearchBrief.model_validate(record.brief),
        channels=channels_for(lead),
    )


async def check(
    ctx: WritingContext,
    variables: MessageVariables,
    costs: CostTracker,
    llm: LLMClient | None = None,
) -> QAResult:
    return await review_messages(
        variables, ctx.expected, ctx.lead, ctx.seller, ctx.brief, costs=costs, client=llm
    )


async def next_version(db: AsyncSession, client_id: UUID, lead_id: UUID) -> int:
    latest = await db.scalar(
        select(func.max(MessageSet.version)).where(
            MessageSet.lead_id == lead_id, MessageSet.client_id == client_id
        )
    )
    return (latest or 0) + 1


def issue_lines(result: QAResult) -> list[str]:
    return [f"{i.variable or 'all'}: {i.type} ({i.severity}): {i.detail}" for i in result.issues]


@dataclass
class WriteRun:
    lead_id: UUID
    outcome: str  # approved | review | skipped | failed
    reason: str | None = None
    versions: int = 0


async def write_for_lead(
    client_id: UUID, lead_id: UUID, *, llm: LLMClient | None = None, now: datetime | None = None
) -> WriteRun:
    now = now or datetime.now(UTC)

    # 1. read
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id)
        client = await db.get(Client, client_id)
        if lead is None or client is None or lead.client_id != client_id:
            return WriteRun(lead_id, "skipped", "lead not found")
        if lead.status != LeadStatus.QUALIFIED:
            return WriteRun(lead_id, "skipped", f"lead is {lead.status.value}")
        if await db.scalar(select(MessageSet.id).where(MessageSet.lead_id == lead_id).limit(1)):
            return WriteRun(lead_id, "skipped", "messages already written")
        ctx = await load_context(db, client, lead)
        if ctx is None:
            return WriteRun(lead_id, "skipped", "not researched yet")
        if not ctx.channels:
            return WriteRun(lead_id, "skipped", "no usable channel")
        if await budget_exhausted(db, client, now):
            return WriteRun(lead_id, "skipped", "monthly budget reached")
        autopilot = client.mode == ClientMode.AUTOPILOT

    # 2. write → QA, rewrite once on a fail
    costs = DbCostTracker(client_id, lead_id)
    attempts: list[tuple[MessageVariables, QAResult]] = []
    try:
        for _ in range(MAX_ATTEMPTS):
            previous = attempts[-1] if attempts else None
            variables = await write_messages(
                ctx.lead,
                ctx.seller,
                ctx.brief,
                ctx.channels,
                costs=costs,
                previous=previous[0] if previous else None,
                issues=issue_lines(previous[1]) if previous else None,
                client=llm,
            )
            result = await check(ctx, variables, costs, llm)
            attempts.append((variables, result))
            if result.passed:
                break
    except LLMError as exc:
        log.warning("writing failed client=%s lead=%s: %s", client_id, lead_id, type(exc).__name__)
        return WriteRun(lead_id, "failed", type(exc).__name__)

    # 3. store versions, move the lead on
    passed = attempts[-1][1].passed
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id, with_for_update=True)
        if lead is None or lead.status != LeadStatus.QUALIFIED:
            return WriteRun(lead_id, "skipped", "lead changed while writing")
        version = await next_version(db, client_id, lead_id)
        sets = [
            MessageSet(
                client_id=client_id,
                lead_id=lead_id,
                version=version + i,
                variables=variables,
                qa_result=result.model_dump(mode="json"),
                qa_passed=result.passed,
                created_by=ACTOR,
            )
            for i, (variables, result) in enumerate(attempts)
        ]
        db.add_all(sets)
        reason = "messages written, QA passed" if passed else "messages need review: QA failed"
        await transition(db, lead, LeadStatus.RESEARCHED, reason, ACTOR)
        outcome = "review"
        if passed and autopilot:
            sets[-1].approved_by = AUTOPILOT
            sets[-1].approved_at = now
            await transition(db, lead, LeadStatus.APPROVED, "autopilot: QA passed", AUTOPILOT)
            outcome = "approved"
        await db.commit()

    log.info(
        "writing done client=%s lead=%s attempts=%d passed=%s outcome=%s",
        client_id,
        lead_id,
        len(attempts),
        passed,
        outcome,
    )
    return WriteRun(lead_id, outcome, None if passed else "QA failed twice", len(attempts))


async def leads_awaiting_messages(
    client_id: UUID, limit: int = 50, *, idle_for: timedelta | None = None
) -> list[UUID]:
    """`qualified` leads with a brief and no messages, oldest first. ``idle_for`` skips
    briefs written recently, whose writing task may still be running."""
    query = (
        select(Lead.id)
        .join(ResearchBriefRecord, ResearchBriefRecord.lead_id == Lead.id)
        .outerjoin(MessageSet, MessageSet.lead_id == Lead.id)
        .where(
            Lead.client_id == client_id,
            Lead.status == LeadStatus.QUALIFIED,
            MessageSet.id.is_(None),
        )
    )
    if idle_for is not None:
        query = query.where(ResearchBriefRecord.created_at < datetime.now(UTC) - idle_for)
    async with client_session(client_id) as db:
        rows = await db.scalars(query.order_by(Lead.created_at, Lead.id).limit(limit))
        return list(rows)
