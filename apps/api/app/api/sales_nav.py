"""Sales Navigator lists: POST /sourcing/sales-nav starts one, GET lists them."""

from fastapi import APIRouter

from app.core.db import tenant_session
from app.core.errors import Unprocessable
from app.core.tenancy import AdminTenant, Tenant
from app.models.client import Client
from app.models.enums import ClientMode
from app.schemas.sourcing import SalesNavOrderIn, SalesNavOrderOut
from app.services import sales_nav

router = APIRouter(prefix="/sourcing/sales-nav", tags=["sourcing"])


@router.post("", response_model=SalesNavOrderOut, status_code=201)
async def start(body: SalesNavOrderIn, ctx: AdminTenant) -> SalesNavOrderOut:
    """Turn a Sales Navigator people search into leads (Copilot only). Runs on the data
    provider's own LinkedIn accounts, never ours. Takes minutes to hours; the people
    arrive as new leads when it finishes, then go through the usual checks."""
    async with tenant_session(ctx) as db:
        client = await db.get(Client, ctx.client_id)
        if client is not None and client.mode == ClientMode.AUTOPILOT:
            raise Unprocessable("Lists by hand are part of Copilot; Autopilot finds leads daily")
        order = await sales_nav.start_order(db, ctx, body.search_url, body.limit)
        return SalesNavOrderOut.model_validate(order)


@router.get("", response_model=list[SalesNavOrderOut])
async def recent(ctx: Tenant) -> list[SalesNavOrderOut]:
    async with tenant_session(ctx) as db:
        orders = await sales_nav.list_orders(db, ctx.client_id)
        return [SalesNavOrderOut.model_validate(o) for o in orders]
