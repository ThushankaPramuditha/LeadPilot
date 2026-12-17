"""`message_sets` table (§6): one version of a lead's campaign variables.

Every write, rewrite and human edit adds a version; a row is never edited after it is
approved. ``variables`` is the flat §10.1 dict; ``qa_result`` a ``QAResult`` dump.
Push timestamps are filled by the orchestrator (milestone 8) and guard double pushes.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class MessageSet(TenantMixin, Base):
    __tablename__ = "message_sets"
    __table_args__ = (UniqueConstraint("lead_id", "version"),)

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int]
    variables: Mapped[dict[str, str]] = mapped_column(JSONB)
    qa_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    qa_passed: Mapped[bool] = mapped_column(default=False)
    created_by: Mapped[str] = mapped_column(String(100))  # system:writing | user:<id>
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_linkedin_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_email_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
