"""Interested report, CSV export, dashboard summary (RPT-01–03)."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response

from app.core.tenancy import Tenant, TenantDB
from app.models.client import Client
from app.schemas.reply import ReplyOut
from app.schemas.report import (
    DashboardSummary,
    InterestedItem,
    InterestedPage,
    RepliesByWeek,
    SourcePerformance,
    SourcesReport,
    WeekReplies,
)
from app.schemas.review import ReviewLead
from app.services import reports, source_performance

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


@router.get("/dashboard/sources", response_model=SourcesReport)
async def dashboard_sources(ctx: Tenant, db: TenantDB) -> SourcesReport:
    """Each lead source's results and cost over the last 30 days, and which get less."""
    client = await db.get(Client, ctx.client_id)
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found")
    r = await source_performance.report(db, client)
    return SourcesReport(
        window_days=r.window_days,
        min_leads=source_performance.MIN_LEADS,
        sources=[
            SourcePerformance(
                source=s.source.value,
                leads=s.leads,
                qualified=s.qualified,
                contacted=s.contacted,
                replied=s.replied,
                interested=s.interested,
                spend=s.spend,
                spend_month=s.spend_month,
                cost_per_qualified=s.cost_per_qualified,
                cost_per_reply=s.cost_per_reply,
                judged=s.judged,
                unpriced_credits=s.unpriced_credits,
                cut_reason=s.cut_reason,
                cap_usd=s.cap_usd,
            )
            for s in r.sources
        ],
        other_spend=r.other_spend,
        best=r.best.value if r.best else None,
        budget=r.budget,
    )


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
