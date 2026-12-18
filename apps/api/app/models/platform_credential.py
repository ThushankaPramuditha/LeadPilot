"""`platform_credentials` table (§9): the platform's own provider keys.

One key per provider, set by a platform admin and used for every client that has no
key of its own (``services/credentials.py``). Global by design (no client_id, no RLS):
it is read only through the system session, and the key is envelope-encrypted with a
platform context, so it never decrypts as a client's key. Keys are never returned.
"""

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, str_enum
from app.models.enums import IntegrationProvider, IntegrationStatus


class PlatformCredential(Base):
    __tablename__ = "platform_credentials"

    provider: Mapped[IntegrationProvider] = mapped_column(
        str_enum(IntegrationProvider, "platform_provider"), unique=True
    )
    api_key_encrypted: Mapped[str] = mapped_column(Text)
    # HeyReach / Instantly: one secret for the platform workspace's webhooks.
    webhook_secret_hash: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[IntegrationStatus] = mapped_column(
        str_enum(IntegrationStatus, "platform_key_status"),
        default=IntegrationStatus.PENDING,
    )
