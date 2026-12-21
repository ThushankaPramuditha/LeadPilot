"""`leads` table (§6). Status changes only through services.lead_status.transition."""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import EmailStatus, LeadSourceKind, LeadStatus


class Lead(TenantMixin, Base):
    __tablename__ = "leads"
    # NULLs are distinct in PostgreSQL, so these only apply where the value is set.
    __table_args__ = (
        UniqueConstraint("client_id", "email"),
        UniqueConstraint("client_id", "linkedin_url"),
        # Sourcing skips people already stored before paying to enrich them.
        Index("ix_leads_client_id_source_ref", "client_id", "source_ref"),
    )

    first_name: Mapped[str | None] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str | None] = mapped_column(String(200))
    company_name: Mapped[str | None] = mapped_column(String(200))
    company_domain: Mapped[str | None] = mapped_column(String(253), index=True)
    email: Mapped[str | None] = mapped_column(String(320))  # normalised: lowercase
    email_status: Mapped[EmailStatus] = mapped_column(
        str_enum(EmailStatus, "email_status"), default=EmailStatus.UNKNOWN
    )
    linkedin_url: Mapped[str | None] = mapped_column(String(500))  # normalised (services.urls)
    company_linkedin_url: Mapped[str | None] = mapped_column(String(500))  # the company's page
    # HeyReach's id for this person (``leadMemberId``), learnt from its webhooks.
    heyreach_member_id: Mapped[str | None] = mapped_column(String(100))

    # Scoring inputs (§8.6). Not listed in §6's key columns; needed by services/scoring.py.
    seniority: Mapped[str | None] = mapped_column(String(50))
    industry: Mapped[str | None] = mapped_column(String(100))
    company_size: Mapped[int | None]
    location: Mapped[str | None] = mapped_column(String(200))

    source: Mapped[LeadSourceKind] = mapped_column(str_enum(LeadSourceKind, "lead_source"))
    source_ref: Mapped[str | None] = mapped_column(String(255))
    icp_score: Mapped[int | None]
    # Why this lead now, e.g. [{"kind": "hiring", "text": "Hiring: SDR", "date": "2026-12-12",
    # "url": "..."}] (schemas.lead.LeadSignal).
    signals: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)

    status: Mapped[LeadStatus] = mapped_column(
        str_enum(LeadStatus, "lead_status"), default=LeadStatus.NEW, index=True
    )
    status_reason: Mapped[str | None] = mapped_column(Text)
    rejected_reason: Mapped[str | None] = mapped_column(Text)
    last_contacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
