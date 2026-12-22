"""Review queue: list, approve, reject, edit (QA-01–04, §13)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.tenancy import Tenant, TenantDB
from app.schemas.lead import LeadOut
from app.schemas.review import (
    EditIn,
    MessageSetOut,
    RejectIn,
    ReviewItem,
    ReviewLead,
    ReviewPage,
)
from app.services import review as review_service

router = APIRouter(prefix="/review", tags=["review"])


@router.get("", response_model=ReviewPage)
async def list_review(
    ctx: Tenant,
    db: TenantDB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewPage:
    items, total = await review_service.list_queue(db, ctx, limit=limit, offset=offset)
    return ReviewPage(
        items=[
            ReviewItem(
                message_set=MessageSetOut.model_validate(i.message_set),
                lead=ReviewLead.model_validate(i.lead),
            )
            for i in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/sent", response_model=ReviewPage)
async def list_sent(
    ctx: Tenant,
    db: TenantDB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ReviewPage:
    """Messages already sent, newest first (read-only)."""
    items, total = await review_service.list_sent(db, ctx, limit=limit, offset=offset)
    return ReviewPage(
        items=[
            ReviewItem(
                message_set=MessageSetOut.model_validate(i.message_set),
                lead=ReviewLead.model_validate(i.lead),
            )
            for i in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/{message_set_id}/approve", response_model=MessageSetOut)
async def approve(message_set_id: UUID, ctx: Tenant, db: TenantDB) -> MessageSetOut:
    return MessageSetOut.model_validate(await review_service.approve(db, ctx, message_set_id))


@router.post("/{message_set_id}/reject", response_model=LeadOut)
async def reject(message_set_id: UUID, body: RejectIn, ctx: Tenant, db: TenantDB) -> LeadOut:
    return LeadOut.model_validate(await review_service.reject(db, ctx, message_set_id, body.reason))


@router.put("/{message_set_id}", response_model=MessageSetOut)
async def edit(message_set_id: UUID, body: EditIn, ctx: Tenant, db: TenantDB) -> MessageSetOut:
    """Save edited messages as a new version and re-run QA on it."""
    return MessageSetOut.model_validate(
        await review_service.edit(db, ctx, message_set_id, body.variables)
    )
