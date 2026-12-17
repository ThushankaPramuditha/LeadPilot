"""`research_briefs` table (§6): the research agent's brief for one lead.

One row per lead; researching again replaces it. ``brief`` is a ``ResearchBrief``
dump, ``sources`` the URLs the searches returned, ``models`` which models wrote it.
"""

import uuid
from typing import Any

from sqlalchemy import ForeignKey
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class ResearchBriefRecord(TenantMixin, Base):
    __tablename__ = "research_briefs"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), unique=True
    )
    brief: Mapped[dict[str, Any]] = mapped_column(JSONB)
    sources: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    models: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
