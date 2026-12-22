"""`message_sets` table (§6): one version of a lead's campaign variables.

Every write, rewrite and human edit adds a version; a row is never edited after it is
approved. ``variables`` is the flat §10.1 dict; ``qa_result`` a ``QAResult`` dump.
Push timestamps are filled by the orchestrator (or by a CSV hand-off, ``*_via`` =
``csv``) and guard double pushes. ``push_*`` columns hold the retry state: a claim
lease so two workers never push the same set at once, the failure count, the last
error and when to try again.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class MessageSet(TenantMixin, Base):
    __tablename__ = "message_sets"
    __table_args__ = (
        UniqueConstraint("lead_id", "version"),
        Index(
            "ix_message_sets_unpushed",
            "client_id",
            postgresql_where=text(
                "approved_at IS NOT NULL"
                " AND (pushed_linkedin_at IS NULL OR pushed_email_at IS NULL)"
            ),
        ),
    )

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    version: Mapped[int]
    variables: Mapped[dict[str, str]] = mapped_column(JSONB)
    qa_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    qa_passed: Mapped[bool] = mapped_column(default=False)
    # {channel: angle_used} from the writer, for analytics only (never pushed).
    angles: Mapped[dict[str, str] | None] = mapped_column(JSONB)
    created_by: Mapped[str] = mapped_column(String(100))  # system:writing | user:<id>
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_linkedin_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_email_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pushed_linkedin_via: Mapped[str | None] = mapped_column(String(20))  # heyreach | csv
    pushed_email_via: Mapped[str | None] = mapped_column(String(20))  # instantly | csv
    # The campaign it went into, so a later stop reaches it even if the mapping changed.
    pushed_linkedin_campaign_id: Mapped[str | None] = mapped_column(String(100))
    pushed_email_campaign_id: Mapped[str | None] = mapped_column(String(100))
    push_attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    push_error: Mapped[str | None] = mapped_column(String(500))
    next_push_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    push_claimed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
