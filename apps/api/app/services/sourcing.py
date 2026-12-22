"""Pull new leads from a client's lead source within its quota (SRC-01–03, SRC-05).

One run for one client:

1. Read: client, quota left today, budget, the Apollo key (the client's own or the
   platform's, ``services/credentials``), the search cursor
   and which Apollo people we already have. Then the transaction ends, so no
   database transaction stays open during provider calls.
2. Search the source (free) and enrich only new people (paid).

Two search sources: Loopster (free search, no emails) and Apollo (free search, paid
enrichment). With both set up, Loopster is asked for half of the leads first and Apollo
for the rest, so the two can be compared (``services.source_performance``) and Apollo
makes up what Loopster could not find. A source that is not set up, or capped for
costing too much, is left out.
3. Write: insert `new` leads (deduped), record data-credit costs, move the cursor,
   audit. Leads are validated afterwards (``services.validation``).

A failure part-way still stores what was already paid for.
"""

import hashlib
import logging
import math
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core import audit
from app.core.db import client_session, get_engine
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, IntegrationProvider, LeadSourceKind
from app.models.lead import Lead
from app.models.source_cursor import SourceCursor
from app.providers import factory
from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.factory import Credential
from app.providers.http import ProviderAuthError, ProviderError
from app.schemas.client import IcpProfile
from app.services import credentials, plans
from app.services.clients import is_profile_complete
from app.services.costs import month_to_date_spend
from app.services.lead_intake import LeadInput, insert_new_leads
from app.services.source_performance import source_capped
from app.services.urls import normalize_domain, normalize_email, normalize_linkedin_url

log = logging.getLogger(__name__)

SOURCE = LeadSourceKind.APOLLO
# The profile searches, in the order they run, and the provider each needs.
SEARCH_SOURCES = {
    LeadSourceKind.HIRING: IntegrationProvider.LOOPSTER,  # when the profile asks for it
    LeadSourceKind.LOOPSTER: IntegrationProvider.LOOPSTER,
    LeadSourceKind.APOLLO: IntegrationProvider.APOLLO,
}
REASONS = {
    LeadSourceKind.APOLLO: "found by lead search",
    LeadSourceKind.LOOPSTER: "found by lead search (Loopster)",
    LeadSourceKind.HIRING: "works at a company hiring for your roles",
}
_TEXT_LIMITS = {
    "first_name": 100,
    "last_name": 100,
    "title": 200,
    "company_name": 200,
    "seniority": 50,
    "industry": 100,
    "location": 200,
}


@dataclass
class SourcingRun:
    client_id: UUID
    requested: int = 0
    created_ids: list[UUID] = field(default_factory=list)
    duplicates: int = 0
    credits_used: int = 0
    skipped: str | None = None  # why nothing was requested
    error: str | None = None

    @property
    def created(self) -> int:
        return len(self.created_ids)


def profile_for(client: Client) -> ClientProfile:
    icp = IcpProfile.model_validate(client.icp or {})
    return ClientProfile(
        titles=icp.titles,
        seniorities=icp.seniorities,
        industries=icp.industries,
        company_size_min=icp.company_size_min,
        company_size_max=icp.company_size_max,
        locations=icp.locations,
        hiring_job_titles=icp.hiring.job_titles if icp.hiring else [],
        hiring_within_days=icp.hiring.posted_within_days if icp.hiring else None,
        hiring_min_jobs=icp.hiring.min_open_jobs if icp.hiring else None,
        hiring_leads_titles=icp.hiring_leads.job_titles if icp.hiring_leads else [],
        hiring_leads_days=icp.hiring_leads.posted_within_days if icp.hiring_leads else None,
        funding_within_days=icp.funding.within_days if icp.funding else None,
        funding_min_amount=icp.funding.min_amount_usd if icp.funding else None,
        tech_uses_any=icp.tech.uses_any if icp.tech else [],
        tech_not_using=icp.tech.not_using if icp.tech else [],
    )


def query_hash(profile: ClientProfile) -> str:
    return hashlib.sha256(profile.model_dump_json().encode()).hexdigest()


def _day_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


def _clip(value: str | None, key: str) -> str | None:
    return value[: _TEXT_LIMITS[key]] if value else None


def _safe(normalise: Callable[[str | None], str | None], value: str | None) -> str | None:
    try:
        return normalise(value)
    except ValueError:
        return None


def to_lead_input(raw: RawLead) -> LeadInput:
    """Normalise a source record. Malformed identity fields are dropped, not fatal."""
    email = _safe(normalize_email, raw.email)
    return LeadInput(
        first_name=_clip(raw.first_name, "first_name"),
        last_name=_clip(raw.last_name, "last_name"),
        title=_clip(raw.title, "title"),
        company_name=_clip(raw.company_name, "company_name"),
        company_domain=_safe(normalize_domain, raw.company_domain),
        email=email,
        linkedin_url=_safe(normalize_linkedin_url, raw.linkedin_url),
        company_linkedin_url=_safe(normalize_linkedin_url, raw.company_linkedin_url),
        seniority=_clip(raw.seniority, "seniority"),
        industry=_clip(raw.industry, "industry"),
        company_size=raw.company_size,
        location=_clip(raw.location, "location"),
        email_status=raw.email_status if email else LeadInput.email_status,
        signals=raw.signals or None,
    )


async def _sourced_today(db: AsyncSession, client_id: UUID, now: datetime) -> int:
    return (
        await db.scalar(
            select(func.count())
            .select_from(Lead)
            .where(
                Lead.client_id == client_id,
                Lead.source.in_(SEARCH_SOURCES),
                Lead.created_at >= _day_start(now),
            )
        )
    ) or 0


async def budget_exhausted(db: AsyncSession, client: Client, now: datetime | None = None) -> bool:
    if client.monthly_budget_usd is None:
        return False
    spend = await month_to_date_spend(db, TenantContext.system(client.id), now)
    return sum(spend.values(), Decimal(0)) >= client.monthly_budget_usd


@dataclass
class _Plan:
    source: LeadSourceKind
    credential: Credential
    profile: ClientProfile
    query_hash: str
    start_page: int
    limit: int
    exclude_refs: set[str]
    start_token: str | None = None
    known_companies: set[str] = field(default_factory=set)  # hiring: already used


async def _plan(
    db: AsyncSession,
    run: SourcingRun,
    limit: int | None,
    now: datetime,
    source: LeadSourceKind = SOURCE,
    share: float = 1.0,
) -> _Plan | None:
    """What one source should look for now; ``share`` of what is wanted (rounded up)."""
    client = await db.get(Client, run.client_id)
    if client is None:
        run.skipped = "client not found"
        return None
    if not is_profile_complete(client):
        run.skipped = "profile incomplete"
        return None
    credential = await credentials.resolve_active(db, client.id, SEARCH_SOURCES[source])
    if credential is None:
        run.skipped = "lead search is not set up"
        return None
    if await budget_exhausted(db, client, now):
        run.skipped = "monthly budget reached"
        return None
    if capped := await source_capped(db, client, source, now):
        run.skipped = capped
        return None

    if limit is None:  # scheduled run: what is left of today's quota
        wanted = max(client.daily_lead_quota - await _sourced_today(db, client.id, now), 0)
    else:  # explicit run (by hand): the caller's limit
        wanted = limit
    wanted = min(wanted, get_settings().sourcing_max_per_run)
    month_left = await plans.remaining_leads(db, client, now)
    if month_left is not None and month_left <= 0:
        run.skipped = "monthly lead limit reached"
        return None
    if month_left is not None:
        wanted = min(wanted, month_left)
    wanted = math.ceil(wanted * share)
    if wanted <= 0:
        run.skipped = "daily quota reached" if client.daily_lead_quota else "sourcing is off"
        return None

    profile = profile_for(client)
    qhash = query_hash(profile)
    cursor = await db.scalar(
        select(SourceCursor).where(
            SourceCursor.client_id == client.id, SourceCursor.source == source
        )
    )
    start_page, start_token = 1, None
    if cursor is not None and cursor.query_hash == qhash:
        if cursor.next_page is None:
            run.skipped = "no more search results; widen the ideal customer profile"
            return None
        start_page, start_token = cursor.next_page, cursor.next_token
    refs = await db.scalars(
        select(Lead.source_ref).where(
            Lead.client_id == client.id, Lead.source == source, Lead.source_ref.is_not(None)
        )
    )
    known: set[str] = set()
    if source == LeadSourceKind.HIRING:
        rows = await db.execute(
            select(Lead.company_linkedin_url, Lead.company_domain).where(
                Lead.client_id == client.id, Lead.source == source
            )
        )
        known = {v for row in rows for v in row if v}
    return _Plan(
        source,
        credential,
        profile,
        qhash,
        start_page,
        wanted,
        {r for r in refs if r},
        start_token,
        known,
    )


async def _save(
    db: AsyncSession, run: SourcingRun, plan: _Plan, result: SourcingResult, now: datetime
) -> None:
    ctx = TenantContext.system(run.client_id)
    intake = await insert_new_leads(
        db,
        ctx,
        [(raw.source_ref[:255], to_lead_input(raw)) for raw in result.leads],
        source=plan.source,
        reason=REASONS[plan.source],
        actor=ctx.actor,
    )
    run.created_ids = intake.created_ids
    run.duplicates = intake.duplicates
    run.credits_used = result.credits_used
    run.error = result.error

    if result.credits_used:
        db.add(
            CostRecord(
                client_id=run.client_id,
                source=plan.source,
                kind=CostKind.DATA_CREDIT,
                quantity=result.credits_used,
                cost_usd=get_settings().apollo_usd_per_credit * result.credits_used,
                model="apollo",
            )
        )

    cursor = await db.scalar(
        select(SourceCursor).where(
            SourceCursor.client_id == run.client_id, SourceCursor.source == plan.source
        )
    )
    if cursor is None:
        cursor = SourceCursor(
            client_id=run.client_id, source=plan.source, query_hash=plan.query_hash
        )
        db.add(cursor)
    cursor.query_hash = plan.query_hash
    cursor.next_page = result.next_page
    cursor.next_token = result.next_token
    cursor.total_available = result.total_available
    cursor.last_run_at = now
    cursor.last_error = result.error

    audit.record(
        db,
        ctx,
        "sourcing.run",
        target_type="source",
        target_id=plan.source.value,
        details={
            "requested": run.requested,
            "created": run.created,
            "duplicates": run.duplicates,
            "credits_used": run.credits_used,
            "out_of_credits": result.out_of_credits,
        },
    )
    await db.commit()


async def _record_failure(client_id: UUID, plan: _Plan, exc: ProviderError, now: datetime) -> None:
    if isinstance(exc, ProviderAuthError):
        await credentials.mark_invalid(plan.credential)
    async with client_session(client_id) as db:
        cursor = await db.scalar(
            select(SourceCursor).where(
                SourceCursor.client_id == client_id, SourceCursor.source == plan.source
            )
        )
        if cursor is None:
            cursor = SourceCursor(
                client_id=client_id,
                source=plan.source,
                query_hash=plan.query_hash,
                next_page=plan.start_page,
                next_token=plan.start_token,
            )
            db.add(cursor)
        cursor.last_run_at = now
        cursor.last_error = str(exc)[:1000]
        await db.commit()


IN_PROGRESS = "another lead search is already running for this client"


@asynccontextmanager
async def one_run_per_client(client_id: UUID) -> AsyncIterator[bool]:
    """A Postgres advisory lock per client, held for the whole run, so a manual run and
    the daily job (or two clicks) never pay Apollo twice for the same people. Yields
    False, without waiting, when another run holds it."""
    key = int.from_bytes(client_id.bytes[:8], "big", signed=True)
    async with get_engine().connect() as conn:
        got = bool(await conn.scalar(text("SELECT pg_try_advisory_lock(:k)"), {"k": key}))
        await conn.commit()
        try:
            yield got
        finally:
            if got:
                await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": key})
                await conn.commit()


async def run_sourcing(
    client_id: UUID, *, limit: int | None = None, now: datetime | None = None
) -> SourcingRun:
    """Source up to ``limit`` new leads; without a limit, what is left of today's quota."""
    async with one_run_per_client(client_id) as got:
        if not got:
            log.info("sourcing skipped client=%s reason=in progress", client_id)
            return SourcingRun(client_id=client_id, skipped=IN_PROGRESS)
        return await _run_sourcing(client_id, limit, now)


async def _search_sources(client_id: UUID) -> list[LeadSourceKind]:
    """The searches this client can use, in order (Apollo when none is set up, so the
    run says what is missing)."""
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        hiring = client is not None and bool(profile_for(client).hiring_leads_titles)
        found = [
            source
            for source, provider in SEARCH_SOURCES.items()
            if (source != LeadSourceKind.HIRING or hiring)
            and await credentials.resolve_active(db, client_id, provider) is not None
        ]
    return found or [SOURCE]


def _combined(client_id: UUID, runs: list[SourcingRun]) -> SourcingRun:
    out = SourcingRun(client_id=client_id)
    for r in runs:
        out.requested += r.requested
        out.created_ids += r.created_ids
        out.duplicates += r.duplicates
        out.credits_used += r.credits_used
    errors = [r.error for r in runs if r.error]
    out.error = "; ".join(errors) or None
    if not out.requested:  # nothing asked of any source: say why
        out.skipped = next((r.skipped for r in runs if r.skipped), None)
    return out


async def _run_sourcing(client_id: UUID, limit: int | None, now: datetime | None) -> SourcingRun:
    now = now or datetime.now(UTC)
    sources = await _search_sources(client_id)
    runs: list[SourcingRun] = []
    for i, source in enumerate(sources):
        last = i == len(sources) - 1
        share = 1.0 if last else 1 / (len(sources) - i)
        left = limit
        if limit is not None:  # an explicit run: what the earlier sources did not find
            left = limit - sum(r.created for r in runs)
            if left <= 0:
                break
        runs.append(await _run_source(client_id, source, left, share, now))
    return runs[0] if len(runs) == 1 else _combined(client_id, runs)


async def _run_source(
    client_id: UUID, source_kind: LeadSourceKind, limit: int | None, share: float, now: datetime
) -> SourcingRun:
    run = SourcingRun(client_id=client_id)
    async with client_session(client_id) as db:
        plan = await _plan(db, run, limit, now, source_kind, share)
    if plan is None:
        log.info(
            "sourcing skipped client=%s source=%s reason=%s", client_id, source_kind, run.skipped
        )
        return run
    run.requested = plan.limit

    try:
        if plan.source == LeadSourceKind.LOOPSTER:
            result = await factory.loopster_for(plan.credential).search_markets(
                plan.profile, plan.limit, state=plan.start_token, exclude_refs=plan.exclude_refs
            )
        elif plan.source == LeadSourceKind.HIRING:
            result = await factory.loopster_for(plan.credential).search_hiring(
                plan.profile,
                plan.limit,
                cursor=plan.start_token,
                exclude_refs=plan.exclude_refs,
                known_companies=plan.known_companies,
            )
        else:
            result = await factory.lead_source_for(plan.credential).search(
                plan.profile,
                plan.limit,
                start_page=plan.start_page,
                exclude_refs=plan.exclude_refs,
            )
    except ProviderError as exc:
        run.error = str(exc)
        await _record_failure(client_id, plan, exc, now)
        log.warning("sourcing failed client=%s error=%s", client_id, type(exc).__name__)
        return run

    async with client_session(client_id) as db:
        await _save(db, run, plan, result, now)
    log.info(
        "sourcing done client=%s source=%s created=%d duplicates=%d credits=%d",
        client_id,
        plan.source,
        run.created,
        run.duplicates,
        run.credits_used,
    )
    return run
