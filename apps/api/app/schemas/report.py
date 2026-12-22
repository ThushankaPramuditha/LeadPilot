"""API schemas for the interested report and the dashboard summary (RPT-01–03)."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel

from app.schemas.reply import ReplyOut
from app.schemas.review import ReviewLead


class InterestedItem(BaseModel):
    lead: ReviewLead
    reply: ReplyOut | None


class InterestedPage(BaseModel):
    items: list[InterestedItem]
    total: int
    limit: int
    offset: int


class WeekReplies(BaseModel):
    week_start: date  # Monday, UTC
    replies: int
    interested: int


class RepliesByWeek(BaseModel):
    weeks: list[WeekReplies]


class DashboardSummary(BaseModel):
    funnel: dict[str, int]  # leads per status, all time
    month_start: datetime
    sourced: int  # leads added this month
    contacted: int  # leads first or again sent this month
    replies: int  # replies received this month
    interested: int  # leads that became interested this month
    reply_rate: float | None  # leads that replied / leads contacted, all time (0-1)
    spend: dict[str, Decimal]  # month to date, per cost kind
    spend_total: Decimal
    budget: Decimal | None
    review_queue: int  # message sets waiting for approval
    replies_to_review: int
    unsent: dict[str, int]  # approved, not yet sent, per channel


class SourcePerformance(BaseModel):
    source: str
    leads: int  # found in the window
    qualified: int
    contacted: int
    replied: int
    interested: int
    spend: Decimal  # in the window: finding the leads plus every step on them
    spend_month: Decimal
    cost_per_qualified: Decimal | None
    cost_per_reply: Decimal | None
    judged: bool  # had a fair trial (enough leads) to be compared
    unpriced_credits: int  # data credits with no price set: spend is understated
    cut_reason: str | None  # why it gets less of the budget, when it does
    cap_usd: Decimal | None  # its limit this month when cut


class SourcesReport(BaseModel):
    window_days: int
    min_leads: int
    sources: list[SourcePerformance]
    other_spend: Decimal  # setup work that serves no single source
    best: str | None
    budget: Decimal | None
