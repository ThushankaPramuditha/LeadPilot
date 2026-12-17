"""Sending status and CSV hand-off (§10.3, §13)."""

from pydantic import BaseModel, ConfigDict, Field

from app.models.enums import Channel, IntegrationProvider


class ChannelStatusOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channel: Channel
    provider: IntegrationProvider
    ready: bool = Field(description="Approved leads are pushed automatically")
    problem: str | None = Field(description="Why automatic sending is off")
    waiting: int = Field(description="Approved leads not yet sent on this channel")


class ExportIn(BaseModel):
    channel: Channel
    mark_sent: bool = Field(
        default=False,
        description="Record the leads as sent by hand, so they are never pushed again",
    )
