"""A client's LinkedIn accounts and inboxes for sending (onboarding, phase 3).

GET /senders, POST /senders/linkedin, POST /senders/{id}/refresh,
POST /senders/{id}/pin, POST /senders/email, DELETE /senders/{id}.
"""

from uuid import UUID

from fastapi import APIRouter, Response

from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.schemas.senders import InboxConnectIn, LinkedInConnectIn, PinIn, SenderOut
from app.services import senders as senders_service

router = APIRouter(prefix="/senders", tags=["senders"])


@router.get("", response_model=list[SenderOut])
async def list_senders(ctx: Tenant, db: TenantDB) -> list[SenderOut]:
    return [SenderOut.model_validate(s) for s in await senders_service.list_senders(db, ctx)]


@router.post("/linkedin", response_model=SenderOut, status_code=201)
async def connect_linkedin(body: LinkedInConnectIn, ctx: AdminTenant, db: TenantDB) -> SenderOut:
    """Start signing in to LinkedIn through the sending tool. The password is passed on,
    never stored. Poll /refresh; LinkedIn may ask for a code (/pin)."""
    row = await senders_service.connect_linkedin(
        db, ctx, str(body.email), body.password.get_secret_value(), body.country
    )
    return SenderOut.model_validate(row)


@router.post("/{sender_id}/refresh", response_model=SenderOut)
async def refresh(sender_id: UUID, ctx: Tenant, db: TenantDB) -> SenderOut:
    """How the LinkedIn sign-in is going."""
    return SenderOut.model_validate(await senders_service.refresh(db, ctx, sender_id))


@router.post("/{sender_id}/pin", response_model=SenderOut)
async def submit_pin(sender_id: UUID, body: PinIn, ctx: AdminTenant, db: TenantDB) -> SenderOut:
    """The code LinkedIn sent to finish signing in."""
    return SenderOut.model_validate(await senders_service.submit_pin(db, ctx, sender_id, body.pin))


@router.post("/email", response_model=SenderOut, status_code=201)
async def connect_inbox(body: InboxConnectIn, ctx: AdminTenant, db: TenantDB) -> SenderOut:
    """Connect an inbox (IMAP/SMTP; an app password for Gmail and Outlook). The password
    is passed on to the sending tool, never stored."""
    row = await senders_service.connect_inbox(
        db,
        ctx,
        email=str(body.email),
        first_name=body.first_name,
        last_name=body.last_name,
        kind=body.kind,
        password=body.password.get_secret_value(),
        imap_host=body.imap_host,
        imap_port=body.imap_port,
        smtp_host=body.smtp_host,
        smtp_port=body.smtp_port,
    )
    return SenderOut.model_validate(row)


@router.delete("/{sender_id}", status_code=204)
async def remove(sender_id: UUID, ctx: AdminTenant, db: TenantDB) -> Response:
    """Disconnect the account from the sending tool and remove it."""
    await senders_service.remove(db, ctx, sender_id)
    return Response(status_code=204)
