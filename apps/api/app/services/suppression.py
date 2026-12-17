"""Suppression lists: client rows plus global rows (client_id NULL).

Checked during validation and again immediately before every push (CMP-04).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.tenancy import TenantContext
from app.models.enums import SuppressionReason
from app.models.suppression import Suppression
from app.services.urls import email_domain


@dataclass(frozen=True)
class SuppressionMatch:
    reason: SuppressionReason
    matched_on: str  # "email" | "domain" | "linkedin_url"
    is_global: bool


async def find_suppression(
    db: AsyncSession,
    ctx: TenantContext,
    *,
    email: str | None,
    company_domain: str | None,
    linkedin_url: str | None,
) -> SuppressionMatch | None:
    """Return a matching suppression for this identity, or None. Inputs must be normalised."""
    domains = {d for d in (email_domain(email), company_domain) if d}
    conditions = []
    if email:
        conditions.append(Suppression.email == email)
    if domains:
        conditions.append(Suppression.domain.in_(domains))
    if linkedin_url:
        conditions.append(Suppression.linkedin_url == linkedin_url)
    if not conditions:
        return None

    row = await db.scalar(
        select(Suppression)
        .where(or_(Suppression.client_id == ctx.client_id, Suppression.client_id.is_(None)))
        .where(or_(*conditions))
        .limit(1)
    )
    if row is None:
        return None
    matched_on = "email" if row.email else "domain" if row.domain else "linkedin_url"
    return SuppressionMatch(row.reason, matched_on, is_global=row.client_id is None)


@dataclass(frozen=True)
class SuppressionTarget:
    email: str | None = None
    domain: str | None = None
    linkedin_url: str | None = None


async def add_suppressions(
    db: AsyncSession,
    ctx: TenantContext,
    targets: Iterable[SuppressionTarget],
    reason: SuppressionReason,
) -> tuple[int, int]:
    """Insert client suppressions, skipping existing ones. Returns (created, duplicates)."""
    rows: list[dict[str, Any]] = [
        {"client_id": ctx.client_id, "reason": reason, **t.__dict__} for t in set(targets)
    ]
    if not rows:
        return 0, 0
    created = 0
    for start in range(0, len(rows), 1000):
        chunk = rows[start : start + 1000]
        result = await db.scalars(
            insert(Suppression).values(chunk).on_conflict_do_nothing().returning(Suppression.id)
        )
        created += len(result.all())
    return created, len(rows) - created
