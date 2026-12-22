"""`sales_nav_orders` table: Sales Navigator searches a client sent to be turned into
leads (run cookieless at Vayne). Polled until final, then the CSV becomes leads.
Not in ARCHITECTURE.md §6 yet (proposed)."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class SalesNavOrder(TenantMixin, Base):
    __tablename__ = "sales_nav_orders"

    search_url: Mapped[str] = mapped_column(Text)
    limit: Mapped[int]
    created_by: Mapped[UUID | None]  # the user who started it
    provider_order_id: Mapped[str | None] = mapped_column(String(100))
    # pending (not sent yet) | queued … completed | failed | cancelled | imported
    status: Mapped[str] = mapped_column(String(32))
    scraped: Mapped[int] = mapped_column(default=0)
    leads_created: Mapped[int] = mapped_column(default=0)
    duplicates: Mapped[int] = mapped_column(default=0)
    credits_charged: Mapped[int | None]
    error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
