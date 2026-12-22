"""new → verified → qualified | rejected (VAL-01–05, ARCHITECTURE.md §6.1, §10.2).

For a batch of one client's `new` leads:

1. Free checks per lead: suppression (client + global), recontact cooldown, a role
   mailbox (info@, sales@ ...) is not a person, and the lead needs some channel.
2. Paid email check (MillionVerifier) only for emails that still need one: not
   already verified by the source (when ``TRUST_SOURCE_VERIFIED_EMAILS``) and not
   ruled out above. Runs outside any database transaction.
3. Per lead, in its own transaction: store the email verdict, move to `verified`,
   score against the ICP, then `qualified` or `rejected`.

A lead with neither an email nor a LinkedIn profile but a full name and company (e.g.
from a CSV) is scored first; only if it would qualify is its work email looked up
(Monid email finder, paid only when found). Found: it goes on with that email, already
checked live. Not found, or no finder set up: rejected.

A lead whose email can't be checked now (no verifier connected, verifier down, out of
credits, budget reached) stays `new` and is picked up by a later run. A lead with an
undeliverable email but a LinkedIn profile goes on, for LinkedIn only.

Dedupe happens when leads are created (``services.lead_intake``): a duplicate is
never stored, so it never reaches this step.
"""

import logging
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm.costs import CostEntry
from app.config import get_settings
from app.core.db import client_session
from app.core.tenancy import TenantContext
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import (
    CostKind,
    EmailStatus,
    IntegrationProvider,
    LeadSourceKind,
    LeadStatus,
)
from app.models.lead import Lead
from app.providers import factory
from app.providers.factory import Credential
from app.providers.http import ProviderAuthError, ProviderError, ProviderOutOfCredits
from app.schemas.client import IcpProfile
from app.services import credentials
from app.services.costs import DbCostTracker
from app.services.lead_status import transition
from app.services.scoring import LeadFacts, score_lead, size_outside
from app.services.sourcing import budget_exhausted
from app.services.suppression import find_suppression
from app.services.uploads import can_find_email
from app.services.urls import normalize_email

log = logging.getLogger(__name__)

VERIFY_CHUNK = 10  # emails per verifier call batch; an account error loses at most this many

# Shared mailboxes, not a person: never worth a paid check or a cold email.
ROLE_LOCAL_PARTS = frozenset(
    {
        "admin",
        "billing",
        "careers",
        "contact",
        "enquiries",
        "help",
        "hello",
        "hr",
        "info",
        "inquiries",
        "jobs",
        "marketing",
        "noreply",
        "no-reply",
        "office",
        "press",
        "sales",
        "support",
        "team",
        "webmaster",
    }
)

# Sources whose own "verified" flag we accept (see TRUST_SOURCE_VERIFIED_EMAILS).
TRUSTED_SOURCES = frozenset({LeadSourceKind.APOLLO, LeadSourceKind.WEBSITE_VISITORS})


def is_role_address(email: str) -> bool:
    return email.split("@", 1)[0] in ROLE_LOCAL_PARTS


@dataclass
class ValidationRun:
    client_id: UUID
    verified: int = 0
    qualified: int = 0
    qualified_ids: list[UUID] = field(default_factory=list)
    rejected: int = 0
    deferred: int = 0  # left `new` for a later run
    checks: int = 0  # paid email checks made
    errors: int = 0
    notes: list[str] = field(default_factory=list)


@dataclass
class _Precheck:
    lead_id: UUID
    reject: str | None = None
    email_status: EmailStatus | None = None  # decided without a paid check
    needs_check: str | None = None  # email to verify
    find_email: dict[str, str | None] | None = None  # no channel yet: who to look up


async def _precheck(
    db: AsyncSession, ctx: TenantContext, lead: Lead, now: datetime, trust: bool
) -> _Precheck:
    check = _Precheck(lead.id)
    match = await find_suppression(
        db,
        ctx,
        email=lead.email,
        company_domain=lead.company_domain,
        linkedin_url=lead.linkedin_url,
    )
    if match is not None:
        scope = "global" if match.is_global else "client"
        check.reject = f"suppressed: {match.reason.value} ({scope}, by {match.matched_on})"
        return check
    cooldown = timedelta(days=get_settings().recontact_cooldown_days)
    if lead.last_contacted_at is not None and now - lead.last_contacted_at < cooldown:
        check.reject = f"contacted in the last {cooldown.days} days"
        return check
    if not lead.email and not lead.linkedin_url:
        if can_find_email(lead):
            check.find_email = {
                "first_name": lead.first_name,
                "last_name": lead.last_name,
                "domain": lead.company_domain,
                "company_name": lead.company_name,
                "linkedin_url": None,
            }
        else:
            check.reject = "no email or LinkedIn profile"
        return check
    if not lead.email:
        return check
    if is_role_address(lead.email):
        check.email_status = EmailStatus.INVALID
    elif trust and lead.email_status == EmailStatus.VALID and lead.source in TRUSTED_SOURCES:
        check.email_status = EmailStatus.VALID
    else:
        check.needs_check = lead.email
    return check


async def _verify(
    run: ValidationRun, integration: Credential | None, emails: list[str]
) -> dict[str, EmailStatus]:
    """Verdicts for as many emails as can be checked now; the rest stay unchecked."""
    verdicts: dict[str, EmailStatus] = {}
    if not emails:
        return verdicts
    if integration is None:
        run.notes.append("the email verifier is not set up")
        return verdicts
    verifier = factory.verifier_for(integration)
    for start in range(0, len(emails), VERIFY_CHUNK):
        chunk = emails[start : start + VERIFY_CHUNK]
        try:
            verdicts.update(await verifier.verify(chunk))
        except ProviderAuthError:
            run.notes.append("the verifier rejected the saved key")
            await credentials.mark_invalid(integration)
            break
        except ProviderOutOfCredits:
            run.notes.append("the verifier account is out of credits")
            break
        except ProviderError as exc:
            run.notes.append(f"verifier unavailable: {type(exc).__name__}")
            break
    run.checks = len(verdicts)
    return verdicts


def _facts(lead: Lead) -> LeadFacts:
    return LeadFacts(
        title=lead.title,
        seniority=lead.seniority,
        industry=lead.industry,
        company_size=lead.company_size,
        location=lead.location,
    )


async def _find_emails(
    run: ValidationRun,
    client_id: UUID,
    client: Client,
    leads: Sequence[Lead],
    checks: list[_Precheck],
    now: datetime,
) -> dict[UUID, str | None]:
    """Look up an email for each no-channel lead that would qualify. Returns the lead ids
    looked up (None: not found); a lead left out stays `new` for a later run."""
    wanted = [c for c in checks if c.find_email is not None and not c.reject]
    if not wanted:
        return {}
    by_id = {lead.id: lead for lead in leads}
    icp = IcpProfile.model_validate(client.icp or {})
    for check in wanted:
        lead = by_id[check.lead_id]
        score = score_lead(_facts(lead), icp).score
        if (too := size_outside(lead.company_size, icp)) is not None:
            check.reject = too
        elif score < client.score_threshold:
            check.reject = f"ICP score {score} < {client.score_threshold}"
    wanted = [c for c in wanted if not c.reject]
    async with client_session(client_id) as db:
        credential = await credentials.resolve_active(db, client_id, IntegrationProvider.MONID)
        over_budget = bool(wanted) and await budget_exhausted(db, client, now)
    if credential is None:
        for check in wanted:
            check.reject = "no email or LinkedIn profile (the email finder is not set up)"
        return {}
    if over_budget:
        run.notes.append("monthly budget reached: email lookups wait")
        return {}

    finder = factory.monid_for(credential)
    found: dict[UUID, str | None] = {}
    for check in wanted:
        assert check.find_email is not None
        try:
            email, cost = await finder.find_email(**check.find_email)
        except ProviderAuthError:
            await credentials.mark_invalid(credential)
            run.notes.append("the email finder rejected the saved key")
            break
        except ProviderOutOfCredits:
            run.notes.append("the email finder balance is empty")
            break
        except ProviderError as exc:
            run.notes.append(f"email lookup failed: {type(exc).__name__}")
            email, cost = None, Decimal(0)
        try:
            email = normalize_email(email) if email else None
        except ValueError:
            email = None
        found[check.lead_id] = email
        await DbCostTracker(client_id, check.lead_id).record(
            [CostEntry(CostKind.DATA_CREDIT, 1, cost, model="monid", call="find_email")]
        )
    return found


def _channels_left(lead: Lead, email_status: EmailStatus) -> bool:
    return bool(lead.linkedin_url) or (bool(lead.email) and email_status != EmailStatus.INVALID)


async def _finish(
    db: AsyncSession,
    run: ValidationRun,
    client: Client,
    lead: Lead,
    check: _Precheck,
    verdicts: dict[str, EmailStatus],
    found: dict[UUID, str | None] | None = None,
) -> None:
    """Move one lead on. Assumes it is still `new` (re-checked under the row lock)."""
    actor = "system:validation"
    if check.reject:
        await transition(db, lead, LeadStatus.REJECTED, check.reject, actor)
        run.rejected += 1
        return
    if check.find_email is not None:
        if found is None or lead.id not in found:
            run.deferred += 1  # finder down or budget reached: try again later
            return
        email = found[lead.id]
        taken = email and await db.scalar(
            select(Lead.id).where(Lead.client_id == lead.client_id, Lead.email == email)
        )
        if not email or taken:
            await transition(
                db, lead, LeadStatus.REJECTED, "no email found and no LinkedIn profile", actor
            )
            run.rejected += 1
            return
        lead.email = email
        check.email_status = EmailStatus.VALID  # checked live by the email finder

    status = check.email_status
    if check.needs_check:
        status = verdicts.get(check.needs_check)
        if status is None:
            run.deferred += 1
            return
    if status is not None:
        lead.email_status = status
    if not _channels_left(lead, lead.email_status):
        await transition(db, lead, LeadStatus.REJECTED, "email undeliverable, no LinkedIn", actor)
        run.rejected += 1
        return

    email_note = f"email {lead.email_status.value}" if lead.email else "LinkedIn only"
    await transition(db, lead, LeadStatus.VERIFIED, f"checks passed ({email_note})", actor)
    run.verified += 1

    icp = IcpProfile.model_validate(client.icp or {})
    result = score_lead(_facts(lead), icp)
    lead.icp_score = result.score
    if (too := size_outside(lead.company_size, icp)) is not None:
        await transition(db, lead, LeadStatus.REJECTED, too, actor)
        run.rejected += 1
    elif result.score >= client.score_threshold:
        await transition(
            db,
            lead,
            LeadStatus.QUALIFIED,
            f"ICP score {result.score} >= {client.score_threshold}",
            actor,
        )
        run.qualified += 1
        run.qualified_ids.append(lead.id)
    else:
        await transition(
            db,
            lead,
            LeadStatus.REJECTED,
            f"ICP score {result.score} < {client.score_threshold}",
            actor,
        )
        run.rejected += 1


async def validate_leads(
    client_id: UUID,
    lead_ids: list[UUID] | None = None,
    *,
    limit: int | None = None,
    now: datetime | None = None,
) -> ValidationRun:
    """Validate ``lead_ids`` (or the oldest `new` leads) of one client."""
    now = now or datetime.now(UTC)
    settings = get_settings()
    run = ValidationRun(client_id=client_id)
    ctx = TenantContext.system(client_id)

    # 1. free checks
    async with client_session(client_id) as db:
        client = await db.get(Client, client_id)
        if client is None:
            run.notes.append("client not found")
            return run
        query = select(Lead).where(Lead.client_id == client_id, Lead.status == LeadStatus.NEW)
        if lead_ids is not None:
            query = query.where(Lead.id.in_(lead_ids))
        leads = (
            await db.scalars(
                query.order_by(Lead.created_at, Lead.id).limit(
                    limit or settings.validation_batch_size
                )
            )
        ).all()
        checks = [
            await _precheck(db, ctx, lead, now, settings.trust_source_verified_emails)
            for lead in leads
        ]
        integration = await credentials.resolve_active(db, client_id, IntegrationProvider.VERIFIER)
        to_check = list(dict.fromkeys(c.needs_check for c in checks if c.needs_check))
        if to_check and await budget_exhausted(db, client, now):
            run.notes.append("monthly budget reached")
            to_check = []
            integration = None
    if not leads:
        return run

    # 2a. email lookups for leads with no channel, only if they would qualify
    found = await _find_emails(run, client_id, client, leads, checks, now)

    # 2b. paid email checks, outside any transaction
    verdicts = await _verify(run, integration, to_check)
    if run.checks:
        # Split by lead source: each checked email is charged to the source of its lead.
        source_of = {c.needs_check: lead.source for lead, c in zip(leads, checks, strict=True)}
        per_source = Counter(source_of.get(email) for email in verdicts)
        async with client_session(client_id) as db:
            db.add_all(
                CostRecord(
                    client_id=client_id,
                    source=source,
                    kind=CostKind.VERIFICATION,
                    quantity=n,
                    cost_usd=settings.verifier_usd_per_check * n,
                    model="millionverifier",
                )
                for source, n in per_source.items()
            )
            await db.commit()

    # 3. one transaction per lead: a failure never blocks the rest of the batch
    for check in checks:
        async with client_session(client_id) as db:
            try:
                lead = await db.get(Lead, check.lead_id, with_for_update=True)
                client = await db.get(Client, client_id)
                if lead is None or client is None or lead.status != LeadStatus.NEW:
                    continue  # already handled by another run
                await _finish(db, run, client, lead, check, verdicts, found)
                await db.commit()
            except Exception:
                await db.rollback()
                run.errors += 1
                log.exception("validation failed client=%s lead=%s", client_id, check.lead_id)

    log.info(
        "validation done client=%s verified=%d qualified=%d rejected=%d deferred=%d checks=%d",
        client_id,
        run.verified,
        run.qualified,
        run.rejected,
        run.deferred,
        run.checks,
    )
    return run
