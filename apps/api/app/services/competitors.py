"""Leads from people who engage with competitors' LinkedIn posts. Fully automatic.

1. ``refresh_competitors``: an AI researches the client's market from its profile and
   suggests direct competitors. Each suggestion's LinkedIn company page is looked up
   (Monid) and kept only if it exists, matches the suggested company and is a plausible
   size. The best MAX_COMPETITORS are used. Runs when the profile changes, and monthly.
   A competitor a person removed never comes back.
2. ``check_engagers`` (weekly): each competitor's recent posts; for each new post, who
   reacted and who commented (third-party cookieless sources via Monid: never our own
   LinkedIn accounts). People are filtered for free first (already a lead, do not
   contact, the competitor's own staff, students and recruiters, headlines that do not
   fit the client's job titles or seniority), commenters first. Up to MATCH_MAX are
   looked up on Apollo by their LinkedIn profile (1 credit each), anyone working at a
   competitor or the client is dropped, and the rest become `new` leads with a
   team-only "engaged" signal. They then go through the usual checks, scoring, research
   and writing.
3. ``update_quality`` (before each weekly check): how many of each competitor's
   engagers became leads and how many passed the checks. A competitor whose engagers
   rarely fit (under MIN_FIT_RATE after MIN_CHECKED leads) is paused automatically: its
   posts are no longer paid for, and the next competitor search may replace it.

A message never mentions the competitor or the post (``services.messages.with_signals``
leaves the signal out): that would read as surveillance.
"""

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.agents.competitors import CompanyFacts, CompetitorSuggestion, find_competitors
from app.agents.llm import LLMClient, LLMError, use_models
from app.agents.llm.costs import CostEntry
from app.config import get_settings
from app.core import audit
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.competitor import Competitor, CompetitorPost
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, IntegrationProvider, LeadSourceKind, LeadStatus
from app.models.lead import Lead
from app.providers import factory
from app.providers.base import RawLead
from app.providers.enrichment.monid import (
    NAME as MONID,
)
from app.providers.enrichment.monid import (
    CompanyPost,
    Engager,
    MonidClient,
    company_slug,
    same_company,
)
from app.providers.factory import Credential
from app.providers.http import ProviderAuthError, ProviderError, ProviderOutOfCredits
from app.schemas.client import IcpProfile
from app.services import credentials
from app.services.costs import DbCostTracker
from app.services.dedupe import existing_identities
from app.services.lead_intake import LeadInput, insert_new_leads
from app.services.scoring import infer_seniority
from app.services.source_performance import source_capped
from app.services.sourcing import budget_exhausted, profile_for, to_lead_input
from app.services.suppression import find_suppression
from app.services.urls import normalize_domain, normalize_linkedin_url

log = logging.getLogger(__name__)

MAX_COMPETITORS = 5
REFRESH_DAYS = 30
CHECK_EVERY_DAYS = 7
POST_DAYS = 14
POSTS_PER_COMPETITOR = 10
MATCH_MAX = 20
MIN_CHECKED = 10  # leads from a competitor before judging it
MIN_FIT_RATE = 0.05
MIN_FOLLOWERS = 200
MAX_FOLLOWERS = 2_000_000  # bigger pages draw crowds, not buyers
SNIPPET_CHARS = 90
CONFIDENCE_RANK = {"high": 0, "medium": 1, "low": 2}
# Headlines of people who will not buy: recruiting, studying, looking for a job.
NOT_BUYERS = re.compile(
    r"\b(student|intern|internship|recruit\w*|talent acquisition|open to work|"
    r"seeking|looking for (?:a )?(?:new )?(?:role|job|opportunit\w*)|aspiring|retired)\b",
    re.I,
)
SOURCE = LeadSourceKind.COMPETITOR_ENGAGEMENT
SOURCE_REASON = "engaged with a competitor's LinkedIn post"


# ---------------------------------------------------------------- 1. competitors


def profile_hash(client: Client) -> str:
    icp = IcpProfile.model_validate(client.icp or {})
    facts = [client.name, client.website, client.offer, icp.description, icp.industries]
    return hashlib.sha256(json.dumps(facts, default=str).encode()).hexdigest()


def competitors_due(client: Client, now: datetime) -> bool:
    return (
        client.competitors_found_at is None
        or client.competitors_profile_hash != profile_hash(client)
        or client.competitors_found_at < now - timedelta(days=REFRESH_DAYS)
    )


def _facts(client: Client) -> CompanyFacts:
    icp = IcpProfile.model_validate(client.icp or {})
    return CompanyFacts(
        name=client.name,
        website=client.website,
        offer=client.offer,
        ideal_customer=icp.description,
        pain_points=icp.pain_points,
        industries=icp.industries,
        locations=icp.locations,
    )


def _domain(value: str | None) -> str | None:
    try:
        return normalize_domain(value)
    except ValueError:
        return None


@dataclass
class _Checked:
    suggestion: CompetitorSuggestion
    slug: str
    name: str
    domain: str | None
    followers: int | None


@dataclass
class CompetitorRun:
    suggested: int = 0
    kept: list[str] = field(default_factory=list)  # names
    skipped: str | None = None


async def refresh_competitors(
    client_id: UUID, *, now: datetime | None = None, llm: LLMClient | None = None
) -> CompetitorRun:
    """Ask the AI for competitors, check each LinkedIn page, store the best ones."""
    now = now or datetime.now(UTC)
    run = CompetitorRun()
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        monid_key = await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
        if client is None or monid_key is None:
            run.skipped = "no client" if client is None else "Monid is not set up"
            return run
        if not (client.offer or (client.icp or {}).get("description")):
            run.skipped = "the profile has no offer or ideal customer yet"
            return run
        facts, own_domain, own_name = _facts(client), _domain(client.website), client.name
        current_hash = profile_hash(client)
        models = dict(client.ai_models or {})
        # Removed by a person, or paused because their engagers rarely fit: neither is
        # suggested again, so the search fills the free places with others.
        removed = set(
            await db.scalars(
                select(Competitor.slug).where(
                    Competitor.client_id == client_id,
                    Competitor.removed.is_(True) | Competitor.paused_reason.is_not(None),
                )
            )
        )

    try:
        with use_models(models):
            suggestions = await find_competitors(
                facts, costs=DbCostTracker(client_id, source=SOURCE), client=llm
            )
    except LLMError as exc:
        log.warning("competitor research failed client=%s: %s", client_id, exc)
        run.skipped = "the AI could not research competitors"
        return run
    run.suggested = len(suggestions)

    monid: MonidClient = factory.monid_for(monid_key)
    costs: list[CostEntry] = []
    checked: list[_Checked] = []
    seen: set[str] = set()
    try:
        for suggestion in suggestions:
            slug = company_slug(suggestion.linkedin_url)
            domain = _domain(suggestion.website)
            if (
                not slug
                or slug.casefold() in seen
                or slug in removed
                or (own_domain and domain == own_domain)
                or same_company(suggestion.name, own_name)
            ):
                continue
            seen.add(slug.casefold())
            try:
                page, cost = await monid.company_page(slug)
            except ProviderError as exc:
                if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                    raise
                costs.append(_cost(Decimal(0), "competitor_page"))
                continue
            costs.append(_cost(cost, "competitor_page"))
            if page is None:
                continue  # the AI invented or mistyped the page
            page_domain = _domain(page.website)
            if not (
                same_company(page.name, suggestion.name)
                or (domain and page_domain and domain == page_domain)
            ):
                continue  # the page belongs to another company
            if page.followers is not None and not (
                MIN_FOLLOWERS <= page.followers <= MAX_FOLLOWERS
            ):
                continue
            checked.append(
                _Checked(
                    suggestion,
                    slug,
                    page.name or suggestion.name,
                    page_domain or domain,
                    page.followers,
                )
            )
    except ProviderAuthError:
        log.error("monid key rejected: competitor check paused")
        await credentials.mark_invalid(monid_key)
        run.skipped = "Monid rejected the key"
    except ProviderOutOfCredits:
        log.error("monid balance is empty: competitor check paused")
        run.skipped = "the Monid balance is empty"
    finally:
        await DbCostTracker(client_id, source=SOURCE).record(costs)
    if run.skipped:
        return run

    best = sorted(checked, key=lambda c: CONFIDENCE_RANK[c.suggestion.confidence])
    best = best[:MAX_COMPETITORS]
    await _store_competitors(client_id, best, current_hash, now)
    run.kept = [c.name for c in best]
    log.info("competitors client=%s suggested=%d kept=%s", client_id, run.suggested, run.kept)
    return run


async def _store_competitors(
    client_id: UUID, best: list[_Checked], current_hash: str, now: datetime
) -> None:
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        if client is None:
            return
        rows = {
            c.slug: c
            for c in await db.scalars(select(Competitor).where(Competitor.client_id == client_id))
        }
        keep = {c.slug for c in best}
        for slug, row in rows.items():
            if slug not in keep and not row.removed and row.paused_reason is None:
                await db.delete(row)  # no longer a competitor for this profile
        for c in best:
            row = rows.get(c.slug) or Competitor(client_id=client_id, slug=c.slug, removed=False)
            row.name = c.name[:200]
            row.domain = c.domain
            row.linkedin_url = f"https://www.linkedin.com/company/{c.slug}"
            row.reason = c.suggestion.reason
            row.confidence = c.suggestion.confidence
            row.followers = c.followers
            row.found_at = now
            db.add(row)
        client.competitors_found_at = now
        client.competitors_profile_hash = current_hash
        audit.record(
            db,
            TenantContext.system(client_id),
            "competitors.found",
            target_type="client",
            target_id=client_id,
            details={"competitors": [c.name for c in best]},
        )
        await db.commit()


# ---------------------------------------------------------------- 2. engagers


@dataclass
class _Engagement:
    person: Engager
    competitor: Competitor
    post: CompanyPost
    commented: bool


@dataclass
class EngagerRun:
    posts: int = 0
    engagers: int = 0
    candidates: int = 0
    matched: int = 0
    created_ids: list[UUID] = field(default_factory=list)
    skipped: str | None = None


def engagers_due(client: Client, now: datetime) -> bool:
    return client.engagers_checked_at is None or client.engagers_checked_at < now - timedelta(
        days=CHECK_EVERY_DAYS
    )


def _employee_of(headline: str | None, names: list[str]) -> bool:
    text = (headline or "").casefold()
    return any(
        re.search(rf"(?:\bat\b|@|\|)\s*{re.escape(n.casefold())}\b", text) for n in names if n
    )


def fits(headline: str | None, titles: list[str], seniorities: list[str]) -> bool:
    """A free first cut on the LinkedIn headline, before paying to look someone up."""
    if not headline or NOT_BUYERS.search(headline):
        return False
    if not titles and not seniorities:
        return True
    text = headline.casefold()
    if any(t.casefold() in text for t in titles if t.strip()):
        return True
    return bool(seniorities) and infer_seniority(headline) in seniorities


def engaged_signal(e: _Engagement) -> dict[str, Any]:
    snippet = " ".join(e.post.text.split())
    if len(snippet) > SNIPPET_CHARS:
        snippet = snippet[: SNIPPET_CHARS - 1].rsplit(" ", 1)[0] + "…"
    verb = "Commented on" if e.commented else "Reacted to"
    return {
        "kind": "engaged",
        "text": f"{verb} {e.competitor.name}'s post: “{snippet}”",
        "date": e.post.published.date().isoformat() if e.post.published else None,
        "url": e.post.url,
    }


async def check_engagers(client_id: UUID, *, now: datetime | None = None) -> EngagerRun:
    now = now or datetime.now(UTC)
    run = EngagerRun()
    ctx = TenantContext.system(client_id)
    await update_quality(client_id)
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        monid_key = await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
        apollo_key = await credentials.resolve_active(db, client_id, IntegrationProvider.APOLLO)
        if client is None or monid_key is None or apollo_key is None:
            run.skipped = "Monid or Apollo is not set up"
            return run
        if await budget_exhausted(db, client, now):
            run.skipped = "monthly budget reached"
            return run
        if capped := await source_capped(db, client, SOURCE, now):
            run.skipped = capped
            return run
        competitors = list(
            await db.scalars(
                select(Competitor).where(
                    Competitor.client_id == client_id,
                    Competitor.removed.is_(False),
                    Competitor.paused_reason.is_(None),
                )
            )
        )
        if not competitors:
            run.skipped = "no active competitors (none found yet, or all paused)"
            return run
        done = set(
            await db.scalars(
                select(CompetitorPost.post_url).where(CompetitorPost.client_id == client_id)
            )
        )
        profile = profile_for(client)
        own_domain, own_name = _domain(client.website), client.name
        db.expunge_all()

    engagements = await _collect(client_id, monid_key, competitors, done, now, run)
    if run.skipped:
        return run
    candidates = await _filter(ctx, engagements, competitors, profile.titles, profile.seniorities)
    run.candidates = len(candidates)
    people = await _match(client_id, apollo_key, candidates[:MATCH_MAX], run)
    if run.skipped:
        return run  # tried again tomorrow; checked posts are not paid for again

    names = [c.name for c in competitors]
    domains = {c.domain for c in competitors if c.domain}
    by_url = {e.person.profile_url: e for e in candidates}
    items: list[tuple[str | None, LeadInput]] = []
    for raw in people:
        url = _linkedin(raw.linkedin_url)
        engagement = by_url.get(url or "")
        company_domain = _domain(raw.company_domain)
        if (
            engagement is None
            or (company_domain and (company_domain in domains or company_domain == own_domain))
            or any(same_company(raw.company_name, n) for n in [*names, own_name])
        ):
            continue  # works at a competitor (or at the client)
        raw.signals = [*(raw.signals or []), engaged_signal(engagement)]
        items.append((raw.source_ref, to_lead_input(raw)))

    async with client_session(client_id) as db:
        intake = await insert_new_leads(
            db,
            ctx,
            items,
            source=LeadSourceKind.COMPETITOR_ENGAGEMENT,
            reason=SOURCE_REASON,
            actor=ctx.actor,
        )
        client = await db.get(Client, client_id)
        if client is not None:
            client.engagers_checked_at = now
        audit.record(
            db,
            ctx,
            "competitors.engagers_checked",
            target_type="client",
            target_id=client_id,
            details={
                "posts": run.posts,
                "engagers": run.engagers,
                "candidates": run.candidates,
                "matched": run.matched,
                "created": len(intake.created_ids),
            },
        )
        await db.commit()
    run.created_ids = list(intake.created_ids)
    log.info(
        "competitor engagers client=%s posts=%d engagers=%d matched=%d created=%d",
        client_id,
        run.posts,
        run.engagers,
        run.matched,
        len(run.created_ids),
    )
    return run


async def update_quality(client_id: UUID) -> dict[str, tuple[int, int]]:
    """Count, per competitor, its engagers that became leads and were checked, and how
    many of them fit; pause the ones whose engagers rarely fit. Returns name ->
    (checked, fit)."""
    async with client_session(client_id) as db:
        competitors = {
            c.id: c
            for c in await db.scalars(
                select(Competitor).where(
                    Competitor.client_id == client_id, Competitor.removed.is_(False)
                )
            )
        }
        if not competitors:
            return {}
        post_owner = {
            url: cid
            for url, cid in await db.execute(
                select(CompetitorPost.post_url, CompetitorPost.competitor_id).where(
                    CompetitorPost.client_id == client_id
                )
            )
        }
        leads = await db.execute(
            select(Lead.status, Lead.signals).where(
                Lead.client_id == client_id,
                Lead.source == LeadSourceKind.COMPETITOR_ENGAGEMENT,
                Lead.status != LeadStatus.NEW,  # not checked yet
            )
        )
        counts = {cid: [0, 0] for cid in competitors}
        for status, signals in leads:
            urls = [s.get("url") for s in signals or [] if s.get("kind") == "engaged"]
            cid = next((post_owner[u] for u in urls if u in post_owner), None)
            if cid in counts:
                counts[cid][0] += 1
                counts[cid][1] += status != LeadStatus.REJECTED
        result: dict[str, tuple[int, int]] = {}
        for cid, (checked, fit) in counts.items():
            c = competitors[cid]
            c.leads_found, c.leads_qualified = checked, fit
            if c.paused_reason is None and checked >= MIN_CHECKED and fit / checked < MIN_FIT_RATE:
                c.paused_reason = (
                    f"Paused automatically: only {fit} of {checked} of its engagers fit"
                )
                log.info(
                    "competitor paused client=%s name=%s fit=%d/%d", client_id, c.name, fit, checked
                )
            result[c.name] = (checked, fit)
        await db.commit()
    return result


def _linkedin(url: str | None) -> str | None:
    try:
        return normalize_linkedin_url(url)
    except ValueError:
        return None


async def _collect(
    client_id: UUID,
    monid_key: Credential,
    competitors: list[Competitor],
    done: set[str],
    now: datetime,
    run: EngagerRun,
) -> list[_Engagement]:
    """New recent posts of each competitor and who engaged with them. Each post checked
    is stored, so it is never paid for again."""
    monid: MonidClient = factory.monid_for(monid_key)
    costs: list[CostEntry] = []
    found: list[_Engagement] = []
    since = now - timedelta(days=POST_DAYS)
    try:
        for competitor in competitors:
            try:
                posts, cost = await monid.company_posts(competitor.slug, POSTS_PER_COMPETITOR)
            except ProviderError as exc:
                if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                    raise
                costs.append(_cost(Decimal(0), "competitor_posts"))
                continue
            costs.append(_cost(cost, "competitor_posts"))
            fresh = [
                p
                for p in posts
                if p.url and p.url not in done and (p.published is None or p.published >= since)
            ]
            for post in fresh:
                people: list[_Engagement] = []
                for commented in (True, False):
                    call = "post_comments" if commented else "post_reactions"
                    assert post.url is not None
                    try:
                        engagers, cost = await monid.post_engagers(post.url, comments=commented)
                    except ProviderError as exc:
                        if isinstance(exc, ProviderAuthError | ProviderOutOfCredits):
                            raise
                        costs.append(_cost(Decimal(0), call))
                        continue
                    costs.append(_cost(cost, call))
                    people += [_Engagement(e, competitor, post, commented) for e in engagers]
                await _save_post(client_id, competitor.id, post, len(people))
                done.add(post.url or "")
                run.posts += 1
                run.engagers += len(people)
                found += people
    except ProviderAuthError:
        log.error("monid key rejected: competitor engagers paused")
        await credentials.mark_invalid(monid_key)
        run.skipped = "Monid rejected the key"
    except ProviderOutOfCredits:
        log.error("monid balance is empty: competitor engagers paused")
        run.skipped = "the Monid balance is empty"
    finally:
        await DbCostTracker(client_id, source=SOURCE).record(costs)
    return found


async def _save_post(
    client_id: UUID, competitor_id: UUID, post: CompanyPost, engagers: int
) -> None:
    async with client_session(client_id) as db:
        db.add(
            CompetitorPost(
                client_id=client_id,
                competitor_id=competitor_id,
                post_url=post.url,
                published_at=post.published,
                engagers=engagers,
            )
        )
        await db.commit()


async def _filter(
    ctx: TenantContext,
    engagements: list[_Engagement],
    competitors: list[Competitor],
    titles: list[str],
    seniorities: list[str],
) -> list[_Engagement]:
    """Free checks, commenters first; one entry per person."""
    names = [c.name for c in competitors]
    best: dict[str, _Engagement] = {}
    for e in sorted(engagements, key=lambda e: not e.commented):
        url = _linkedin(e.person.profile_url)
        if not url or url in best:
            continue
        if _employee_of(e.person.headline, names) or not fits(
            e.person.headline, titles, seniorities
        ):
            continue
        best[url] = _Engagement(
            Engager(e.person.name, url, e.person.headline, e.person.comment),
            e.competitor,
            e.post,
            e.commented,
        )
    if not best:
        return []
    async with client_session(ctx.client_id) as db:
        _, known = await existing_identities(db, ctx, set(), set(best))
        kept = []
        for url, e in best.items():
            if url in known:
                continue
            if await find_suppression(db, ctx, email=None, company_domain=None, linkedin_url=url):
                continue
            kept.append(e)
    return kept


async def _match(
    client_id: UUID, apollo_key: Credential, candidates: list[_Engagement], run: EngagerRun
) -> list[RawLead]:
    """Look the candidates up on Apollo by LinkedIn profile, 10 at a time."""
    source = factory.lead_source_for(apollo_key)
    found: list[RawLead] = []
    credits = 0
    urls = [e.person.profile_url for e in candidates]
    try:
        for start in range(0, len(urls), 10):
            people, used = await source.match_linkedin(urls[start : start + 10])
            found += people
            credits += used
    except ProviderAuthError:
        log.error("apollo key rejected: competitor engagers paused")
        await credentials.mark_invalid(apollo_key)
        run.skipped = "Apollo rejected the key"
    except ProviderOutOfCredits:
        run.skipped = "Apollo is out of credits"
    finally:
        if credits:
            async with client_session(client_id) as db:
                db.add(
                    CostRecord(
                        client_id=client_id,
                        source=SOURCE,
                        kind=CostKind.DATA_CREDIT,
                        quantity=credits,
                        cost_usd=get_settings().apollo_usd_per_credit * credits,
                        model="apollo",
                        call="match_engagers",
                    )
                )
                await db.commit()
    run.matched = len(found)
    return found


def _cost(amount: Decimal, call: str) -> CostEntry:
    return CostEntry(CostKind.DATA_CREDIT, 1, amount, model=MONID, call=call)
