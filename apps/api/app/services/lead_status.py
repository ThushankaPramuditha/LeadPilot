"""The ONLY place lead.status changes (ARCHITECTURE.md §6.1).

``transition`` locks the lead row, validates the move against ``ALLOWED``, writes a
``lead_status_history`` row and updates the lead. It flushes but does not commit:
the caller owns the transaction.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import InvalidTransition
from app.models.enums import LeadStatus as S
from app.models.lead import Lead
from app.models.lead_status_history import LeadStatusHistory

ALLOWED: dict[S, frozenset[S]] = {
    S.NEW: frozenset({S.VERIFIED, S.REJECTED}),
    S.VERIFIED: frozenset({S.QUALIFIED, S.REJECTED}),
    S.QUALIFIED: frozenset({S.RESEARCHED, S.REJECTED}),
    S.RESEARCHED: frozenset({S.APPROVED, S.REJECTED}),
    S.APPROVED: frozenset({S.IN_SEQUENCE}),
    S.IN_SEQUENCE: frozenset({S.REPLIED, S.CLOSED}),
    S.REPLIED: frozenset({S.INTERESTED, S.NOT_NOW, S.CLOSED}),
    # Terminal in the MVP.
    S.INTERESTED: frozenset(),
    S.NOT_NOW: frozenset(),
    S.CLOSED: frozenset(),
    S.REJECTED: frozenset(),
}


def can_transition(current: S, to: S) -> bool:
    return to in ALLOWED[current]


async def transition(
    db: AsyncSession, lead: Lead, to: S, reason: str | None, actor: str
) -> LeadStatusHistory:
    # Re-read status under a row lock so concurrent tasks cannot both move the lead.
    await db.refresh(lead, attribute_names=["status"], with_for_update=True)
    current = lead.status
    if not can_transition(current, to):
        raise InvalidTransition(f"{current} -> {to} is not allowed")

    history = LeadStatusHistory(
        client_id=lead.client_id,
        lead_id=lead.id,
        from_status=current,
        to_status=to,
        reason=reason,
        actor=actor,
    )
    lead.status = to
    lead.status_reason = reason
    if to == S.REJECTED:
        lead.rejected_reason = reason
    db.add(history)
    await db.flush()
    return history
