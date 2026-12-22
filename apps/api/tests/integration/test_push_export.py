"""Milestone 8: push approved leads (HeyReach day 0, Instantly after the stagger), retry
with backoff, suppression re-check, and the CSV hand-off while tools are not connected."""

import csv
import io
from datetime import UTC, datetime, timedelta
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import (
    AuditLog,
    CampaignMapping,
    Integration,
    Lead,
    LeadStatusHistory,
    MessageSet,
    Suppression,
)
from app.models.enums import (
    Channel,
    EmailStatus,
    IntegrationProvider,
    IntegrationStatus,
    LeadSourceKind,
    LeadStatus,
    SuppressionReason,
)
from app.orchestrator.push import push_client
from app.providers.factory import encrypt_api_key
from app.providers.http import ProviderUnavailable
from app.services.sending import MAX_PUSH_ATTEMPTS
from app.tasks.scheduled import clients_with_unsent_leads
from tests.fakes.messages import flat
from tests.integration.conftest import FakeProviders, SeededTenant

LI_VARS = {"li_invite", "li_msg_1", "li_followup_1", "li_followup_2"}
EMAIL_VARS = {"email_1_subject", "email_1_body", "email_2_body", "email_3_body"}
NOW = datetime(2026, 12, 17, 12, tzinfo=UTC)


async def approved_lead(
    t: SeededTenant, n: int = 1, *, linkedin: bool = True, email: bool = True
) -> UUID:
    variables = {
        k: v
        for k, v in flat().items()
        if (k in LI_VARS and linkedin) or (k in EMAIL_VARS and email)
    }
    async with system_session() as db:
        lead = Lead(
            client_id=t.client.id,
            first_name="Ana",
            last_name=f"Perez{n}",
            title="VP of Sales",
            company_name="Northwind",
            company_domain="northwind.example",
            email=f"ana{n}@northwind.example" if email else None,
            email_status=EmailStatus.VALID if email else EmailStatus.UNKNOWN,
            linkedin_url=f"https://www.linkedin.com/in/ana-{n}" if linkedin else None,
            source=LeadSourceKind.CSV,
            status=LeadStatus.APPROVED,
        )
        db.add(lead)
        await db.flush()
        db.add(
            MessageSet(
                client_id=t.client.id,
                lead_id=lead.id,
                version=1,
                variables=variables,
                qa_passed=True,
                created_by="system:writing",
                approved_by="system:autopilot",
                approved_at=NOW - timedelta(hours=1),
            )
        )
        await db.commit()
        return lead.id


async def connect_sending(
    t: SeededTenant, *, heyreach: bool = True, instantly: bool = True, account: str | None = "77"
) -> None:
    async with system_session() as db:
        wanted = [
            (IntegrationProvider.HEYREACH, "hr-good-key", Channel.LINKEDIN, heyreach),
            (IntegrationProvider.INSTANTLY, "in-good-key", Channel.EMAIL, instantly),
        ]
        for provider, key, channel, on in wanted:
            if not on:
                continue
            db.add(
                Integration(
                    client_id=t.client.id,
                    provider=provider,
                    api_key_encrypted=encrypt_api_key(t.client.id, provider, key),
                    status=IntegrationStatus.ACTIVE,
                )
            )
            db.add(
                CampaignMapping(
                    client_id=t.client.id,
                    channel=channel,
                    external_campaign_id="235" if channel == Channel.LINKEDIN else "camp-uuid",
                    external_campaign_name="Cold",
                    linkedin_account_id=account if channel == Channel.LINKEDIN else None,
                )
            )
        await db.commit()


async def set_of(lead_id: UUID) -> MessageSet:
    async with system_session() as db:
        row = await db.scalar(select(MessageSet).where(MessageSet.lead_id == lead_id))
        assert row is not None
        return row


async def status_of(lead_id: UUID) -> LeadStatus:
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        return lead.status


# ---------------------------------------------------------------- push


async def test_without_tools_leads_wait_and_nothing_is_called(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a)
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.pushed == {} and set(run.waiting) == {"linkedin", "email"}
    assert "LinkedIn sending is not set up yet" in run.waiting["linkedin"]
    assert providers.heyreach.calls == [] and providers.instantly.calls == []
    assert await status_of(lead_id) == LeadStatus.APPROVED
    assert await clients_with_unsent_leads() == []  # the beat job skips this client


async def test_linkedin_day_zero_then_email_after_the_stagger(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a)
    await connect_sending(tenant_a)
    assert await clients_with_unsent_leads() == [tenant_a.client.id]

    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.pushed == {"linkedin": 1}
    [(campaign, account, [pushed])] = providers.heyreach.pushes
    assert (campaign, account) == ("235", "77")
    assert (
        set(pushed.variables) == LI_VARS
        and pushed.linkedin_url == "https://www.linkedin.com/in/ana-1"
    )
    assert providers.instantly.pushes == []  # email waits EMAIL_STAGGER_DAYS

    s = await set_of(lead_id)
    assert s.pushed_linkedin_at == NOW and s.pushed_linkedin_via == "heyreach"
    assert s.push_claimed_until is None
    assert await status_of(lead_id) == LeadStatus.IN_SEQUENCE

    # Running again on the same day sends nothing twice.
    assert (await push_client(tenant_a.client.id, now=NOW + timedelta(hours=1))).pushed == {}

    later = NOW + timedelta(days=2, minutes=1)
    assert (await push_client(tenant_a.client.id, now=later)).pushed == {"email": 1}
    [(campaign, _, [pushed])] = providers.instantly.pushes
    assert campaign == "camp-uuid" and set(pushed.variables) == EMAIL_VARS
    assert (await set_of(lead_id)).pushed_email_via == "instantly"
    async with system_session() as db:
        actions = (await db.scalars(select(AuditLog.action))).all()
        assert actions.count("leads.pushed") == 2


async def test_single_channel_leads_go_without_delay(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    email_only = await approved_lead(tenant_a, 1, linkedin=False)
    await approved_lead(tenant_a, 2, email=False)
    await connect_sending(tenant_a)
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.pushed == {"linkedin": 1, "email": 1}
    assert await status_of(email_only) == LeadStatus.IN_SEQUENCE


async def test_email_goes_now_when_linkedin_is_not_connected(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a)
    await connect_sending(tenant_a, heyreach=False)
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.pushed == {"email": 1} and "linkedin" in run.waiting
    assert (await set_of(lead_id)).pushed_linkedin_at is None


async def test_failure_backs_off_then_gives_up(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a, linkedin=False)
    await connect_sending(tenant_a)
    providers.instantly.push_error = ProviderUnavailable("instantly", "HTTP 503")

    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.failed == {"email": 1}
    s = await set_of(lead_id)
    assert (s.push_attempts, s.next_push_at) == (1, NOW + timedelta(minutes=15))
    assert s.push_error and "503" in s.push_error and s.push_claimed_until is None
    assert await status_of(lead_id) == LeadStatus.APPROVED

    # Not retried before the backoff ends.
    calls = len(providers.instantly.calls)
    await push_client(tenant_a.client.id, now=NOW + timedelta(minutes=5))
    assert len(providers.instantly.calls) == calls

    t = NOW
    for _ in range(MAX_PUSH_ATTEMPTS - 1):
        t += timedelta(hours=13)
        await push_client(tenant_a.client.id, now=t)
    assert (await set_of(lead_id)).push_attempts == MAX_PUSH_ATTEMPTS
    calls = len(providers.instantly.calls)
    await push_client(tenant_a.client.id, now=t + timedelta(days=1))
    assert len(providers.instantly.calls) == calls  # gave up: needs a person

    # Recovery after a success resets the retry state.
    async with system_session() as db:
        row = await db.get(MessageSet, s.id)
        assert row is not None
        row.push_attempts = 0
        await db.commit()
    providers.instantly.push_error = None
    assert (await push_client(tenant_a.client.id, now=t + timedelta(days=2))).pushed == {"email": 1}
    s = await set_of(lead_id)
    assert (s.push_attempts, s.push_error, s.next_push_at) == (0, None, None)


async def test_rejected_key_marks_integration_invalid_without_counting(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a, email=False)
    await connect_sending(tenant_a)
    providers.heyreach.revoked = True
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.waiting["linkedin"] == "API key rejected"
    s = await set_of(lead_id)
    assert s.push_attempts == 0 and s.push_error == "HeyReach rejected the API key"
    async with system_session() as db:
        integration = await db.scalar(
            select(Integration).where(Integration.provider == IntegrationProvider.HEYREACH)
        )
        assert integration is not None and integration.status == IntegrationStatus.INVALID
    # Paused until a new key is saved.
    again = await push_client(tenant_a.client.id, now=NOW + timedelta(days=1))
    assert "needs attention from LeadPilot" in again.waiting["linkedin"]


async def test_mapping_without_sender_account_is_not_ready(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await approved_lead(tenant_a, email=False)
    await connect_sending(tenant_a, account=None)
    run = await push_client(tenant_a.client.id, now=NOW)
    assert "LinkedIn sending is being set up" in run.waiting["linkedin"]
    assert providers.heyreach.calls == []


async def test_suppressed_lead_is_rejected_not_pushed(
    tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a)
    await connect_sending(tenant_a)
    async with system_session() as db:
        db.add(
            Suppression(
                client_id=tenant_a.client.id,
                domain="northwind.example",
                reason=SuppressionReason.CUSTOMER,
            )
        )
        await db.commit()
    run = await push_client(tenant_a.client.id, now=NOW)
    assert run.suppressed == 1 and run.pushed == {} and providers.heyreach.pushes == []
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None and lead.status == LeadStatus.REJECTED
        assert lead.rejected_reason == "suppressed before sending: customer (domain)"


async def test_push_is_tenant_scoped(
    tenant_a: SeededTenant, tenant_b: SeededTenant, providers: FakeProviders
) -> None:
    await approved_lead(tenant_a)
    await connect_sending(tenant_b)
    assert (await push_client(tenant_b.client.id, now=NOW)).pushed == {}
    assert providers.heyreach.pushes == []


# ---------------------------------------------------------------- CSV hand-off and status


def rows_of(body: str) -> list[dict[str, str]]:
    assert body.startswith("\ufeff")
    return list(csv.DictReader(io.StringIO(body[1:])))


async def test_sending_status_shows_why_and_how_many(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    await approved_lead(tenant_a, 1)
    await approved_lead(tenant_a, 2, linkedin=False)
    resp = await api.get("/api/v1/sending", headers=tenant_a.member_headers)
    assert resp.status_code == 200
    by_channel = {c["channel"]: c for c in resp.json()}
    assert by_channel["linkedin"]["waiting"] == 1 and by_channel["email"]["waiting"] == 2
    assert not by_channel["email"]["ready"]
    assert by_channel["email"]["problem"] == "Email sending is not set up yet"


async def test_csv_download_then_hand_off(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    lead_id = await approved_lead(tenant_a)
    h = tenant_a.member_headers

    preview = await api.post("/api/v1/exports/approved", json={"channel": "email"}, headers=h)
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("text/csv")
    assert "approved-email-leads.csv" in preview.headers["content-disposition"]
    [row] = rows_of(preview.text)
    assert row["email"] == "ana1@northwind.example"
    assert row["email_1_body"] == flat()["email_1_body"] and "li_invite" not in row
    assert await status_of(lead_id) == LeadStatus.APPROVED  # a download changes nothing

    handed = await api.post(
        "/api/v1/exports/approved", json={"channel": "linkedin", "mark_sent": True}, headers=h
    )
    [row] = rows_of(handed.text)
    assert row["linkedin_url"] == "https://www.linkedin.com/in/ana-1" and row["li_invite"]
    assert handed.headers["x-lead-count"] == "1"
    s = await set_of(lead_id)
    assert s.pushed_linkedin_via == "csv" and s.pushed_email_at is None
    assert await status_of(lead_id) == LeadStatus.IN_SEQUENCE

    # Handed-off LinkedIn is never pushed again once HeyReach is connected; the
    # email stagger runs from the hand-off.
    await connect_sending(tenant_a)
    run = await push_client(tenant_a.client.id, now=datetime.now(UTC))
    assert run.pushed == {} and providers.heyreach.pushes == []
    assert (
        rows_of(
            (
                await api.post("/api/v1/exports/approved", json={"channel": "linkedin"}, headers=h)
            ).text
        )
        == []
    )
    async with system_session() as db:
        details = [
            a.details
            for a in await db.scalars(select(AuditLog).where(AuditLog.action == "leads.exported"))
        ]
        assert {"channel": "linkedin", "leads": 1, "marked_sent": True} in details
        history = (await db.scalars(select(LeadStatusHistory.reason))).all()
        assert "sent on linkedin (exported as CSV)" in history


async def test_csv_guards_formulas_and_skips_suppressed(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    lead_id = await approved_lead(tenant_a, 1)
    await approved_lead(tenant_a, 2)
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        lead.first_name = "=HYPERLINK(1)"
        db.add(
            Suppression(
                client_id=tenant_a.client.id,
                email="ana2@northwind.example",
                reason=SuppressionReason.DO_NOT_CONTACT,
            )
        )
        await db.commit()
    resp = await api.post(
        "/api/v1/exports/approved", json={"channel": "email"}, headers=tenant_a.member_headers
    )
    [row] = rows_of(resp.text)
    assert row["first_name"] == "'=HYPERLINK(1)"


async def test_export_is_tenant_scoped(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    await approved_lead(tenant_a)
    resp = await api.post(
        "/api/v1/exports/approved",
        json={"channel": "email", "mark_sent": True},
        headers=tenant_b.admin_headers,
    )
    assert rows_of(resp.text) == []
    sending = (await api.get("/api/v1/sending", headers=tenant_b.admin_headers)).json()
    assert {c["waiting"] for c in sending} == {0}


async def test_sent_messages_are_listed_read_only(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    sent = await approved_lead(tenant_a, 1, linkedin=False)
    await connect_sending(tenant_a)
    await push_client(tenant_a.client.id, now=NOW)
    await approved_lead(tenant_a, 2)  # approved after the push: not sent yet

    page = (await api.get("/api/v1/review/sent", headers=tenant_a.member_headers)).json()
    assert page["total"] == 1
    [item] = page["items"]
    assert item["message_set"]["lead_id"] == str(sent)
    assert item["message_set"]["variables"]["email_1_subject"]
