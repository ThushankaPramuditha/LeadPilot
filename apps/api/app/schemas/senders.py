"""API schemas for a client's LinkedIn accounts and inboxes (connected from onboarding).

Passwords are ``SecretStr``: never echoed, logged or stored; they go to the sending
tool only.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.models.enums import Channel, SenderStatus

EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class SenderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    channel: Channel
    address: str
    status: SenderStatus
    failure_reason: str | None
    display_name: str | None
    profile_url: str | None
    in_campaign: bool
    created_at: datetime


class LinkedInConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(pattern=EMAIL, max_length=320, description="The LinkedIn login email")
    password: SecretStr = Field(min_length=1, max_length=200)
    country: str = Field(
        default="US",
        pattern=r"^[A-Z]{2}$",
        description="Where the account is usually used; LinkedIn sees logins from there",
    )


class PinIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pin: str = Field(pattern=r"^\s*\d{4,8}\s*$", description="The code LinkedIn sent")


class InboxConnectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(pattern=EMAIL, max_length=320)
    first_name: str = Field(min_length=1, max_length=80, description="Shown as the sender")
    last_name: str = Field(default="", max_length=80)
    kind: Literal["gmail", "outlook", "other"]
    password: SecretStr = Field(
        min_length=1, max_length=200, description="An app password for Gmail and Outlook"
    )
    imap_host: str | None = Field(default=None, max_length=200)
    imap_port: int | None = Field(default=None, ge=1, le=65535)
    smtp_host: str | None = Field(default=None, max_length=200)
    smtp_port: int | None = Field(default=None, ge=1, le=65535)
