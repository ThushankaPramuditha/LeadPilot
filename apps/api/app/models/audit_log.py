"""`audit_log` table (SEC-05): who changed what, per client. Append-only.

Not in ARCHITECTURE.md §6 yet; added on request (§11 requires audit rows). Rows are
written in the same transaction as the change they describe, so a change is never
committed without its audit row. Updates are blocked by a database trigger.
``details`` must never hold secrets, API keys or message/reply text.
"""

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin


class AuditLog(TenantMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_client_id_created_at", "client_id", "created_at"),)

    # SET NULL: removing a user must not remove the record of what they did.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor: Mapped[str] = mapped_column(String(100))  # "user:<id>", "system", "agent:<name>"
    action: Mapped[str] = mapped_column(String(100))  # e.g. "integration.saved"
    target_type: Mapped[str | None] = mapped_column(String(50))
    target_id: Mapped[str | None] = mapped_column(String(100))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
