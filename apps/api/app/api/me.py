"""GET /me, PUT /me/password: the signed-in user's own account."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.errors import NotFound
from app.core.tenancy import Tenant, TenantDB
from app.models.client import Client
from app.models.enums import ClientMode, UserRole
from app.models.user import User
from app.services import auth as auth_service

router = APIRouter(prefix="/me", tags=["me"])


class MeOut(BaseModel):
    id: uuid.UUID
    email: str
    role: UserRole
    client_id: uuid.UUID
    client_name: str
    mode: ClientMode
    has_password: bool
    google_linked: bool


class PasswordChange(BaseModel):
    current_password: str | None = Field(
        default=None, max_length=200, description="Required if a password is already set"
    )
    new_password: str = Field(max_length=200)


@router.get("", response_model=MeOut)
async def me(ctx: Tenant, db: TenantDB) -> MeOut:
    row = (
        await db.execute(
            select(User, Client.name, Client.mode)
            .join(Client, Client.id == User.client_id)
            .where(User.id == ctx.user_id, User.client_id == ctx.client_id)
        )
    ).first()
    if row is None:
        raise NotFound("User not found")
    user, client_name, mode = row
    return MeOut(
        id=user.id,
        email=user.email,
        role=user.role,
        client_id=user.client_id,
        client_name=client_name,
        mode=mode,
        has_password=user.password_hash is not None,
        google_linked=(user.auth_provider_id or "").startswith(auth_service.GOOGLE_PREFIX),
    )


@router.put("/password", status_code=204)
async def change_password(body: PasswordChange, ctx: Tenant, db: TenantDB) -> None:
    await auth_service.change_password(db, ctx, body.current_password, body.new_password)
