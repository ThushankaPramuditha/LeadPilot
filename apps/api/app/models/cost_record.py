"""`cost_records` table (§6): one row per billable unit of work (ADM-02).

Written by the LLM layer (tokens, web searches) through a ``CostTracker`` and later
by providers (data credits, verifications). Never updated after insert.
"""

import uuid
from decimal import Decimal

from sqlalchemy import BigInteger, ForeignKey, Index, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import CostKind, LeadSourceKind


class CostRecord(TenantMixin, Base):
    __tablename__ = "cost_records"
    __table_args__ = (Index("ix_cost_records_client_id_created_at", "client_id", "created_at"),)

    # SET NULL: deleting a lead must not erase what was spent on it.
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("leads.id", ondelete="SET NULL"), index=True
    )
    # Which lead source the money was spent for: finding its leads, and every later
    # step on a lead it found. None for work that serves no single source (onboarding).
    source: Mapped[LeadSourceKind | None] = mapped_column(
        str_enum(LeadSourceKind, "cost_source"), nullable=True
    )
    kind: Mapped[CostKind] = mapped_column(str_enum(CostKind, "cost_kind"))
    quantity: Mapped[int] = mapped_column(BigInteger)  # tokens, searches, credits, checks
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    model: Mapped[str | None] = mapped_column(String(100))
    # LLM rows: which agent call (research_web, research_brief, write_messages, qa_review,
    # qa_fix, qa_trim...) and its token breakdown; cached input is billed at a discount.
    call: Mapped[str | None] = mapped_column(String(50))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cached_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
