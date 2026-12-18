"""`suppressions` table (§6). client_id NULL = global row (platform-managed).

Each row suppresses exactly one of: an email, a whole domain, or a LinkedIn URL.
"""

import uuid

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import SuppressionReason


class Suppression(Base):
    __tablename__ = "suppressions"
    __table_args__ = (
        CheckConstraint("num_nonnulls(email, domain, linkedin_url) = 1", name="one_target"),
        UniqueConstraint(
            "client_id", "email", "domain", "linkedin_url", postgresql_nulls_not_distinct=True
        ),
    )

    client_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("clients.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str | None] = mapped_column(String(320), index=True)
    domain: Mapped[str | None] = mapped_column(String(253), index=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500), index=True)
    reason: Mapped[SuppressionReason] = mapped_column(
        str_enum(SuppressionReason, "suppression_reason")
    )
