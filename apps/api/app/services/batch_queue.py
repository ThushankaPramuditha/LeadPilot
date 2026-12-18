"""Queue structured OpenAI requests for the Batch API (USE_OPENAI_BATCH, §7, §10.2).

The research and writing services call ``queue_job`` instead of making the call live;
``services/llm_batches.py`` submits the queued jobs and applies their results. A lead
with an active (pending or submitted) job is skipped by the live path and the
safety-net scans (``no_active_job``).
"""

from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import client_session
from app.models.lead import Lead
from app.models.llm_batch_job import ACTIVE, LLMBatchJob


def no_active_job() -> ColumnElement[bool]:
    """Filter for lead queries: the lead has no pending or submitted batch job."""
    return ~exists().where(LLMBatchJob.lead_id == Lead.id, LLMBatchJob.status.in_(ACTIVE))


async def has_active_job(db: AsyncSession, lead_id: UUID) -> bool:
    found = await db.scalar(
        select(LLMBatchJob.id)
        .where(LLMBatchJob.lead_id == lead_id, LLMBatchJob.status.in_(ACTIVE))
        .limit(1)
    )
    return found is not None


async def queue_job(
    client_id: UUID,
    lead_id: UUID,
    kind: str,
    model: str,
    params: dict[str, Any],
    *,
    context: dict[str, Any],
) -> None:
    async with client_session(client_id) as db:
        if await has_active_job(db, lead_id):
            return  # another run queued it first
        db.add(
            LLMBatchJob(
                client_id=client_id,
                lead_id=lead_id,
                kind=kind,
                status="pending",
                request={"model": model, "params": params},
                context=context,
            )
        )
        await db.commit()
