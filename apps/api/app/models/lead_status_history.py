"""`lead_status_history` table (§6): one row per status change, written by transition()."""

import uuid

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import LeadStatus


class LeadStatusHistory(TenantMixin, Base):
    __tablename__ = "lead_status_history"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    # NULL on the creation row (lead created directly in `new`).
    from_status: Mapped[LeadStatus | None] = mapped_column(
        str_enum(LeadStatus, "history_from_status")
    )
    to_status: Mapped[LeadStatus] = mapped_column(str_enum(LeadStatus, "history_to_status"))
    reason: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(100))  # "system", "user:<id>", "agent:<name>"
