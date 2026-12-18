"""TenantContext resolution (ARCHITECTURE.md §11, SEC-01).

Every authenticated request resolves ``TenantContext(client_id, user_id, role)``
from its JWT. Services take the context as an argument, and request work uses a
database session that RLS restricts to ``ctx.client_id``.
"""

from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import AuthError, TokenVerifier, get_token_verifier
from app.core.db import system_session, tenant_session
from app.models.enums import UserRole
from app.models.user import User


@dataclass(frozen=True)
class TenantContext:
    client_id: UUID
    user_id: UUID | None  # None: background work for the client (sourcing, validation)
    role: UserRole

    @classmethod
    def system(cls, client_id: UUID) -> "TenantContext":
        """Context for scheduled work on one client's data; never built from a request."""
        return cls(client_id=client_id, user_id=None, role=UserRole.CLIENT_ADMIN)

    @property
    def is_admin(self) -> bool:
        return self.role in (UserRole.CLIENT_ADMIN, UserRole.PLATFORM_ADMIN)

    @property
    def actor(self) -> str:
        return f"user:{self.user_id}" if self.user_id else "system"


_bearer = HTTPBearer(auto_error=False)

_UNAUTHENTICATED = HTTPException(
    status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"}
)


async def get_tenant(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_token_verifier)],
) -> TenantContext:
    if credentials is None:
        raise _UNAUTHENTICATED
    try:
        claims = verifier.verify(credentials.credentials)
    except AuthError:
        raise _UNAUTHENTICATED from None

    try:
        user_id = UUID(str(claims["sub"]))
    except ValueError:
        raise _UNAUTHENTICATED from None

    # Cross-tenant lookup by design: we do not know the tenant until we find the user.
    # The user is re-read on every request, so role changes and removals apply at once.
    async with system_session() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "No LeadPilot account for this login")
    return TenantContext(client_id=user.client_id, user_id=user.id, role=user.role)


async def get_tenant_db(
    ctx: Annotated[TenantContext, Depends(get_tenant)],
) -> AsyncIterator[AsyncSession]:
    async with tenant_session(ctx) as session:
        yield session


def require_role(
    *roles: UserRole,
) -> Callable[[TenantContext], Coroutine[Any, Any, TenantContext]]:
    """Dependency factory: ``ctx: Annotated[TenantContext, Depends(require_role(...))]``."""

    async def _check(ctx: Annotated[TenantContext, Depends(get_tenant)]) -> TenantContext:
        if ctx.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return ctx

    return _check


Tenant = Annotated[TenantContext, Depends(get_tenant)]
TenantDB = Annotated[AsyncSession, Depends(get_tenant_db)]
AdminTenant = Annotated[
    TenantContext, Depends(require_role(UserRole.CLIENT_ADMIN, UserRole.PLATFORM_ADMIN))
]
