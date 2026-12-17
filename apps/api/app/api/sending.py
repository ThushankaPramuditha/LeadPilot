"""Sending: per-channel status and the CSV hand-off of approved leads (§10.3, §13)."""

from fastapi import APIRouter
from fastapi.responses import Response

from app.core.tenancy import Tenant, TenantDB
from app.schemas.sending import ChannelStatusOut, ExportIn
from app.services import exports, sending

router = APIRouter(tags=["sending"])


@router.get("/sending", response_model=list[ChannelStatusOut])
async def sending_status(ctx: Tenant, db: TenantDB) -> list[ChannelStatusOut]:
    return [ChannelStatusOut.model_validate(s) for s in await sending.sending_status(db, ctx)]


@router.post(
    "/exports/approved",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "CSV of approved leads"}},
)
async def export_approved(body: ExportIn, ctx: Tenant, db: TenantDB) -> Response:
    text, count = await exports.export_approved(db, ctx, body.channel, mark_as_sent=body.mark_sent)
    name = f"approved-{body.channel.value}-leads.csv"
    return Response(
        content="\ufeff" + text,  # BOM: spreadsheets then read names as UTF-8
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Lead-Count": str(count),
        },
    )
