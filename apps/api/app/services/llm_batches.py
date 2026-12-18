"""Submit queued Batch API jobs and apply their results (USE_OPENAI_BATCH, §7, §10.2).

- ``submit_pending``: every pending job (from ``batch_queue.queue_job``) goes into one
  OpenAI batch; the rows become `submitted` with the batch id. The OpenAI call runs
  outside any transaction.
- ``collect``: for each submitted batch that has finished, read every job's response,
  record its cost at the Batch price, and apply it exactly as the live path would:
  `structure` → ``research.store_brief``; `write` → QA and any rewrites (live) →
  ``messages.store_messages``. The job becomes `done`, or `failed` (the lead is then
  picked up again by the safety-net scan).

Cross-tenant scans use a system session; each result is applied in the client's own
session by the services it calls.
"""

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update

from app.agents.llm import (
    LLMClient,
    LLMError,
    LLMResponse,
    Source,
    cost_entries,
    parse_structured,
)
from app.agents.llm import batch as openai_batch
from app.agents.research import ResearchBrief, ResearchResult, finish_brief
from app.agents.writing import MessageDraft, read_draft
from app.core.db import client_session, system_session
from app.models.client import Client
from app.models.enums import Channel, LeadStatus
from app.models.lead import Lead
from app.models.llm_batch_job import LLMBatchJob
from app.services.costs import DbCostTracker
from app.services.messages import load_context, store_messages, write_and_check
from app.services.research import store_brief

log = logging.getLogger(__name__)

MAX_PER_BATCH = 5000
_CALL_NAME = {"structure": "research_brief", "write": "write_messages"}


async def submit_pending(*, llm: LLMClient | None = None) -> int:
    """Send all pending jobs as one batch. Returns how many were submitted."""
    async with system_session() as db:
        jobs = (
            await db.scalars(
                select(LLMBatchJob)
                .where(LLMBatchJob.status == "pending")
                .order_by(LLMBatchJob.created_at)
                .limit(MAX_PER_BATCH)
            )
        ).all()
        requests = [
            openai_batch.BatchRequest(str(j.id), j.request["model"], j.request["params"])
            for j in jobs
        ]
    if not requests:
        return 0
    try:
        batch_id = await openai_batch.submit(requests, client=llm)
    except LLMError as exc:
        log.warning("batch submit failed (%d jobs): %s", len(requests), exc)
        return 0
    async with system_session() as db:
        await db.execute(
            update(LLMBatchJob)
            .where(LLMBatchJob.id.in_([j.id for j in jobs]), LLMBatchJob.status == "pending")
            .values(status="submitted", batch_id=batch_id)
        )
        await db.commit()
    return len(requests)


@dataclass
class CollectRun:
    done: int = 0
    failed: int = 0
    # (kind, client_id, lead_id, outcome) for the task to queue the next step
    follow_ups: list[tuple[str, UUID, UUID, str]] = field(default_factory=list)


async def _apply_structure(job: LLMBatchJob, resp: LLMResponse) -> str:
    brief = parse_structured(resp, ResearchBrief, "research_brief")
    sources = [Source(url=s["url"], title=s.get("title", "")) for s in job.context["sources"]]
    brief, dropped = finish_brief(brief, sources)
    models = dict(job.context.get("models") or {})
    result = ResearchResult(
        brief=brief,
        sources=sources,
        models=models | {"batch": True},
        company_cached=bool(job.context.get("company_cached")),
        person_researched=bool(models.get("person_researched", True)),
        dropped_unsourced=dropped,
    )
    return (await store_brief(job.client_id, job.lead_id, result)).outcome


async def _apply_write(
    job: LLMBatchJob, resp: LLMResponse, costs: DbCostTracker, llm: LLMClient | None
) -> str:
    channels = [Channel(c) for c in job.context["channels"]]
    written = read_draft(parse_structured(resp, MessageDraft, "write_messages"), channels)
    async with client_session(job.client_id) as db:
        lead = await db.get(Lead, job.lead_id)
        client = await db.get(Client, job.client_id)
        if lead is None or client is None or lead.status != LeadStatus.QUALIFIED:
            return "skipped"
        ctx = await load_context(db, client, lead)
    if ctx is None:
        return "skipped"
    attempts = await write_and_check(ctx, written, costs, llm)
    return (await store_messages(job.client_id, job.lead_id, attempts)).outcome


async def _finish(job_id: UUID, status: str, error: str | None = None) -> None:
    async with system_session() as db:
        await db.execute(
            update(LLMBatchJob)
            .where(LLMBatchJob.id == job_id)
            .values(status=status, error=error[:500] if error else None)
        )
        await db.commit()


async def collect(*, llm: LLMClient | None = None, now: datetime | None = None) -> CollectRun:
    """Apply the results of every finished batch."""
    run = CollectRun()
    async with system_session() as db:
        batch_ids = (
            await db.scalars(
                select(LLMBatchJob.batch_id)
                .where(LLMBatchJob.status == "submitted", LLMBatchJob.batch_id.is_not(None))
                .distinct()
            )
        ).all()
    for batch_id in batch_ids:
        assert batch_id is not None
        try:
            current = await openai_batch.state(batch_id, client=llm)
            if not current.finished:
                continue
            items = await openai_batch.results(current, client=llm)
        except LLMError as exc:
            log.warning("batch %s: could not read results: %s", batch_id, exc)
            continue
        async with system_session() as db:
            jobs = (
                await db.scalars(
                    select(LLMBatchJob).where(
                        LLMBatchJob.batch_id == batch_id, LLMBatchJob.status == "submitted"
                    )
                )
            ).all()
            db.expunge_all()
        for job in jobs:
            item = items.get(str(job.id))
            if item is None or item.response is None:
                await _finish(job.id, "failed", (item.error if item else None) or current.status)
                run.failed += 1
                continue
            costs = DbCostTracker(job.client_id, job.lead_id)
            name = _CALL_NAME.get(job.kind, job.kind)
            await costs.record(cost_entries(item.response, name, job.request["model"], batch=True))
            try:
                if job.kind == "structure":
                    outcome = await _apply_structure(job, item.response)
                else:
                    outcome = await _apply_write(job, item.response, costs, llm)
            except LLMError as exc:
                await _finish(job.id, "failed", str(exc))
                run.failed += 1
                continue
            await _finish(job.id, "done")
            run.done += 1
            run.follow_ups.append((job.kind, job.client_id, job.lead_id, outcome))
    if run.done or run.failed:
        log.info(
            "batches collected at %s: done=%d failed=%d",
            (now or datetime.now(UTC)).isoformat(),
            run.done,
            run.failed,
        )
    return run
