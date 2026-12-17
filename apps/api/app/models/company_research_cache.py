"""`company_research_cache` table (§6): public-web notes per company domain, 7-day TTL.

Global (no client_id, no RLS): the notes describe a company from public sources and
hold nothing about any client or lead, so every client reuses them (RES-03).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CompanyResearchCache(Base):
    __tablename__ = "company_research_cache"

    company_domain: Mapped[str] = mapped_column(String(253), unique=True)
    notes: Mapped[str] = mapped_column(Text)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
