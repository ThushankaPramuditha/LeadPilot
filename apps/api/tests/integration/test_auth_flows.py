"""Sign-in behind Auth.js: internal endpoints, lockout, Google linking, /me (SEC-05)."""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.core.passwords import hash_password
from app.models import AuditLog, User
from app.services import auth as auth_service
from tests.integration.conftest import SeededTenant

KEY = {"X-Internal-Key": "test-internal-key-0123456789"}
PASSWORD = "correct horse battery"


async def _set_password(user: User, password: str = PASSWORD) -> None:
    async with system_session() as db:
        row = await db.get_one(User, user.id)
        row.password_hash = hash_password(password)
        await db.commit()


async def _actions(t: SeededTenant) -> list[str]:
    async with system_session() as db:
        rows = await db.scalars(
            select(AuditLog.action)
            .where(AuditLog.client_id == t.client.id)
            .order_by(AuditLog.created_at)
        )
        return list(rows)


async def test_internal_endpoints_need_the_key(api: AsyncClient) -> None:
    body = {"email": "a@b.c", "password": "x"}
    assert (await api.post("/internal/auth/password", json=body)).status_code == 401
    wrong = {"X-Internal-Key": "nope"}
    assert (await api.post("/internal/auth/password", json=body, headers=wrong)).status_code == 401
    schema = (await api.get("/openapi.json")).json()
    assert not any(p.startswith("/internal") for p in schema["paths"])


async def test_password_login(api: AsyncClient, tenant_a: SeededTenant) -> None:
    await _set_password(tenant_a.admin)
    resp = await api.post(
        "/internal/auth/password",
        json={"email": tenant_a.admin.email.upper(), "password": PASSWORD},
        headers=KEY,
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "id": str(tenant_a.admin.id),
        "email": tenant_a.admin.email,
        "client_id": str(tenant_a.client.id),
        "role": "client_admin",
    }
    assert await _actions(tenant_a) == ["auth.login"]


@pytest.mark.parametrize(
    "email", ["admin@acme.test", "nobody@acme.test", "member@acme.test"]
)  # wrong password / unknown email / user with no password: identical answer
async def test_failed_logins_look_the_same(
    api: AsyncClient, tenant_a: SeededTenant, email: str
) -> None:
    await _set_password(tenant_a.admin)
    resp = await api.post(
        "/internal/auth/password", json={"email": email, "password": "wrong password!"}, headers=KEY
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "Invalid email or password"}


async def test_lockout_after_repeated_failures(tenant_a: SeededTenant) -> None:
    await _set_password(tenant_a.admin)
    email = tenant_a.admin.email
    now = datetime.now(UTC)
    for _ in range(auth_service.MAX_FAILED):
        with pytest.raises(auth_service.LoginRejected):
            await auth_service.password_login(email, "wrong password!", now=now)

    with pytest.raises(auth_service.LoginRejected):  # locked: even the right password fails
        await auth_service.password_login(email, PASSWORD, now=now + timedelta(minutes=1))

    later = now + timedelta(minutes=auth_service.LOCK_MINUTES + 1)
    user = await auth_service.password_login(email, PASSWORD, now=later)
    assert user.id == tenant_a.admin.id
    actions = await _actions(tenant_a)
    assert actions.count("auth.login_failed") == auth_service.MAX_FAILED + 1
    assert actions[-1] == "auth.login"


async def test_google_links_on_first_login_then_matches_by_id(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    async with system_session() as db:  # an invited user who never signed in
        row = await db.get_one(User, tenant_a.member.id)
        row.auth_provider_id = None
        await db.commit()

    first = await api.post(
        "/internal/auth/google",
        json={"google_sub": "g-123", "email": "Member@Acme.test", "email_verified": True},
        headers=KEY,
    )
    assert first.status_code == 200 and first.json()["id"] == str(tenant_a.member.id)

    # Later sign-ins match the Google id even if the Google email changed.
    again = await api.post(
        "/internal/auth/google",
        json={"google_sub": "g-123", "email": "renamed@gmail.com", "email_verified": True},
        headers=KEY,
    )
    assert again.status_code == 200 and again.json()["id"] == str(tenant_a.member.id)

    async with system_session() as db:
        linked = await db.get_one(User, tenant_a.member.id)
    assert linked.auth_provider_id == "google|g-123"


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        ({"google_sub": "g-1", "email": "stranger@x.com", "email_verified": True}, "No LeadPilot"),
        (
            {"google_sub": "g-1", "email": "admin@acme.test", "email_verified": False},
            "not verified",
        ),
        # admin is already linked (seeded with another provider id)
        ({"google_sub": "g-2", "email": "admin@acme.test", "email_verified": True}, "different"),
    ],
)
async def test_google_rejections(
    api: AsyncClient, tenant_a: SeededTenant, body: dict[str, object], detail: str
) -> None:
    resp = await api.post("/internal/auth/google", json=body, headers=KEY)
    assert resp.status_code == 403
    assert detail in resp.json()["detail"]


async def test_me_and_password_change(api: AsyncClient, tenant_a: SeededTenant) -> None:
    h = tenant_a.member_headers
    me = (await api.get("/api/v1/me", headers=h)).json()
    assert (me["email"], me["client_name"], me["has_password"]) == (
        tenant_a.member.email,
        "Acme",
        False,
    )

    # First password: no current password needed.
    first = await api.put("/api/v1/me/password", json={"new_password": PASSWORD}, headers=h)
    assert first.status_code == 204
    # Changing it: the current password is required and checked.
    no_current = await api.put(
        "/api/v1/me/password", json={"new_password": "another long pass"}, headers=h
    )
    assert no_current.status_code == 403
    weak = await api.put(
        "/api/v1/me/password",
        json={"current_password": PASSWORD, "new_password": "short"},
        headers=h,
    )
    assert weak.status_code == 422
    ok = await api.put(
        "/api/v1/me/password",
        json={"current_password": PASSWORD, "new_password": "another long pass"},
        headers=h,
    )
    assert ok.status_code == 204
    user = await auth_service.password_login(tenant_a.member.email, "another long pass")
    assert user.id == tenant_a.member.id
