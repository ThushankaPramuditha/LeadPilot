"""Pydantic output schema `ReplyClassification` (§8.5).

The model returns ``ClassifierOutput`` (strict JSON: every field present, dates as
text); ``classify_reply`` turns it into ``ReplyClassification`` with a parsed date.
"""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

ReplyLabel = Literal[
    "interested",
    "not_now",
    "out_of_office",
    "referral",
    "not_interested",
    "unsubscribe",
]
REPLY_LABELS: tuple[str, ...] = (
    "interested",
    "not_now",
    "out_of_office",
    "referral",
    "not_interested",
    "unsubscribe",
)


class Referral(BaseModel):
    name: str | None = Field(description="The person they point to, or null")
    email: str | None = Field(description="Their email if given in the reply, or null")
    title: str | None = Field(description="Their role if given, or null")


class ClassifierOutput(BaseModel):
    label: ReplyLabel
    confidence: float = Field(description="0.0-1.0: how sure the label is right")
    follow_up_date: str | None = Field(
        description="YYYY-MM-DD when they ask to be contacted later (not_now) or are back "
        "(out_of_office); null if no date is stated or clearly implied"
    )
    referral: Referral | None = Field(description="Only for label referral, else null")
    summary: str = Field(description="One short sentence: what they said, for the seller")


class ReplyClassification(BaseModel):
    label: ReplyLabel
    confidence: float
    follow_up_date: date | None = None
    referral: Referral | None = None
    summary: str
