"""`llm_batch_jobs` table (§7, §10.2): one structured OpenAI request waiting in, or
finished by, the Batch API (USE_OPENAI_BATCH).

A row is `pending` until ``submit_llm_batches`` sends it with others as one batch
(`submitted`, with ``batch_id``); ``collect_llm_batches`` applies the result and marks
it `done` or `failed`. A lead with a pending or submitted job is not picked up again
by the live path. ``request`` is the full request body (model + params); ``context``
holds what the result handler needs (e.g. research sources).
"""

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin

KINDS = ("structure", "write")
STATUSES = ("pending", "submitted", "done", "failed")
ACTIVE = ("pending", "submitted")


class LLMBatchJob(TenantMixin, Base):
    __tablename__ = "llm_batch_jobs"
    __table_args__ = (
        Index(
            "ix_llm_batch_jobs_active",
            "status",
            "batch_id",
            postgresql_where=text("status IN ('pending', 'submitted')"),
        ),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(20))  # structure | write
    status: Mapped[str] = mapped_column(String(20), default="pending")
    request: Mapped[dict[str, Any]] = mapped_column(JSONB)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    batch_id: Mapped[str | None] = mapped_column(String(100))
    error: Mapped[str | None] = mapped_column(String(500))
