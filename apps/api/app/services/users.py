"""User management within one tenant."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.errors import NotFound, PermissionDenied
from app.core.tenancy import TenantContext
from app.models.enums import UserRole
from app.models.user import User


async def list_users(db: AsyncSession, ctx: TenantContext) -> Sequence[User]:
    result = await db.scalars(
        select(User).where(User.client_id == ctx.client_id).order_by(User.created_at)
    )
    return result.all()


async def update_role(db: AsyncSession, ctx: TenantContext, user_id: UUID, role: UserRole) -> User:
    user = await db.scalar(select(User).where(User.id == user_id, User.client_id == ctx.client_id))
    if user is None:
        raise NotFound("User not found")
    if not ctx.is_admin:
        raise PermissionDenied("Only admins can change roles")
    touches_platform_admin = UserRole.PLATFORM_ADMIN in (role, user.role)
    if touches_platform_admin and ctx.role != UserRole.PLATFORM_ADMIN:
        raise PermissionDenied("Only platform admins can grant or revoke platform admin")
    if user.role != role:
        audit.record(
            db,
            ctx,
            "user.role_changed",
            target_type="user",
            target_id=user.id,
            details={"from": user.role.value, "to": role.value},
        )
    user.role = role
    await db.commit()
    return user
