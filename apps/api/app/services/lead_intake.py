"""Creating `new` leads from any source (CSV upload, Apollo), with dedupe (VAL-01).

A lead is a duplicate when its normalised email or LinkedIn URL already belongs to a
lead of this client, or appears earlier in the same batch. The unique constraints
on ``leads`` are the final guard against a concurrent insert of the same identity.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.models.enums import EmailStatus, LeadSourceKind, LeadStatus
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory
from app.services.dedupe import existing_identities

CHUNK = 1000


@dataclass(frozen=True)
class LeadInput:
    """A lead ready to store: identity fields already normalised."""

    first_name: str | None = None
    last_name: str | None = None
    title: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    email: str | None = None
    linkedin_url: str | None = None
    company_linkedin_url: str | None = None
    seniority: str | None = None
    industry: str | None = None
    company_size: int | None = None
    location: str | None = None
    email_status: EmailStatus = EmailStatus.UNKNOWN
    signals: list[dict[str, Any]] | None = None  # schemas.lead.LeadSignal dicts


@dataclass
class IntakeResult:
    created_ids: list[uuid.UUID] = field(default_factory=list)
    duplicates: int = 0


async def insert_new_leads(
    db: AsyncSession,
    ctx: TenantContext,
    items: Sequence[tuple[str | None, LeadInput]],
    *,
    source: LeadSourceKind,
    reason: str,
    actor: str,
) -> IntakeResult:
    """Insert ``(source_ref, lead)`` pairs as `new` leads with a history row each.
    Flushes; the caller commits."""
    result = IntakeResult()
    emails = {lead.email for _, lead in items if lead.email}
    urls = {lead.linkedin_url for _, lead in items if lead.linkedin_url}
    seen_emails, seen_urls = await existing_identities(db, ctx, emails, urls)

    rows: list[dict[str, Any]] = []
    for source_ref, lead in items:
        if (lead.email and lead.email in seen_emails) or (
            lead.linkedin_url and lead.linkedin_url in seen_urls
        ):
            result.duplicates += 1
            continue
        if lead.email:
            seen_emails.add(lead.email)
        if lead.linkedin_url:
            seen_urls.add(lead.linkedin_url)
        rows.append(
            {
                **lead.__dict__,
                "id": uuid.uuid4(),
                "client_id": ctx.client_id,
                "source": source,
                "source_ref": source_ref,
                "status": LeadStatus.NEW,
            }
        )

    for start in range(0, len(rows), CHUNK):
        chunk = rows[start : start + CHUNK]
        # DO NOTHING also covers a concurrent insert of the same identity.
        inserted = (
            await db.scalars(insert(Lead).values(chunk).on_conflict_do_nothing().returning(Lead.id))
        ).all()
        result.created_ids.extend(inserted)
        result.duplicates += len(chunk) - len(inserted)
        if inserted:
            await db.execute(
                insert(LeadStatusHistory).values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "client_id": ctx.client_id,
                            "lead_id": lead_id,
                            "from_status": None,
                            "to_status": LeadStatus.NEW,
                            "reason": reason,
                            "actor": actor,
                        }
                        for lead_id in inserted
                    ]
                )
            )
    return result
