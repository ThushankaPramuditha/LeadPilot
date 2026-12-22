"""Competitors of a client, found by AI from its profile, and the competitor LinkedIn
posts already checked for engagers (never paid for twice). Not in ARCHITECTURE.md §6
yet (proposed)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class Competitor(TenantMixin, Base):
    __tablename__ = "competitors"
    __table_args__ = (UniqueConstraint("client_id", "slug", name="uq_competitors_client_slug"),)

    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str | None] = mapped_column(String(255))
    linkedin_url: Mapped[str] = mapped_column(Text)
    slug: Mapped[str] = mapped_column(String(100))  # the LinkedIn company page slug
    reason: Mapped[str | None] = mapped_column(Text)  # why the AI picked it
    confidence: Mapped[str] = mapped_column(String(16))  # high | medium | low
    followers: Mapped[int | None]
    # Removed by a person: never used or suggested again for this client.
    removed: Mapped[bool] = mapped_column(default=False)
    found_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Its engagers so far: leads created, and leads that passed the checks. When too few
    # fit, it is paused automatically (paused_reason) and its posts are not checked.
    leads_found: Mapped[int] = mapped_column(default=0, server_default="0")
    leads_qualified: Mapped[int] = mapped_column(default=0, server_default="0")
    paused_reason: Mapped[str | None] = mapped_column(Text)


class CompetitorPost(TenantMixin, Base):
    __tablename__ = "competitor_posts"
    __table_args__ = (
        UniqueConstraint("client_id", "post_url", name="uq_competitor_posts_client_url"),
    )

    competitor_id: Mapped[UUID] = mapped_column(
        ForeignKey("competitors.id", ondelete="CASCADE"), index=True
    )
    post_url: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    engagers: Mapped[int] = mapped_column(default=0)  # people who reacted or commented
