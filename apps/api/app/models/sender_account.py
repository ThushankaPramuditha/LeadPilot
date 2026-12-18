"""`sender_accounts` table: a client's LinkedIn accounts and inboxes, connected to the
sending tools (HeyReach, Instantly) from onboarding.

No password is stored here or anywhere in LeadPilot: the client's login goes straight
to the provider, which keeps the session. A row only says which account it is and
whether it is connected. How many a client may have is set by its plan.
"""

from sqlalchemy import String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import Channel, SenderStatus


class SenderAccount(TenantMixin, Base):
    __tablename__ = "sender_accounts"
    __table_args__ = (UniqueConstraint("client_id", "channel", "address"),)

    channel: Mapped[Channel] = mapped_column(str_enum(Channel, "sender_channel"))
    # LinkedIn: the login email; email: the inbox address (lowercase).
    address: Mapped[str] = mapped_column(String(320))
    # HeyReach account id (LinkedIn); the inbox address at Instantly (email).
    external_id: Mapped[str | None] = mapped_column(String(320))
    status: Mapped[SenderStatus] = mapped_column(str_enum(SenderStatus, "sender_status"))
    failure_reason: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(String(200))  # e.g. the profile's name
    profile_url: Mapped[str | None] = mapped_column(String(500))
    # True once added to the client's campaign for its channel.
    in_campaign: Mapped[bool] = mapped_column(default=False)
