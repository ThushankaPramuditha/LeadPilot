"""Sign-in checks behind Auth.js (SEC-05 logins audited).

The Next.js server calls these through ``/internal/auth/*`` when someone signs in.
Only people who already have a ``users`` row can sign in: there is no self sign-up.

- Password: Argon2id; after ``MAX_FAILED`` wrong passwords in a row the account is
  locked for ``LOCK_MINUTES``. Every failure returns the same error, so callers
  cannot tell a wrong password from an unknown email or a locked account.
- Google: matched by the linked Google account id, or on first sign-in by a
  Google-verified email equal to the user's email, which then links the account.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.db import system_session
from app.core.errors import NotFound, PermissionDenied, Unprocessable
from app.core.passwords import hash_password, validate_new, verify_password
from app.core.tenancy import TenantContext
from app.models.user import User

MAX_FAILED = 5
LOCK_MINUTES = 15
GOOGLE_PREFIX = "google|"


class LoginRejected(Exception):
    """Sign-in refused. The message is safe to show to the person signing in."""


@dataclass(frozen=True)
class SessionUser:
    id: uuid.UUID
    email: str
    client_id: uuid.UUID
    role: str


def _ctx(user: User) -> TenantContext:
    return TenantContext(client_id=user.client_id, user_id=user.id, role=user.role)


def _session_user(user: User) -> SessionUser:
    return SessionUser(id=user.id, email=user.email, client_id=user.client_id, role=user.role.value)


async def _by_email(db: AsyncSession, email: str) -> User | None:
    return await db.scalar(select(User).where(func.lower(User.email) == email.strip().lower()))


async def password_login(email: str, password: str, now: datetime | None = None) -> SessionUser:
    now = now or datetime.now(UTC)
    async with system_session() as db:
        user = await _by_email(db, email)
        ok, needs_rehash = verify_password(password, user.password_hash if user else None)
        if user is None:
            raise LoginRejected("Invalid email or password")

        if user.locked_until and user.locked_until > now:
            audit.record(db, _ctx(user), "auth.login_failed", details={"reason": "locked"})
            await db.commit()
            raise LoginRejected("Invalid email or password")

        if not ok:
            user.failed_logins += 1
            locked = user.failed_logins >= MAX_FAILED
            if locked:
                user.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                user.failed_logins = 0
            audit.record(
                db,
                _ctx(user),
                "auth.login_failed",
                details={"method": "password", "locked": locked},
            )
            await db.commit()
            raise LoginRejected("Invalid email or password")

        user.failed_logins = 0
        user.locked_until = None
        if needs_rehash:
            user.password_hash = hash_password(password)
        audit.record(db, _ctx(user), "auth.login", details={"method": "password"})
        await db.commit()
        return _session_user(user)


async def google_login(google_sub: str, email: str, email_verified: bool) -> SessionUser:
    provider_id = f"{GOOGLE_PREFIX}{google_sub}"
    async with system_session() as db:
        user = await db.scalar(select(User).where(User.auth_provider_id == provider_id))
        linked_now = False
        if user is None:
            if not email_verified:
                raise LoginRejected("Your Google email is not verified")
            user = await _by_email(db, email)
            if user is None:
                raise LoginRejected("No LeadPilot account for this email. Ask your admin.")
            if user.auth_provider_id is not None:
                raise LoginRejected("This account is linked to a different Google login")
            user.auth_provider_id = provider_id
            linked_now = True
        audit.record(
            db,
            _ctx(user),
            "auth.login",
            details={"method": "google", "linked": linked_now},
        )
        await db.commit()
        return _session_user(user)


async def change_password(
    db: AsyncSession, ctx: TenantContext, current: str | None, new: str
) -> None:
    user = await db.scalar(
        select(User).where(User.id == ctx.user_id, User.client_id == ctx.client_id)
    )
    if user is None:
        raise NotFound("User not found")
    if user.password_hash is not None:
        ok, _ = verify_password(current or "", user.password_hash)
        if not ok:
            raise PermissionDenied("Current password is wrong")
    try:
        validate_new(new)
    except ValueError as exc:
        raise Unprocessable(str(exc)) from exc
    first = user.password_hash is None
    user.password_hash = hash_password(new)
    user.failed_logins = 0
    user.locked_until = None
    audit.record(db, ctx, "auth.password_changed", details={"first_password": first})
    await db.commit()
