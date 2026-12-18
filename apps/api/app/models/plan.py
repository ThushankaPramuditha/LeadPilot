"""`plans` table: the packages clients buy (placeholders until real pricing is set).

Global (no client_id, no RLS): a plan describes a package, not a client. A platform
admin edits plans and assigns one to each client (``services/plans.py``); the plan's
limits are copied onto its clients (daily quota, budget, AI models) so the pipeline
reads them where it always has.
"""

from decimal import Decimal

from sqlalchemy import Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Plan(Base):
    __tablename__ = "plans"

    key: Mapped[str] = mapped_column(String(40), unique=True)  # e.g. "growth"
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text, default="")
    price_usd_month: Mapped[Decimal] = mapped_column(Numeric(10, 2))  # shown to clients
    leads_per_month: Mapped[int]  # new sourced leads per calendar month
    daily_lead_quota: Mapped[int]  # spread over the month
    monthly_budget_usd: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # AI + data spend cap
    channels: Mapped[list[str]] = mapped_column(JSONB, default=list)  # "linkedin", "email"
    linkedin_accounts: Mapped[int]  # sender accounts LeadPilot connects for the client
    inboxes: Mapped[int]  # email inboxes LeadPilot connects for the client
    seats: Mapped[int]  # users on the client's workspace
    ai_models: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)  # step -> model
    active: Mapped[bool] = mapped_column(default=True)  # inactive: kept for its clients only
    sort_order: Mapped[int] = mapped_column(default=0)
