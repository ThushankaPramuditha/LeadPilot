"""POST /uploads/leads, POST /uploads/suppressions (CSV, multipart)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Form, HTTPException, UploadFile, status

from app.api.queueing import queue_checks
from app.core.tenancy import Tenant, TenantDB
from app.models.enums import SuppressionReason
from app.schemas.upload import LeadUploadResult, UploadResult
from app.services import uploads as uploads_service

router = APIRouter(prefix="/uploads", tags=["uploads"])

# Unsubscribes come from webhooks, not uploads.
UploadableReason = Literal["customer", "competitor", "do_not_contact"]


async def _read(file: UploadFile) -> bytes:
    content = await file.read(uploads_service.MAX_UPLOAD_BYTES + 1)
    if len(content) > uploads_service.MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "File too large (max 5 MB)")
    return content


def _bad_csv(exc: uploads_service.CsvFormatError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


@router.post("/leads", response_model=LeadUploadResult)
async def upload_leads(file: UploadFile, ctx: Tenant, db: TenantDB) -> LeadUploadResult:
    try:
        parsed = uploads_service.parse_leads_csv(await _read(file))
    except uploads_service.CsvFormatError as exc:
        raise _bad_csv(exc) from exc
    result = await uploads_service.import_leads(
        db, ctx, parsed, filename=file.filename or "upload.csv", actor=ctx.actor
    )
    out = LeadUploadResult.model_validate(result)
    if result.lead_ids:
        # Start checking now rather than at the next 10-minute run.
        out.checks_queued = queue_checks(str(ctx.client_id))
    return out


@router.post("/suppressions", response_model=UploadResult)
async def upload_suppressions(
    file: UploadFile,
    reason: Annotated[UploadableReason, Form()],
    ctx: Tenant,
    db: TenantDB,
) -> UploadResult:
    try:
        parsed = uploads_service.parse_suppressions_csv(await _read(file))
    except uploads_service.CsvFormatError as exc:
        raise _bad_csv(exc) from exc
    result = await uploads_service.import_suppressions(db, ctx, parsed, SuppressionReason(reason))
    return UploadResult.model_validate(result)
