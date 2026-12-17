"""Replies: list and classify by hand (CLS-01–03, §10.6)."""

import logging
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query

from app.agents.classifier import Referral, ReplyClassification, ReplyLabel
from app.core.tenancy import Tenant, TenantDB
from app.schemas.reply import ClassifyIn, ReplyItem, ReplyOut, ReplyPage
from app.schemas.review import ReviewLead
from app.services import replies as reply_service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/replies", tags=["replies"])


def _queue_alert(client_id: UUID, reply_id: UUID) -> None:
    """Send the interested alert from a worker; the safety-net job retries if queuing fails."""
    from app.tasks.classifier import send_alert

    try:
        send_alert.apply_async((str(client_id), str(reply_id)), retry=False)
    except Exception as exc:  # noqa: BLE001 - the classification is saved either way
        log.warning("could not queue alert for reply %s: %s", reply_id, type(exc).__name__)


@router.get("", response_model=ReplyPage)
async def list_replies(
    ctx: Tenant,
    db: TenantDB,
    needs_review: bool | None = None,
    classification: ReplyLabel | Literal["unclassified"] | None = None,
    lead_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReplyPage:
    rows, total = await reply_service.list_replies(
        db,
        ctx,
        needs_review=needs_review,
        classification=classification,
        lead_id=lead_id,
        limit=limit,
        offset=offset,
    )
    return ReplyPage(
        items=[
            ReplyItem(
                reply=ReplyOut.model_validate(r.reply), lead=ReviewLead.model_validate(r.lead)
            )
            for r in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.put("/{reply_id}/classification", response_model=ReplyOut)
async def classify(reply_id: UUID, body: ClassifyIn, ctx: Tenant, db: TenantDB) -> ReplyOut:
    """Set the label by hand. The lead moves as for an automatic classification."""
    result = ReplyClassification(
        label=body.label,
        confidence=1.0,
        follow_up_date=body.follow_up_date if body.label == "not_now" else None,
        referral=(
            Referral(**body.referral.model_dump())
            if body.label == "referral" and body.referral
            else None
        ),
        summary=body.summary.strip(),
    )
    reply, alert = await reply_service.classify_by_hand(db, ctx, reply_id, result)
    if alert:
        _queue_alert(ctx.client_id, reply.id)
    return ReplyOut.model_validate(reply)
