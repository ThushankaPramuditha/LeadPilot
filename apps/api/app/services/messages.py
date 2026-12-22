"""Write and check a lead's messages (WRT-01–05, QA-01–04, §8.3–8.4, §10.2).

For a `qualified` lead with a research brief and no messages yet:

1. Read the lead, brief and client (then the transaction ends; no transaction stays
   open during OpenAI calls).
2. Write → QA (``write_and_check``). QA trims anything over a length limit and
   rewrites single sentences with unsupported claims itself. A critical issue it
   leaves sends the draft back to the writer with QA's issues (only the channels
   that failed), then QA checks again: at most MAX_REWRITES times, and it stops
   early when a rewrite leaves the same problems. With USE_OPENAI_BATCH the first
   writing request is queued for the Batch API instead (``services/llm_batches.py``
   then runs this same QA and rewrite loop live).
3. Store every attempt as a message-set version, the last one final, and move the
   lead to `researched` (``store_messages``). Autopilot + QA passed: approve it and
   move to `approved`. Otherwise (copilot, or a critical issue still left after the
   rewrites) the lead waits in the review queue; nothing is sent.

LLM failures leave the lead `qualified` for a later run.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm import CostTracker, LLMClient, LLMError, use_models
from app.agents.qa import QAOutcome, review_messages
from app.agents.qa.schemas import QAIssue, open_criticals
from app.agents.research.schemas import RecentEvent, ResearchBrief
from app.agents.writing import (
    MessageVariables,
    WritingClient,
    WritingLead,
    WrittenMessages,
    rewrite_messages,
    variables_for,
    write_messages,
    writing_request,
)
from app.agents.writing.schemas import CHANNEL_VARIABLES
from app.config import get_settings
from app.core.db import client_session
from app.models.client import Client
from app.models.enums import Channel, ClientMode, EmailStatus, LeadStatus
from app.models.lead import Lead
from app.models.message_set import MessageSet
from app.models.research_brief import ResearchBriefRecord
from app.schemas.client import IcpProfile
from app.services import plans
from app.services.batch_queue import has_active_job, no_active_job, queue_job
from app.services.costs import DbCostTracker
from app.services.lead_status import transition
from app.services.sourcing import budget_exhausted

log = logging.getLogger(__name__)

ACTOR = "system:writing"
TEAM_ONLY_SIGNALS = frozenset({"visit", "engaged"})
MAX_REWRITES = 2  # QA fail → the writer rewrites with QA's issues → QA again
AUTOPILOT = "system:autopilot"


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
    models: dict[str, str] = field(default_factory=dict)  # the client's AI model choices

    @property
    def expected(self) -> tuple[str, ...]:
        return variables_for(self.channels)


def with_signals(brief: ResearchBrief, signals: list[dict[str, Any]] | None) -> ResearchBrief:
    """The lead's signals (e.g. its company is hiring for a role) as the first recent
    events of the brief: the writer may open with them, and QA checks every claim
    against the brief, so a signal the lead does not have is caught like any fact."""
    if not signals:
        return brief
    events = [
        RecentEvent(
            fact=str(s.get("text") or ""),
            date=str(s.get("date") or ""),
            source_url=str(s.get("url") or ""),
        )
        for s in signals
        # Team-only signals: a message never says we saw them on the site, or that they
        # engaged with a competitor's post.
        if s.get("text") and s.get("kind") not in TEAM_ONLY_SIGNALS
    ]
    return brief.model_copy(update={"recent_events": [*events, *brief.recent_events]})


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
    allowed = await plans.allowed_channels(db, client)  # None: no plan, every channel
    channels = [c for c in channels_for(lead) if allowed is None or c in allowed]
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
            ideal_customer=icp.description or ", ".join([*icp.titles, *icp.industries]),
        ),
        brief=with_signals(ResearchBrief.model_validate(record.brief), lead.signals),
        channels=channels,
        models=dict(client.ai_models or {}),
    )


async def check(
    ctx: WritingContext,
    variables: MessageVariables,
    costs: CostTracker,
    llm: LLMClient | None = None,
    *,
    fix: bool = True,
) -> QAOutcome:
    """QA for one lead's messages, on the client's QA model. ``fix=False`` (human edits)
    never changes the text."""
    with use_models(ctx.models):
        return await review_messages(
            variables,
            ctx.expected,
            ctx.lead,
            ctx.seller,
            ctx.brief,
            costs=costs,
            client=llm,
            fix=fix,
        )


@dataclass(frozen=True)
class Attempt:
    """One draft and what QA made of it."""

    written: WrittenMessages
    outcome: QAOutcome  # outcome.variables: the text after QA's own fixes


def _issue_line(issue: QAIssue) -> str:
    where = issue.variable or "all messages"
    line = f"{where} ({issue.type}): {issue.detail}"
    return f'{line}. Sentence: "{issue.sentence}"' if issue.sentence else line


def _failing_channels(issues: list[QAIssue], channels: list[Channel]) -> list[Channel]:
    """The channels whose messages have a problem; an issue on no one variable is all."""
    failing = {
        c for i in issues for c in channels if not i.variable or i.variable in CHANNEL_VARIABLES[c]
    }
    return [c for c in channels if c in failing] or list(channels)


def _problems(issues: list[QAIssue]) -> set[tuple[str, str]]:
    return {(i.variable, i.type) for i in issues}


async def write_and_check(
    ctx: WritingContext,
    written: WrittenMessages,
    costs: CostTracker,
    llm: LLMClient | None = None,
) -> list[Attempt]:
    """QA the draft; on a critical issue QA could not fix, send it back to the writer
    with the issues and QA the rewrite, at most MAX_REWRITES times. The last attempt
    is the final one."""
    attempts = [Attempt(written, await check(ctx, written.variables, costs, llm))]
    while not attempts[-1].outcome.result.passed and len(attempts) <= MAX_REWRITES:
        last = attempts[-1]
        left = open_criticals(last.outcome.result.issues)
        channels = _failing_channels(left, ctx.channels)
        names = variables_for(channels)
        previous = {k: v for k, v in last.outcome.variables.items() if k in names}
        with use_models(ctx.models):
            rewritten = await rewrite_messages(
                ctx.lead,
                ctx.seller,
                ctx.brief,
                channels,
                previous,
                [_issue_line(i) for i in left],
                costs=costs,
                client=llm,
            )
        merged = WrittenMessages(
            {**last.outcome.variables, **rewritten.variables},
            {**last.written.angles, **rewritten.angles},
        )
        attempts.append(Attempt(merged, await check(ctx, merged.variables, costs, llm)))
        now_left = open_criticals(attempts[-1].outcome.result.issues)
        if now_left and _problems(now_left) == _problems(left):
            break  # no progress: the writer cannot fix it; a person decides
    return attempts


async def next_version(db: AsyncSession, client_id: UUID, lead_id: UUID) -> int:
    latest = await db.scalar(
        select(func.max(MessageSet.version)).where(
            MessageSet.lead_id == lead_id, MessageSet.client_id == client_id
        )
    )
    return (latest or 0) + 1


@dataclass
class WriteRun:
    lead_id: UUID
    outcome: str  # approved | review | queued (Batch API) | skipped | failed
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
        if await has_active_job(db, lead_id):
            return WriteRun(lead_id, "skipped", "waiting for an OpenAI batch")
        ctx = await load_context(db, client, lead)
        if ctx is None:
            return WriteRun(lead_id, "skipped", "not researched yet")
        if not ctx.channels:
            return WriteRun(lead_id, "skipped", "no usable channel")
        if await budget_exhausted(db, client, now):
            return WriteRun(lead_id, "skipped", "monthly budget reached")

    # 2. write → QA → (rewrite → QA) at most MAX_REWRITES times
    costs = DbCostTracker(client_id, lead_id)
    try:
        with use_models(ctx.models):
            if get_settings().use_openai_batch:
                model, params = writing_request(ctx.lead, ctx.seller, ctx.brief, ctx.channels)
                await queue_job(
                    client_id,
                    lead_id,
                    "write",
                    model,
                    params,
                    context={"channels": [c.value for c in ctx.channels]},
                )
                return WriteRun(lead_id, "queued", "writing in an OpenAI batch")
            written = await write_messages(
                ctx.lead, ctx.seller, ctx.brief, ctx.channels, costs=costs, client=llm
            )
        attempts = await write_and_check(ctx, written, costs, llm)
    except LLMError as exc:
        log.warning("writing failed client=%s lead=%s: %s", client_id, lead_id, type(exc).__name__)
        return WriteRun(lead_id, "failed", type(exc).__name__)
    return await store_messages(client_id, lead_id, attempts, now=now)


async def store_messages(
    client_id: UUID,
    lead_id: UUID,
    attempts: list[Attempt],
    *,
    now: datetime | None = None,
) -> WriteRun:
    """Step 3: one version per attempt (the last is final); approve it on autopilot."""
    now = now or datetime.now(UTC)
    result = attempts[-1].outcome.result
    rewrites = len(attempts) - 1
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id, with_for_update=True)
        client = await db.get(Client, client_id)
        if lead is None or client is None or lead.status != LeadStatus.QUALIFIED:
            return WriteRun(lead_id, "skipped", "lead changed while writing")
        version = await next_version(db, client_id, lead_id)
        for n, attempt in enumerate(attempts):
            message_set = MessageSet(
                client_id=client_id,
                lead_id=lead_id,
                version=version + n,
                variables=attempt.outcome.variables,
                qa_result=attempt.outcome.result.model_dump(mode="json"),
                qa_passed=attempt.outcome.result.passed,
                angles=attempt.written.angles or None,
                created_by=ACTOR,
            )
            db.add(message_set)
        after = f" after {rewrites} rewrite{'s' if rewrites > 1 else ''}" if rewrites else ""
        reason = (
            f"messages written, QA passed{after}"
            if result.passed
            else f"messages need review: QA found a critical issue{after}"
        )
        await transition(db, lead, LeadStatus.RESEARCHED, reason, ACTOR)
        run_outcome = "review"
        if result.passed and client.mode == ClientMode.AUTOPILOT:
            message_set.approved_by = AUTOPILOT
            message_set.approved_at = now
            await transition(db, lead, LeadStatus.APPROVED, "autopilot: QA passed", AUTOPILOT)
            run_outcome = "approved"
        await db.commit()

    log.info(
        "writing done client=%s lead=%s passed=%s rewrites=%d trimmed=%d fixed=%d outcome=%s",
        client_id,
        lead_id,
        result.passed,
        rewrites,
        len(result.trimmed),
        result.fixed,
        run_outcome,
    )
    return WriteRun(
        lead_id,
        run_outcome,
        None if result.passed else f"QA found a critical issue{after}",
        len(attempts),
    )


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
            no_active_job(),
        )
    )
    if idle_for is not None:
        query = query.where(ResearchBriefRecord.created_at < datetime.now(UTC) - idle_for)
    async with client_session(client_id) as db:
        rows = await db.scalars(query.order_by(Lead.created_at, Lead.id).limit(limit))
        return list(rows)
