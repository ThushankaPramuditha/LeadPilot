"""GET /leads, GET /leads/{id}."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.core.tenancy import Tenant, TenantDB
from app.models.enums import Channel, LeadSourceKind, LeadStatus
from app.schemas.lead import LeadDetail, LeadHistoryOut, LeadOut, LeadPage
from app.schemas.review import MessageSetOut
from app.services import leads as leads_service
from app.services import review as review_service

router = APIRouter(prefix="/leads", tags=["leads"])


@router.get("", response_model=LeadPage)
async def list_leads(
    ctx: Tenant,
    db: TenantDB,
    status: Annotated[list[LeadStatus] | None, Query()] = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    source: LeadSourceKind | None = None,
    channel: Channel | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> LeadPage:
    filters = leads_service.LeadFilters(
        status=status or (), min_score=min_score, source=source, channel=channel, q=q
    )
    items, total = await leads_service.list_leads(db, ctx, filters, limit=limit, offset=offset)
    return LeadPage(
        items=[LeadOut.model_validate(x) for x in items], total=total, limit=limit, offset=offset
    )


@router.get("/{lead_id}", response_model=LeadDetail)
async def get_lead(lead_id: UUID, ctx: Tenant, db: TenantDB) -> LeadDetail:
    lead, history, brief = await leads_service.get_lead(db, ctx, lead_id)
    return LeadDetail.model_validate(
        {
            **LeadOut.model_validate(lead).model_dump(),
            "seniority": lead.seniority,
            "industry": lead.industry,
            "company_size": lead.company_size,
            "location": lead.location,
            "source_ref": lead.source_ref,
            "rejected_reason": lead.rejected_reason,
            "last_contacted_at": lead.last_contacted_at,
            "history": [LeadHistoryOut.model_validate(h) for h in history],
            "messages": [
                MessageSetOut.model_validate(m)
                for m in await review_service.messages_for_lead(db, ctx, lead.id)
            ],
            "research": (
                {"brief": brief.brief, "sources": brief.sources, "created_at": brief.created_at}
                if brief
                else None
            ),
        }
    )
