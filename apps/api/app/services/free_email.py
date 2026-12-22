"""A free work email for a qualified lead, from Loopster, before any paid lookup.

For a lead with a LinkedIn profile and no usable email, Loopster's free lookup is
tried once. Its answer is kept only when the email's domain is the person's current
company's (an old employer's address bounces) and the email verifier says it is valid.
Otherwise nothing changes, and the paid finder (``services.company_signals``) still
runs. A lead is looked up once: a $0 Loopster cost row marks it.

Optional: with no active Loopster key, or no email verifier, nothing happens.
"""

import logging
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from app.config import get_settings
from app.core.db import client_session
from app.models.client import Client
from app.models.cost_record import CostRecord
from app.models.enums import CostKind, EmailStatus, IntegrationProvider
from app.models.lead import Lead
from app.providers import factory
from app.providers.http import ProviderAuthError, ProviderError
from app.providers.sources.loopster import NAME
from app.services import credentials
from app.services.sourcing import budget_exhausted
from app.services.urls import normalize_email

log = logging.getLogger(__name__)

CALL = "find_email"


def needs_email(lead: Lead) -> bool:
    return not lead.email or lead.email_status == EmailStatus.INVALID


async def find_free_email(client_id: UUID, lead_id: UUID) -> str | None:
    """Look the lead's work email up on Loopster; store and return it when it checks out."""
    async with client_session(client_id) as db:
        lead = await db.get(Lead, lead_id)
        client = await db.get(Client, client_id)
        if lead is None or client is None or not lead.linkedin_url or not needs_email(lead):
            return None
        looked_up = await db.scalar(
            select(CostRecord.id)
            .where(CostRecord.lead_id == lead_id, CostRecord.model == NAME, CostRecord.call == CALL)
            .limit(1)
        )
        loopster = await credentials.resolve_active(db, client_id, IntegrationProvider.LOOPSTER)
        verifier = await credentials.resolve_active(db, client_id, IntegrationProvider.VERIFIER)
        if looked_up or loopster is None or verifier is None:
            return None
        if await budget_exhausted(db, client, None):  # the verifier check is paid
            return None
        linkedin_url, domain, source = lead.linkedin_url, lead.company_domain, lead.source

    try:
        found = await factory.loopster_for(loopster).find_work_email(linkedin_url, domain)
    except ProviderAuthError:
        log.error("loopster key rejected: free email lookups paused")
        await credentials.mark_invalid(loopster)
        return None
    except ProviderError as exc:
        log.warning("loopster email lookup failed lead=%s: %s", lead_id, type(exc).__name__)
        return None

    rows = [
        CostRecord(
            client_id=client_id,
            lead_id=lead_id,
            source=source,
            kind=CostKind.DATA_CREDIT,
            quantity=1,
            cost_usd=Decimal(0),
            model=NAME,
            call=CALL,
        )
    ]
    email: str | None = None
    if found is not None and found.domain_matches:
        try:
            email = normalize_email(found.email)
        except ValueError:
            email = None
    status = EmailStatus.UNKNOWN
    if email:
        try:
            status = (await factory.verifier_for(verifier).verify([email])).get(
                email, EmailStatus.UNKNOWN
            )
        except ProviderAuthError:
            await credentials.mark_invalid(verifier)
        except ProviderError as exc:
            log.warning("verifying a found email failed lead=%s: %s", lead_id, type(exc).__name__)
        else:
            rows.append(
                CostRecord(
                    client_id=client_id,
                    lead_id=lead_id,
                    source=source,
                    kind=CostKind.VERIFICATION,
                    quantity=1,
                    cost_usd=get_settings().verifier_usd_per_check,
                    model="millionverifier",
                )
            )

    async with client_session(client_id) as db:
        db.add_all(rows)
        stored = None
        if email and status == EmailStatus.VALID:
            lead = await db.get(Lead, lead_id)
            taken = await db.scalar(
                select(Lead.id).where(Lead.client_id == client_id, Lead.email == email)
            )
            if lead is not None and not taken and needs_email(lead):
                lead.email = email
                lead.email_status = EmailStatus.VALID
                stored = email
        await db.commit()
    return stored
