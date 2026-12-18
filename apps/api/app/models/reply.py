"""`replies` table (§6): a lead's reply on either channel.

One row per reply webhook (``webhook_event_id`` unique, so reprocessing an event
never stores the reply twice). ``text`` is lead content: never log it. The
classification columns are filled by the reply classifier (§8.5) or a person;
``needs_review`` marks replies a person should look at (low confidence, out of office,
referral, or classification not possible). ``alerted_at`` guards the interested alert.
"""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import Date, DateTime, ForeignKey, String, Text, false
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import Channel


class Reply(TenantMixin, Base):
    __tablename__ = "replies"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    webhook_event_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("webhook_events.id", ondelete="SET NULL"), unique=True
    )
    channel: Mapped[Channel] = mapped_column(str_enum(Channel, "reply_channel"))
    text: Mapped[str] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(String(500))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    classification: Mapped[str | None] = mapped_column(String(30), index=True)
    confidence: Mapped[float | None]
    summary: Mapped[str | None] = mapped_column(String(500))
    classified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    classified_by: Mapped[str | None] = mapped_column(String(100))  # system:classifier | user:<id>
    needs_review: Mapped[bool] = mapped_column(default=False, server_default=false())
    alerted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    follow_up_date: Mapped[date | None] = mapped_column(Date)
    referral: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
