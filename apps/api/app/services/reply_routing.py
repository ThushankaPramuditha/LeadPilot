"""Map a reply's classification to the lead's status (§10.6, CLS-03).

| Label | Lead (only from `replied`) | Reply |
| --- | --- | --- |
| interested | `interested`, then alert the client admins | |
| not_now | `not_now`, ``follow_up_date`` kept on the reply | |
| out_of_office | stays `replied` | ``needs_review`` |
| referral | stays `replied`; the referred person is kept on the reply | ``needs_review`` |
| not_interested | `closed` | |
| unsubscribe | `closed` (`rejected` if never sent); email + LinkedIn suppressed | |

Unsubscribe always suppresses, whatever the lead's status: a later reply must never
undo a request to stop. Other labels only move a lead that is still `replied`, so
classifying a second reply (or reclassifying one) never reopens a closed lead.

``route`` changes the session only; the caller commits, then sends the alert.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.classifier import ReplyClassification
from app.core.tenancy import TenantContext
from app.models.enums import LeadStatus, SuppressionReason
from app.models.lead import Lead
from app.models.reply import Reply
from app.services.lead_status import transition
from app.services.suppression import SuppressionTarget, add_suppressions

STATUS_FOR: dict[str, LeadStatus] = {
    "interested": LeadStatus.INTERESTED,
    "not_now": LeadStatus.NOT_NOW,
    "not_interested": LeadStatus.CLOSED,
    "unsubscribe": LeadStatus.CLOSED,
}
REVIEW_LABELS = frozenset({"out_of_office", "referral"})


@dataclass(frozen=True)
class Routed:
    status_changed: bool
    alert: bool  # an interested alert is due (the caller sends it after commit)


def store(
    reply: Reply,
    result: ReplyClassification,
    *,
    actor: str,
    now: datetime,
    needs_review: bool,
) -> None:
    reply.classification = result.label
    reply.confidence = result.confidence
    reply.summary = result.summary or None
    reply.follow_up_date = result.follow_up_date
    reply.referral = result.referral.model_dump() if result.referral else None
    reply.classified_at = now
    reply.classified_by = actor
    reply.needs_review = needs_review


async def _suppress(db: AsyncSession, ctx: TenantContext, lead: Lead) -> None:
    targets = []
    if lead.email:
        targets.append(SuppressionTarget(email=lead.email))
    if lead.linkedin_url:
        targets.append(SuppressionTarget(linkedin_url=lead.linkedin_url))
    await add_suppressions(db, ctx, targets, SuppressionReason.UNSUBSCRIBED)


async def route(
    db: AsyncSession,
    ctx: TenantContext,
    reply: Reply,
    lead: Lead,
    result: ReplyClassification,
    *,
    actor: str,
    now: datetime,
    reviewed: bool = False,
) -> Routed:
    """Store the classification and apply it to the lead.

    ``reviewed``: a person chose the label, so the reply leaves the review queue even
    for out-of-office and referral replies.
    """
    store(
        reply,
        result,
        actor=actor,
        now=now,
        needs_review=not reviewed and result.label in REVIEW_LABELS,
    )
    reason = f"reply classified {result.label}"
    changed = False

    if result.label == "unsubscribe":
        await _suppress(db, ctx, lead)
        if lead.status == LeadStatus.APPROVED:
            await transition(db, lead, LeadStatus.REJECTED, reason, actor)
            changed = True
        elif lead.status in (LeadStatus.IN_SEQUENCE, LeadStatus.REPLIED):
            await transition(db, lead, LeadStatus.CLOSED, reason, actor)
            changed = True
        return Routed(changed, alert=False)

    to = STATUS_FOR.get(result.label)
    if to is not None and lead.status == LeadStatus.REPLIED:
        await transition(db, lead, to, reason, actor)
        changed = True
    alert = result.label == "interested" and lead.status == LeadStatus.INTERESTED
    return Routed(changed, alert=alert and reply.alerted_at is None)
