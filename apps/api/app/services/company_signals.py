"""Company signals from Monid, added to a qualified lead before it is researched.

- Funding: the company's latest round, when announced within FUNDING_DAYS, with amount
  and lead investors. It replaces a plainer funding signal from the lead search.
- Posts: the company's latest LinkedIn post within POST_DAYS (needs the company's
  LinkedIn page, which the lead search gives).
- Hiring: an open LinkedIn job post of the company, preferring the roles in the
  client's hiring signal, when the lead search did not already find one.
- Tech: the business tools the company's website runs (CRM, marketing, ecommerce, chat,
  analytics...), when the lead search did not already name some. Web frameworks, servers
  and the like are left out: nothing to say about them in a message.
- News: the newest article or press release mainly about the company, within NEWS_DAYS.
- Email: a verified work email for a lead with none (or an undeliverable one), so it can
  be reached by email too. Lookups that find nothing are not charged.

Optional: with no active Monid key nothing happens. A lead is looked up once (a Monid
cost record marks it), and a Monid problem never stops the research.
"""

import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agents.llm.costs import CostEntry
from app.core.db import client_session
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, EmailStatus, IntegrationProvider
from app.models.lead import Lead
from app.providers import factory
from app.providers.enrichment.monid import (
    NAME,
    CompanyJobs,
    CompanyPost,
    FundingRound,
    MonidClient,
    NewsArticle,
    Technology,
    company_slug,
)
from app.providers.http import ProviderAuthError, ProviderError, ProviderOutOfCredits
from app.services import credentials
from app.services.costs import DbCostTracker
from app.services.sourcing import profile_for
from app.services.urls import normalize_email

log = logging.getLogger(__name__)

FUNDING_DAYS = 365
POST_DAYS = 60
POST_CHARS = 160
EMAIL_CALL = "find_email"
JOB_DAYS = 60
NEWS_DAYS = 90
TECH_MAX = 4
# Technology categories worth naming in a message, most telling first.
TECH_CATEGORIES = (
    "business_tools.crm",
    "marketing.crm",
    "marketing.marketing_automation",
    "marketing.customer_data_platform",
    "analytics.customer_data_platform",
    "sales.ecommerce",
    "business_tools.live_chat",
    "communication.live_chat",
    "marketing.email",
    "marketing.personalisation",
    "marketing.reviews",
    "sales.payment_processors",
    "sales.buy_now_pay_later",
    "sales.loyalty_and_rewards",
    "booking.appointment_scheduling",
    "other.user_onboarding",
    "analytics.a_b_testing",
    "analytics.surveys",
    "content.lms",
    "content.cms",
    "marketing.affiliate_programs",
    "marketing.advertising",
    "marketing.retargeting",
    "analytics.analytics",
)


def _usd(amount: float) -> str:
    if amount >= 1e9:
        return f"${amount / 1e9:.1f}B".replace(".0B", "B")
    if amount >= 1e6:
        return f"${amount / 1e6:.1f}M".replace(".0M", "M")
    return f"${round(amount / 1e3)}K"


def funding_signal(rounds: list[FundingRound], now: datetime) -> dict[str, Any] | None:
    dated = [r for r in rounds if r.announced is not None]
    if not dated:
        return None
    latest = max(dated, key=lambda r: r.announced or now)
    assert latest.announced is not None
    if latest.announced < now - timedelta(days=FUNDING_DAYS):
        return None
    stage = latest.stage or (latest.name or "").split(" - ")[0].strip() or None
    text = "Raised"
    if latest.amount_usd:
        text += f" {_usd(latest.amount_usd)}"
    text += f" {stage}" if stage else (" new funding" if not latest.amount_usd else "")
    if latest.lead_investors:
        text += f", led by {', '.join(latest.lead_investors[:2])}"
    return {
        "kind": "funding",
        "text": text,
        "date": latest.announced.date().isoformat(),
        "url": None,
    }


def post_signal(posts: list[CompanyPost], now: datetime) -> dict[str, Any] | None:
    recent = [p for p in posts if p.published and p.published >= now - timedelta(days=POST_DAYS)]
    if not recent:
        return None
    latest = max(recent, key=lambda p: p.published or now)
    assert latest.published is not None
    text = latest.text
    if len(text) > POST_CHARS:
        text = text[: POST_CHARS - 1].rsplit(" ", 1)[0] + "…"
    return {
        "kind": "post",
        "text": f"LinkedIn post: “{text}”",
        "date": latest.published.date().isoformat(),
        "url": latest.url,
    }


def hiring_signal(
    jobs: CompanyJobs, wanted_titles: list[str], now: datetime
) -> dict[str, Any] | None:
    """The newest open post, from the wanted roles when the client named any (else any
    role), posted within JOB_DAYS; an undated post still counts as open."""
    since = now - timedelta(days=JOB_DAYS)
    posts = [p for p in jobs.posts if p.posted is None or p.posted >= since]
    wanted = [t.casefold() for t in wanted_titles if t.strip()]
    if wanted:
        posts = [p for p in posts if any(w in p.title.casefold() for w in wanted)]
    if not posts:
        return None
    oldest = datetime.min.replace(tzinfo=UTC)
    best = max(posts, key=lambda p: p.posted or oldest)
    text = f"Hiring: {best.title}"
    if jobs.total and jobs.total > 1:
        text += f" ({jobs.total}+ open roles)"
    return {
        "kind": "hiring",
        "text": text,
        "date": best.posted.date().isoformat() if best.posted else None,
        "url": best.url,
    }


def _clip(text: str) -> str:
    return text if len(text) <= POST_CHARS else text[: POST_CHARS - 1].rsplit(" ", 1)[0] + "…"


def tech_signal(techs: list[Technology]) -> dict[str, Any] | None:
    rank = {cat: i for i, cat in enumerate(TECH_CATEGORIES)}
    names: list[str] = []
    for tech in sorted((t for t in techs if t.category in rank), key=lambda t: rank[t.category]):
        if tech.name.casefold() not in {n.casefold() for n in names}:
            names.append(tech.name)
    if not names:
        return None
    return {
        "kind": "tech",
        "text": f"Uses {', '.join(names[:TECH_MAX])}",
        "date": None,
        "url": None,
    }


def news_signal(articles: list[NewsArticle], now: datetime) -> dict[str, Any] | None:
    since = now - timedelta(days=NEWS_DAYS)
    recent = [a for a in articles if a.published and a.published >= since]
    if not recent:
        return None
    latest = max(recent, key=lambda a: a.published or now)
    assert latest.published is not None
    return {
        "kind": "news",
        "text": f"In the news: {_clip(latest.title)}",
        "date": latest.published.date().isoformat(),
        "url": latest.url,
    }


def merged(
    existing: list[dict[str, Any]] | None, found: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """``existing`` plus ``found``; a found funding signal replaces an older one."""
    kinds = {s["kind"] for s in found}
    keep = [s for s in existing or [] if not (s.get("kind") == "funding" and "funding" in kinds)]
    return keep + [s for s in found if s not in keep]


async def _already_done(client_id: UUID, lead_id: UUID) -> bool:
    async with client_session(client_id) as db:
        return (
            await db.scalar(
                select(CostRecord.id)
                .where(
                    CostRecord.lead_id == lead_id,
                    CostRecord.model == NAME,
                    # An email looked up during validation is not a company lookup.
                    CostRecord.call != EMAIL_CALL,
                )
                .limit(1)
            )
        ) is not None


def _needs_email(lead: Lead) -> bool:
    return not lead.email or lead.email_status == EmailStatus.INVALID


async def add_company_signals(
    client_id: UUID, lead_id: UUID, *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Look the lead and its company up on Monid; store new signals and a found email.
    Returns the new signals."""
    now = now or datetime.now(UTC)
    async with client_session(client_id) as db:
        credential = await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
        lead = await db.get(Lead, lead_id)
        client = await db.get(Client, client_id)
        if credential is None or lead is None or client is None:
            return []
        domain, slug = lead.company_domain, company_slug(lead.company_linkedin_url)
        company_name = lead.company_name
        company_url = lead.company_linkedin_url
        # LinkedIn's job search needs a place: the lead's country (last part of location).
        country = (lead.location or "").rsplit(",", 1)[-1].strip() or None
        kinds = {s.get("kind") for s in lead.signals or []}
        has_hiring = "hiring" in kinds
        wanted_titles = profile_for(client).hiring_job_titles
        person = {
            "first_name": lead.first_name,
            "last_name": lead.last_name,
            "domain": domain,
            "linkedin_url": lead.linkedin_url,
            "company_name": lead.company_name,
        }
        needs_email = _needs_email(lead)
    if not (domain or slug or company_name or needs_email) or await _already_done(
        client_id, lead_id
    ):
        return []

    monid: MonidClient = factory.monid_for(credential)
    costs: list[CostEntry] = []
    found: list[dict[str, Any]] = []
    email: str | None = None

    async def step(call: str, lookup: Any) -> Any:
        """One paid lookup; a miss (provider error) is recorded at no cost and skipped."""
        try:
            value, cost = await lookup
        except ProviderError as exc:
            if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                raise
            costs.append(_cost(Decimal(0), call))
            return None
        costs.append(_cost(cost, call))
        return value

    try:
        if domain and (rounds := await step("funding_rounds", monid.funding_rounds(domain))):
            if (signal := funding_signal(rounds, now)) is not None:
                found.append(signal)
        if slug and (posts := await step("company_posts", monid.company_posts(slug))):
            if (signal := post_signal(posts, now)) is not None:
                found.append(signal)
        if company_name and country and not has_hiring:
            jobs = await step(
                "company_jobs",
                monid.company_jobs(company_name, country, company_url=company_url, domain=domain),
            )
            if jobs and (signal := hiring_signal(jobs, wanted_titles, now)) is not None:
                found.append(signal)
        if domain and "tech" not in kinds:
            techs = await step("technologies", monid.technologies(domain))
            if techs and (signal := tech_signal(techs)) is not None:
                found.append(signal)
        if domain or company_name:
            since = now - timedelta(days=NEWS_DAYS)
            news = await step(
                "company_news",
                monid.company_news(since, domain=domain, company_name=company_name),
            )
            if news and (signal := news_signal(news, now)) is not None:
                found.append(signal)
        if needs_email:
            email = await step(EMAIL_CALL, monid.find_email(**person))
    except ProviderAuthError:
        log.error("monid key rejected: company signals paused")
        await credentials.mark_invalid(credential)
    except ProviderOutOfCredits:
        log.error("monid balance is empty: company signals paused until it is topped up")
    finally:
        await DbCostTracker(client_id, lead_id).record(costs)

    if found or email:
        await _store(client_id, lead_id, found, email)
    return found


async def _store(
    client_id: UUID, lead_id: UUID, found: list[dict[str, Any]], email: str | None
) -> None:
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id)
        if lead is None:
            return
        if found:
            lead.signals = merged(lead.signals, found)
        try:
            email = normalize_email(email) if email else None
        except ValueError:
            email = None
        taken = email and await db.scalar(
            select(Lead.id).where(Lead.client_id == client_id, Lead.email == email)
        )
        if email and not taken and _needs_email(lead):
            lead.email = email
            lead.email_status = EmailStatus.VALID  # checked live by the email finder
        await db.commit()


def _cost(amount: Decimal, call: str) -> CostEntry:
    return CostEntry(CostKind.DATA_CREDIT, 1, amount, model=NAME, call=call)
