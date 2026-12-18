"""SEC-05: settings changes and imports leave audit rows; the log is append-only."""

import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from app.core import audit
from app.core.db import system_session, tenant_session
from app.core.tenancy import TenantContext
from app.models import AuditLog
from app.models.enums import UserRole
from app.providers.base import ExternalCampaign
from tests.integration.conftest import FakeProviders, SeededTenant, save_platform_key


def _ctx(t: SeededTenant) -> TenantContext:
    return TenantContext(client_id=t.client.id, user_id=t.admin.id, role=t.admin.role)


async def _rows(t: SeededTenant) -> list[AuditLog]:
    async with tenant_session(_ctx(t)) as db:
        return list(
            await db.scalars(select(AuditLog).order_by(AuditLog.created_at, AuditLog.action))
        )


async def test_settings_changes_are_audited(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    h = tenant_a.admin_headers
    profile = {"name": "Acme", "offer": "We sell widgets", "icp": {"titles": ["CTO"]}}
    await api.put("/api/v1/client/profile", json=profile, headers=h)
    await api.put("/api/v1/client/profile", json=profile, headers=h)  # no change, no row
    await api.put("/api/v1/client/mode", json={"mode": "autopilot"}, headers=h)
    await api.patch(f"/api/v1/users/{tenant_a.member.id}", json={"role": "client_admin"}, headers=h)

    rows = await _rows(tenant_a)
    by_action = {r.action: r for r in rows}
    assert [r.action for r in rows] == [
        "client.profile_updated",
        "client.mode_changed",
        "user.role_changed",
    ]
    assert by_action["client.profile_updated"].details == {"fields": ["icp", "offer"]}
    assert by_action["client.mode_changed"].details == {"from": "copilot", "to": "autopilot"}
    role = by_action["user.role_changed"]
    assert role.target_id == str(tenant_a.member.id)
    assert role.details == {"from": "client_user", "to": "client_admin"}
    assert all(r.user_id == tenant_a.admin.id for r in rows)
    assert all(r.actor == f"user:{tenant_a.admin.id}" for r in rows)


async def test_platform_admin_changes_are_audited_where_they_apply(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    # A platform key: in the platform's own log.
    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    [saved] = await _rows(platform)
    assert (saved.action, saved.target_id) == ("platform_key.saved", "heyreach")
    assert saved.details == {"provider": "heyreach", "created": True, "webhook_secret_issued": True}

    # A client's campaign mapping, set by the platform admin: in that client's log, by the admin.
    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="Q1", account_ids=["1"])]
    resp = await api.put(
        f"/api/v1/admin/clients/{tenant_a.client.id}/campaign-mappings",
        json={"mappings": [{"channel": "linkedin", "external_campaign_id": "235"}]},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    [mapped] = await _rows(tenant_a)
    assert mapped.action == "campaign_mappings.updated"
    assert mapped.details == {
        "mappings": {"linkedin": {"campaign_id": "235", "linkedin_account_id": "1"}}
    }
    assert mapped.user_id == platform.admin.id and mapped.actor == f"user:{platform.admin.id}"

    dumped = json.dumps([r.details for r in await _rows(platform)])
    assert "hr-good-key" not in dumped


async def test_imports_are_audited(api: AsyncClient, tenant_a: SeededTenant) -> None:
    h = tenant_a.admin_headers
    await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("leads.csv", b"email\na@x.com\nbad\n", "text/csv")},
        headers=h,
    )
    await api.post(
        "/api/v1/uploads/suppressions",
        files={"file": ("s.csv", b"domain\nrival.com\n", "text/csv")},
        data={"reason": "competitor"},
        headers=h,
    )
    rows = await _rows(tenant_a)
    assert [(r.action, r.target_id, r.details) for r in rows] == [
        ("leads.imported", "leads.csv", {"created": 1, "duplicates": 0, "invalid": 1}),
        (
            "suppressions.imported",
            None,
            {"reason": "competitor", "created": 1, "duplicates": 0, "invalid": 0},
        ),
    ]


async def test_failed_change_leaves_no_audit_row(
    api: AsyncClient, platform: SeededTenant, providers: FakeProviders
) -> None:
    resp = await api.put(
        "/api/v1/admin/platform-keys/heyreach",
        json={"api_key": "wrong-key-1"},
        headers=platform.admin_headers,
    )
    assert resp.status_code == 422
    assert await _rows(platform) == []


async def test_audit_rows_cannot_be_updated(tenant_a: SeededTenant) -> None:
    async with tenant_session(_ctx(tenant_a)) as db:
        audit.record(db, _ctx(tenant_a), "client.mode_changed", details={"to": "copilot"})
        await db.commit()
    async with system_session() as db:  # even bypassing RLS
        with pytest.raises(DBAPIError, match="cannot be updated"):
            await db.execute(update(AuditLog).values(action="tampered"))


async def test_audit_log_is_tenant_isolated(tenant_a: SeededTenant, tenant_b: SeededTenant) -> None:
    async with tenant_session(_ctx(tenant_b)) as db:
        audit.record(db, _ctx(tenant_b), "client.mode_changed")
        await db.commit()
    assert await _rows(tenant_a) == []

    async with tenant_session(_ctx(tenant_a)) as db:
        db.add(
            AuditLog(
                client_id=tenant_b.client.id,
                actor="user:x",
                action="forged",
                details={},
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await db.commit()


def test_record_refuses_secret_looking_details() -> None:
    ctx = TenantContext(client_id=uuid.uuid4(), user_id=uuid.uuid4(), role=UserRole.CLIENT_ADMIN)
    with pytest.raises(ValueError, match="api_key"):
        audit.record(None, ctx, "integration.saved", details={"api_key": "x"})  # type: ignore[arg-type]
