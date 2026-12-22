"""`clients` table (§6): one row per subscribing business."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import ClientMode


class Client(Base):
    __tablename__ = "clients"

    name: Mapped[str] = mapped_column(String(200))
    # The package the client pays for (``services/plans.py``). None: no plan, the limits
    # below are set by hand. On a plan, the plan sets quota, budget and AI models.
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("plans.id", ondelete="RESTRICT"), index=True
    )
    mode: Mapped[ClientMode] = mapped_column(
        str_enum(ClientMode, "client_mode"), default=ClientMode.COPILOT
    )
    offer: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(255))  # domain, e.g. acme.com
    icp: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    brand_voice: Mapped[str | None] = mapped_column(Text)
    banned_phrases: Mapped[list[str]] = mapped_column(JSONB, default=list)
    score_threshold: Mapped[int] = mapped_column(default=60)
    monthly_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # New leads to source per day (SRC-05). 0 = sourcing off, so no credits are spent
    # until the client opts in.
    daily_lead_quota: Mapped[int] = mapped_column(default=0, server_default="0")
    # AI model per pipeline step ({research, structure, writing, qa}: model id), chosen
    # in Settings. A missing step uses the .env model (§7, §15).
    ai_models: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict, server_default="{}")
    # When the client pressed Start: sourcing runs (now, then daily) only from then on.
    # NULL: not started yet, or paused.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Competitor engagement (services.competitors): when the AI last looked for
    # competitors and on which profile, and when their posts were last checked.
    competitors_found_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    competitors_profile_hash: Mapped[str | None] = mapped_column(String(64))
    engagers_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
