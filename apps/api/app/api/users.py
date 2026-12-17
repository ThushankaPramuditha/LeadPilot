"""GET /users, PATCH /users/{id}. POST /users/invite comes with email sending."""

from uuid import UUID

from fastapi import APIRouter

from app.core.tenancy import AdminTenant, Tenant, TenantDB
from app.schemas.user import UserOut, UserUpdate
from app.services import users as users_service

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=list[UserOut])
async def list_users(ctx: Tenant, db: TenantDB) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in await users_service.list_users(db, ctx)]


@router.patch("/{user_id}", response_model=UserOut)
async def update_user(user_id: UUID, body: UserUpdate, ctx: AdminTenant, db: TenantDB) -> UserOut:
    user = await users_service.update_role(db, ctx, user_id, body.role)
    return UserOut.model_validate(user)
