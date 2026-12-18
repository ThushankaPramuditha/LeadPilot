"""Interested report, CSV export, dashboard summary (RPT-01–03)."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.tenancy import Tenant, TenantDB
from app.schemas.reply import ReplyOut
from app.schemas.report import (
    DashboardSummary,
    InterestedItem,
    InterestedPage,
    RepliesByWeek,
    WeekReplies,
)
from app.schemas.review import ReviewLead
from app.services import reports

router = APIRouter(tags=["reports"])


@router.get("/reports/interested", response_model=InterestedPage)
async def interested(
    ctx: Tenant,
    db: TenantDB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> InterestedPage:
    rows, total = await reports.interested(db, ctx, limit=limit, offset=offset)
    return InterestedPage(
        items=[
            InterestedItem(
                lead=ReviewLead.model_validate(r.lead),
                reply=ReplyOut.model_validate(r.reply) if r.reply else None,
            )
            for r in rows
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/reports/interested.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "CSV of interested leads"}},
)
async def interested_csv(ctx: Tenant, db: TenantDB) -> Response:
    text, count = await reports.export_interested(db, ctx)
    return Response(
        content="\ufeff" + text,  # BOM: spreadsheets then read names as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="interested-leads.csv"',
            "X-Lead-Count": str(count),
        },
    )


@router.get("/dashboard/summary", response_model=DashboardSummary)
async def dashboard_summary(ctx: Tenant, db: TenantDB) -> DashboardSummary:
    s = await reports.summary(db, ctx)
    return DashboardSummary.model_validate(s, from_attributes=True)


@router.get("/dashboard/replies", response_model=RepliesByWeek)
async def dashboard_replies(
    ctx: Tenant,
    db: TenantDB,
    weeks: Annotated[int, Query(ge=1, le=reports.MAX_WEEKS)] = 12,
) -> RepliesByWeek:
    series = await reports.replies_by_week(db, ctx, weeks=weeks)
    return RepliesByWeek(
        weeks=[WeekReplies.model_validate(w, from_attributes=True) for w in series]
    )
