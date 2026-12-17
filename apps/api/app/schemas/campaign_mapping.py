"""API schemas for campaign mapping (one campaign per channel, §6)."""

from pydantic import BaseModel, Field

from app.models.enums import Channel


class CampaignMappingIn(BaseModel):
    channel: Channel
    external_campaign_id: str = Field(min_length=1, max_length=100)
    linkedin_account_id: str | None = Field(
        default=None,
        max_length=100,
        description="HeyReach sender account. Optional if the campaign has exactly one.",
    )


class CampaignMappingsUpdate(BaseModel):
    """Replaces all mappings: a channel left out is unmapped."""

    mappings: list[CampaignMappingIn] = Field(max_length=2)


class CampaignMappingOut(BaseModel):
    channel: Channel
    external_campaign_id: str
    external_campaign_name: str | None
    linkedin_account_id: str | None


class CampaignMappingsOut(BaseModel):
    mappings: list[CampaignMappingOut]
    variables: dict[Channel, list[str]] = Field(
        description="Variables each channel's campaign steps must use, exactly as named (§10.1)"
    )
