"""`campaign_mappings` table (§6): which external campaign each channel pushes into.

MVP: one cold campaign per channel per client (unique on client + channel).
"""

from sqlalchemy import String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TenantMixin, str_enum
from app.models.enums import Channel


class CampaignMapping(TenantMixin, Base):
    __tablename__ = "campaign_mappings"
    __table_args__ = (UniqueConstraint("client_id", "channel"),)

    channel: Mapped[Channel] = mapped_column(str_enum(Channel, "mapping_channel"))
    external_campaign_id: Mapped[str] = mapped_column(String(100))
    # Name as the provider reported it when mapped, so pages need no provider call.
    external_campaign_name: Mapped[str | None] = mapped_column(String(300))
    # HeyReach sender account; required for LinkedIn, NULL for email.
    linkedin_account_id: Mapped[str | None] = mapped_column(String(100))
