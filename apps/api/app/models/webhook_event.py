"""`webhook_events` table (§6, §10.5): every provider event as received.

Stored before any processing; ``dedupe_key`` (unique) makes a provider's repeated
delivery a no-op. ``kind`` is the normalised event (``services.webhook_events``);
``processed_at`` is set once every effect, including cross-channel stops, is done.
``attempts`` / ``error`` hold the retry state for ``process_stale_webhook_events``.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import IntegrationProvider


class WebhookEvent(TenantMixin, Base):
    __tablename__ = "webhook_events"

    provider: Mapped[IntegrationProvider] = mapped_column(
        str_enum(IntegrationProvider, "webhook_provider")
    )
    event_type: Mapped[str] = mapped_column(String(100))  # as the provider sent it
    kind: Mapped[str] = mapped_column(String(30))  # reply | bounce | unsubscribe | ...
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("leads.id", ondelete="SET NULL"), index=True
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(String(500))
