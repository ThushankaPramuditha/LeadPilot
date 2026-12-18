"""`integrations` table (§6). Keys are envelope-encrypted and never returned by the API."""

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import IntegrationProvider, IntegrationStatus


class Integration(TenantMixin, Base):
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("client_id", "provider"),)

    provider: Mapped[IntegrationProvider] = mapped_column(
        str_enum(IntegrationProvider, "integration_provider")
    )
    api_key_encrypted: Mapped[str] = mapped_column(Text)
    webhook_secret_hash: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[IntegrationStatus] = mapped_column(
        str_enum(IntegrationStatus, "integration_status"), default=IntegrationStatus.PENDING
    )
