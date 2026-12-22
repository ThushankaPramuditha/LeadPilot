"""`source_cursors` table: where each client's search at a lead source resumes.

Apollo's search is free but enrichment is paid, so each run continues from the page
the last run stopped at instead of walking past people we already have. The cursor
resets when the search itself changes (``query_hash``), e.g. after an ICP edit.
Not in ARCHITECTURE.md §6 yet (proposed).
"""

from datetime import datetime

from sqlalchemy import DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import LeadSourceKind


class SourceCursor(TenantMixin, Base):
    __tablename__ = "source_cursors"
    __table_args__ = (UniqueConstraint("client_id", "source"),)

    source: Mapped[LeadSourceKind] = mapped_column(str_enum(LeadSourceKind, "cursor_source"))
    query_hash: Mapped[str] = mapped_column(String(64))
    next_page: Mapped[int | None]  # NULL: this search has no more results
    # Sources that page by an opaque cursor (Loopster) keep it here.
    next_token: Mapped[str | None] = mapped_column(String(500))
    total_available: Mapped[int | None]
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
