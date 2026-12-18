"""Phase 3: a client connects its LinkedIn accounts and inboxes from onboarding, then
presses Start. Logins go to the sending tools only; LeadPilot never keeps a password."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update

from app.core.db import system_session
from app.models import AuditLog, CampaignMapping, Client, SenderAccount
from app.providers.base import ExternalCampaign, LoginState
from app.providers.http import ProviderError
from app.tasks.scheduled import clients_to_source
from tests.integration.conftest import FakeProviders, SeededTenant, save_platform_key
from tests.integration.test_plans import PLAN
from tests.integration.test_sourcing_validation import PROFILE

PASSWORD = "Sup3r-Secret-LinkedIn-pw!"
INBOX_PASSWORD = "abcd efgh ijkl mnop"


async def _ready(
    api: AsyncClient,
    t: SeededTenant,
    platform: SeededTenant,
    **plan: Any,
) -> dict[str, Any]:
    """Sending tools set up by LeadPilot, and the client on a plan with both channels."""
    await save_platform_key(api, platform, "heyreach", "hr-good-key")
    await save_platform_key(api, platform, "instantly", "in-good-key")
    body = PLAN | {"channels": ["linkedin", "email"], "linkedin_accounts": 1, "inboxes": 2}
    created = await api.post(
        "/api/v1/admin/plans", json=body | plan, headers=platform.admin_headers
    )
    assert created.status_code == 201, created.text
    chosen = await api.put(
        "/api/v1/client/plan", json={"plan_id": created.json()["id"]}, headers=t.admin_headers
    )
    assert chosen.status_code == 200, chosen.text
    return dict(created.json())


async def _connect(api: AsyncClient, t: SeededTenant, email: str = "me@acme.test") -> Any:
    return await api.post(
        "/api/v1/senders/linkedin",
        json={"email": email, "password": PASSWORD, "country": "GB"},
        headers=t.admin_headers,
    )


async def _refresh(api: AsyncClient, t: SeededTenant, sender_id: str) -> dict[str, Any]:
    resp = await api.post(f"/api/v1/senders/{sender_id}/refresh", headers=t.admin_headers)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _age(sender_id: str, minutes: int) -> None:
    async with system_session() as db:
        await db.execute(
            update(SenderAccount)
            .where(SenderAccount.id == sender_id)
            .values(updated_at=datetime.now(UTC) - timedelta(minutes=minutes))
        )
        await db.commit()


async def _nothing_stored(*secrets: str) -> None:
    """No password anywhere in the client's rows or its audit log."""
    async with system_session() as db:
        dumps = [
            str(
                (await db.execute(text("SELECT row_to_json(s)::text FROM sender_accounts s"))).all()
            ),
            str((await db.execute(text("SELECT row_to_json(a)::text FROM audit_log a"))).all()),
        ]
    for secret in secrets:
        assert all(secret not in d for d in dumps)


# ---------------------------------------------------------------- LinkedIn


async def test_linkedin_sign_in_with_a_code_then_connected(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await _ready(api, tenant_a, platform)
    resp = await _connect(api, tenant_a, "Me@Acme.test")
    assert resp.status_code == 201, resp.text
    sender = resp.json()
    assert (sender["status"], sender["address"]) == ("connecting", "me@acme.test")
    assert providers.heyreach.connects == [("me@acme.test", "GB")]
    account_id = "901"

    providers.heyreach.logins[account_id] = LoginState(state="needs_pin")
    assert (await _refresh(api, tenant_a, sender["id"]))["status"] == "needs_pin"

    pin = await api.post(
        f"/api/v1/senders/{sender['id']}/pin",
        json={"pin": " 123456 "},
        headers=tenant_a.admin_headers,
    )
    assert pin.status_code == 200 and pin.json()["status"] == "connecting"
    assert providers.heyreach.pins == [(account_id, "123456")]

    providers.heyreach.logins[account_id] = LoginState(
        state="connected", name="Mia Acme", profile_url="https://www.linkedin.com/in/mia"
    )
    done = await _refresh(api, tenant_a, sender["id"])
    assert (done["status"], done["display_name"]) == ("connected", "Mia Acme")
    assert done["in_campaign"] is False  # no campaign chosen yet

    overview = (await api.get("/api/v1/client", headers=tenant_a.member_headers)).json()
    assert overview["setup"]["connected_linkedin"] == 1
    await _nothing_stored(PASSWORD)


async def test_a_just_started_sign_in_is_not_failed_too_soon(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await _ready(api, tenant_a, platform)
    sender = (await _connect(api, tenant_a)).json()
    providers.heyreach.logins["901"] = LoginState(state="failed")  # "Disconnected", no reason
    assert (await _refresh(api, tenant_a, sender["id"]))["status"] == "connecting"

    await _age(sender["id"], 10)
    assert (await _refresh(api, tenant_a, sender["id"]))["status"] == "failed"

    providers.heyreach.logins["901"] = LoginState(state="failed", reason="Wrong password")
    again = (await _connect(api, tenant_a)).json()  # a failed one can be retried
    assert again["id"] == sender["id"] and again["status"] == "connecting"
    providers.heyreach.logins["902"] = LoginState(state="failed", reason="Wrong password")
    failed = await _refresh(api, tenant_a, sender["id"])
    assert (failed["status"], failed["failure_reason"]) == ("failed", "Wrong password")


async def test_the_plan_limits_accounts_and_channels(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    no_plan = await _connect(api, tenant_a)
    assert no_plan.status_code == 422 and "plan" in no_plan.json()["detail"]

    await _ready(api, tenant_a, platform, channels=["linkedin"])
    assert (await _connect(api, tenant_a)).status_code == 201
    second = await _connect(api, tenant_a, "other@acme.test")
    assert second.status_code == 422 and "1 LinkedIn accounts" in second.json()["detail"]
    inbox = await api.post(
        "/api/v1/senders/email",
        json={"email": "a@acme.test", "first_name": "A", "kind": "gmail", "password": "x"},
        headers=tenant_a.admin_headers,
    )
    assert inbox.status_code == 422 and "not part of your plan" in inbox.json()["detail"]
    assert providers.instantly.inboxes == []


async def test_only_admins_connect_and_refusals_are_explained(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await _ready(api, tenant_a, platform)
    member = await api.post(
        "/api/v1/senders/linkedin",
        json={"email": "me@acme.test", "password": PASSWORD},
        headers=tenant_a.member_headers,
    )
    assert member.status_code == 403

    providers.heyreach.connect_error = ProviderError(
        "heyreach", "HTTP 400: Invalid credentials", 400
    )
    refused = await _connect(api, tenant_a)
    assert refused.status_code == 422 and "Invalid credentials" in refused.json()["detail"]
    async with system_session() as db:
        assert (await db.scalars(select(SenderAccount))).all() == []


async def test_connected_accounts_join_the_campaign_once_it_is_chosen(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await _ready(api, tenant_a, platform)
    sender = (await _connect(api, tenant_a)).json()
    providers.heyreach.logins["901"] = LoginState(state="connected")
    await _refresh(api, tenant_a, sender["id"])

    # A fresh campaign with no sender yet: the client's own account is used.
    providers.heyreach.campaigns = [ExternalCampaign(id="235", name="Acme cold", account_ids=[])]
    mapped = await api.put(
        f"/api/v1/admin/clients/{tenant_a.client.id}/campaign-mappings",
        json={"mappings": [{"channel": "linkedin", "external_campaign_id": "235"}]},
        headers=platform.admin_headers,
    )
    assert mapped.status_code == 200, mapped.text
    assert providers.heyreach.campaign_accounts == [("235", "901")]
    async with system_session() as db:
        mapping = await db.scalar(select(CampaignMapping))
        row = await db.scalar(select(SenderAccount))
    assert mapping is not None and mapping.linkedin_account_id == "901"
    assert row is not None and row.in_campaign


# ---------------------------------------------------------------- email


async def test_an_inbox_connects_at_once_and_joins_the_email_campaign(
    api: AsyncClient, tenant_a: SeededTenant, platform: SeededTenant, providers: FakeProviders
) -> None:
    await _ready(api, tenant_a, platform)
    async with system_session() as db:
        db.add(
            CampaignMapping(
                client_id=tenant_a.client.id,
                channel="email",
                external_campaign_id="c-uuid",
                external_campaign_name="Acme email",
            )
        )
        await db.commit()

    resp = await api.post(
        "/api/v1/senders/email",
        json={
            "email": "Mia@Acme.test",
            "first_name": "Mia",
            "last_name": "Acme",
            "kind": "gmail",
            "password": INBOX_PASSWORD,
        },
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert (body["status"], body["in_campaign"]) == ("connected", True)
    [inbox] = providers.instantly.inboxes
    assert (inbox.email, inbox.provider_code, inbox.imap_host, inbox.smtp_port) == (
        "mia@acme.test",
        2,
        "imap.gmail.com",
        587,
    )
    assert providers.instantly.campaign_accounts == [("c-uuid", "mia@acme.test")]

    other = await api.post(
        "/api/v1/senders/email",
        json={"email": "x@acme.test", "first_name": "X", "kind": "other", "password": "p"},
        headers=tenant_a.admin_headers,
    )
    assert other.status_code == 422 and "IMAP" in other.json()["detail"]
    await _nothing_stored(INBOX_PASSWORD)

    gone = await api.delete(f"/api/v1/senders/{body['id']}", headers=tenant_a.admin_headers)
    assert gone.status_code == 204
    assert providers.instantly.removed == ["mia@acme.test"]
    assert (await api.get("/api/v1/senders", headers=tenant_a.admin_headers)).json() == []


async def test_senders_are_private_to_their_client(
    api: AsyncClient,
    tenant_a: SeededTenant,
    tenant_b: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
) -> None:
    await _ready(api, tenant_a, platform)
    sender = (await _connect(api, tenant_a)).json()
    assert (await api.get("/api/v1/senders", headers=tenant_b.admin_headers)).json() == []
    for call in (
        api.post(f"/api/v1/senders/{sender['id']}/refresh", headers=tenant_b.admin_headers),
        api.delete(f"/api/v1/senders/{sender['id']}", headers=tenant_b.admin_headers),
    ):
        assert (await call).status_code == 404


# ---------------------------------------------------------------- Start


@pytest.fixture
def queued_sourcing(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []
    monkeypatch.setattr("app.api.client.queue_sourcing", lambda c: calls.append(c) or True)
    return calls


async def test_start_runs_sourcing_now_and_daily_until_paused(
    api: AsyncClient,
    tenant_a: SeededTenant,
    platform: SeededTenant,
    providers: FakeProviders,
    queued_sourcing: list[str],
) -> None:
    async with system_session() as db:
        await db.execute(update(Client).values(started_at=None))
        await db.commit()
    h = tenant_a.admin_headers

    early = await api.post("/api/v1/client/start", headers=h)
    assert early.status_code == 422
    for missing in ("choose a plan", "company profile", "lead search"):
        assert missing in early.json()["detail"]
    overview = (await api.get("/api/v1/client", headers=h)).json()
    assert len(overview["setup"]["start_blockers"]) >= 3

    await _ready(api, tenant_a, platform)
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    await api.put("/api/v1/client/profile", json=PROFILE, headers=h)
    assert await clients_to_source() == []  # set up, but not started

    member = await api.post("/api/v1/client/start", headers=tenant_a.member_headers)
    assert member.status_code == 403
    started = await api.post("/api/v1/client/start", headers=h)
    assert started.status_code == 200, started.text
    assert started.json()["profile"]["started_at"] is not None
    assert started.json()["setup"]["start_blockers"] == []
    assert queued_sourcing == [str(tenant_a.client.id)]
    assert await clients_to_source() == [tenant_a.client.id]

    paused = await api.post("/api/v1/client/pause", headers=h)
    assert paused.json()["profile"]["started_at"] is None
    assert await clients_to_source() == []

    async with system_session() as db:
        actions = (
            await db.scalars(
                select(AuditLog.action).where(AuditLog.client_id == tenant_a.client.id)
            )
        ).all()
    assert {"client.started", "client.paused"} <= set(actions)
