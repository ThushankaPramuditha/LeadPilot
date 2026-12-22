"""Milestone 5: Apollo sourcing → validation (dedupe, suppression, email checks, scoring).

Real PostgreSQL, fake Apollo and MillionVerifier (``providers`` fixture).
"""

from datetime import UTC, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import (
    CostRecord,
    Lead,
    LeadStatusHistory,
    PlatformCredential,
    SourceCursor,
    Suppression,
)
from app.models.enums import (
    CostKind,
    EmailStatus,
    IntegrationProvider,
    IntegrationStatus,
    LeadSourceKind,
    LeadStatus,
    SuppressionReason,
)
from app.providers.base import RawLead
from app.services.sourcing import run_sourcing
from app.services.validation import validate_leads
from tests.integration.conftest import FakeProviders, SeededTenant, get_platform, save_platform_key

PROFILE: dict[str, Any] = {
    "name": "Acme",
    "offer": "Outbound pipeline for SaaS sales teams",
    "icp": {"titles": ["sales"], "seniorities": ["vp", "director"], "locations": ["United States"]},
    "score_threshold": 60,
    "daily_lead_quota": 3,
}


def person(n: int, **fields: Any) -> RawLead:
    data: dict[str, Any] = {
        "source_ref": f"apollo:p-{n}",
        "first_name": f"Person{n}",
        "last_name": "Test",
        "title": "VP of Sales",
        "company_name": f"Company {n}",
        "company_domain": f"company{n}.example",
        "email": f"person{n}@company{n}.example",
        "email_status": EmailStatus.UNKNOWN,
        "linkedin_url": f"https://linkedin.com/in/person-{n}/",
        "location": "Austin, Texas, United States",
    }
    return RawLead(**(data | fields))


async def connect(
    api: AsyncClient, t: SeededTenant, *, verifier: bool = True, profile: dict[str, Any] = PROFILE
) -> None:
    h = t.admin_headers
    assert (await api.put("/api/v1/client/profile", json=profile, headers=h)).status_code == 200
    # The platform's keys (set by a platform admin) serve every client.
    keys = {"apollo": "ap-good-key"} | ({"verifier": "mv-good-key"} if verifier else {})
    for provider, key in keys.items():
        await save_platform_key(api, await get_platform(), provider, key)


async def leads_of(t: SeededTenant) -> dict[str, Lead]:
    async with system_session() as db:
        rows = await db.scalars(select(Lead).where(Lead.client_id == t.client.id))
        return {lead.source_ref or "": lead for lead in rows}


# ---------------------------------------------------------------- sourcing


async def test_sourcing_respects_quota_records_credits_and_dedupes(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    providers.apollo.people = [person(n) for n in range(1, 6)]

    first = await run_sourcing(tenant_a.client.id)
    assert (first.requested, first.created, first.credits_used) == (3, 3, 3)
    assert providers.apollo.calls[-1] == "search:3:1"
    assert providers.apollo.searched_profiles[-1].titles == ["sales"]

    stored = await leads_of(tenant_a)
    lead = stored["apollo:p-1"]
    assert lead.status == LeadStatus.NEW and lead.source == LeadSourceKind.APOLLO
    assert lead.linkedin_url == "https://www.linkedin.com/in/person-1"  # normalised

    # Quota used up for today; tomorrow resumes where the cursor points.
    assert (await run_sourcing(tenant_a.client.id)).skipped == "daily quota reached"
    tomorrow = datetime.now(UTC) + timedelta(days=1)
    second = await run_sourcing(tenant_a.client.id, now=tomorrow)
    assert second.created == 2
    assert providers.apollo.calls[-1] == "search:3:2"

    async with system_session() as db:
        credits = (
            await db.scalars(select(CostRecord).where(CostRecord.kind == CostKind.DATA_CREDIT))
        ).all()
        assert sorted(c.quantity for c in credits) == [2, 3]
        cursor = await db.scalar(select(SourceCursor))
        assert cursor is not None and cursor.next_page is None  # results exhausted


async def test_sourcing_skips_people_already_stored_by_identity(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    csv = b"email,first_name\nperson1@company1.example,Already\n"
    resp = await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("old.csv", csv, "text/csv")},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 200, resp.text
    providers.apollo.people = [person(1), person(2)]

    run = await run_sourcing(tenant_a.client.id, limit=5)
    assert (run.created, run.duplicates) == (1, 1)


async def test_sourcing_is_skipped_until_set_up(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    assert (await run_sourcing(tenant_a.client.id)).skipped == "profile incomplete"
    await api.put("/api/v1/client/profile", json=PROFILE, headers=tenant_a.admin_headers)
    assert (await run_sourcing(tenant_a.client.id)).skipped == "lead search is not set up"

    await connect(api, tenant_a, profile=PROFILE | {"daily_lead_quota": 0})
    assert (await run_sourcing(tenant_a.client.id)).skipped == "sourcing is off"
    assert providers.apollo.calls == ["check_credentials"]  # never searched


async def test_revoked_apollo_key_marks_integration_invalid(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    providers.apollo.revoked = True
    run = await run_sourcing(tenant_a.client.id)
    assert run.error and run.created == 0
    async with system_session() as db:
        key = await db.scalar(
            select(PlatformCredential).where(
                PlatformCredential.provider == IntegrationProvider.APOLLO
            )
        )
        assert key is not None and key.status == IntegrationStatus.INVALID
    assert (await run_sourcing(tenant_a.client.id)).skipped == "lead search is not set up"


async def test_icp_change_restarts_the_search(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    providers.apollo.people = [person(n) for n in range(1, 10)]
    await run_sourcing(tenant_a.client.id, limit=2)
    await run_sourcing(tenant_a.client.id, limit=2)
    assert providers.apollo.calls[-1] == "search:2:2"

    changed = PROFILE | {"icp": PROFILE["icp"] | {"titles": ["revenue"]}}
    await api.put("/api/v1/client/profile", json=changed, headers=tenant_a.admin_headers)
    await run_sourcing(tenant_a.client.id, limit=2)
    assert providers.apollo.calls[-1] == "search:2:1"


# ---------------------------------------------------------------- validation


async def test_validation_moves_leads_through_the_lifecycle(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    providers.apollo.people = [
        person(1),  # verified by the verifier, good fit → qualified
        person(2, email_status=EmailStatus.VALID),  # Apollo-verified: no paid check
        person(3, title="Office Manager"),  # poor fit → rejected on score
        person(4),  # invalid email, has LinkedIn → LinkedIn only
        person(5, linkedin_url=None),  # invalid email, no LinkedIn → rejected
        person(6, email="info@company6.example"),  # role mailbox: no paid check
        person(7, company_domain="competitor.example"),  # suppressed by domain
    ]
    providers.verifier.verdicts = {
        "person4@company4.example": EmailStatus.INVALID,
        "person5@company5.example": EmailStatus.INVALID,
    }
    async with system_session() as db:
        db.add(
            Suppression(
                client_id=tenant_a.client.id,
                domain="competitor.example",
                reason=SuppressionReason.COMPETITOR,
            )
        )
        await db.commit()

    sourced = await run_sourcing(tenant_a.client.id, limit=10)
    run = await validate_leads(tenant_a.client.id, sourced.created_ids)

    leads = await leads_of(tenant_a)
    got = {ref: (lead.status, lead.email_status) for ref, lead in leads.items()}
    assert got == {
        "apollo:p-1": (LeadStatus.QUALIFIED, EmailStatus.VALID),
        "apollo:p-2": (LeadStatus.QUALIFIED, EmailStatus.VALID),
        "apollo:p-3": (LeadStatus.REJECTED, EmailStatus.VALID),
        "apollo:p-4": (LeadStatus.QUALIFIED, EmailStatus.INVALID),
        "apollo:p-5": (LeadStatus.REJECTED, EmailStatus.INVALID),
        "apollo:p-6": (LeadStatus.QUALIFIED, EmailStatus.INVALID),
        "apollo:p-7": (LeadStatus.REJECTED, EmailStatus.UNKNOWN),
    }
    assert leads["apollo:p-1"].icp_score == 100
    assert leads["apollo:p-3"].rejected_reason == "ICP score 45 < 60"
    assert leads["apollo:p-5"].rejected_reason == "email undeliverable, no LinkedIn"
    assert leads["apollo:p-7"].rejected_reason == "suppressed: competitor (client, by domain)"

    # Paid checks only for p-1, p-3, p-4, p-5 (not Apollo-verified, role or suppressed).
    checked = sorted(c for c in providers.verifier.calls if c.startswith("verify:"))
    assert checked == [f"verify:person{n}@company{n}.example" for n in (1, 3, 4, 5)]
    assert (run.qualified, run.rejected, run.checks) == (4, 3, 4)

    async with system_session() as db:
        history = (
            await db.scalars(
                select(LeadStatusHistory.to_status)
                .where(LeadStatusHistory.lead_id == leads["apollo:p-1"].id)
                .order_by(LeadStatusHistory.created_at, LeadStatusHistory.id)
            )
        ).all()
        assert history == [LeadStatus.NEW, LeadStatus.VERIFIED, LeadStatus.QUALIFIED]
        [cost] = (
            await db.scalars(select(CostRecord).where(CostRecord.kind == CostKind.VERIFICATION))
        ).all()
        assert cost.quantity == 4


async def test_leads_wait_while_emails_cannot_be_checked(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a, verifier=False)
    providers.apollo.people = [person(1), person(2, email_status=EmailStatus.VALID)]
    sourced = await run_sourcing(tenant_a.client.id, limit=5)

    run = await validate_leads(tenant_a.client.id, sourced.created_ids)
    assert (run.qualified, run.deferred) == (1, 1)
    assert "the email verifier is not set up" in run.notes

    # Verifier connected but out of credits: still waiting, nothing lost.
    await save_platform_key(api, await get_platform(), "verifier", "mv-good-key")
    providers.verifier.out_of_credits = True
    assert (await validate_leads(tenant_a.client.id)).deferred == 1

    providers.verifier.out_of_credits = False
    later = await validate_leads(tenant_a.client.id)  # the scheduled safety-net run
    assert (later.qualified, later.deferred) == (1, 0)
    statuses = {ref: lead.status for ref, lead in (await leads_of(tenant_a)).items()}
    assert statuses == {"apollo:p-1": LeadStatus.QUALIFIED, "apollo:p-2": LeadStatus.QUALIFIED}


async def test_validation_is_idempotent_and_handles_csv_leads(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    await connect(api, tenant_a)
    csv = (
        b"email,first_name,title,location\n"
        b"dana@buyer.example,Dana,Director of Sales,United States\n"
    )
    await api.post(
        "/api/v1/uploads/leads",
        files={"file": ("list.csv", csv, "text/csv")},
        headers=tenant_a.admin_headers,
    )
    first = await validate_leads(tenant_a.client.id)
    second = await validate_leads(tenant_a.client.id)
    assert (first.qualified, second.qualified, second.checks) == (1, 0, 0)


# ---------------------------------------------------------------- hiring signal


async def test_hiring_signal_is_searched_stored_and_shown(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    hiring = {"job_titles": ["SDR", "Account Executive"], "posted_within_days": 14}
    await connect(api, tenant_a, profile=PROFILE | {"icp": PROFILE["icp"] | {"hiring": hiring}})
    signal = {
        "kind": "hiring",
        "text": "Hiring: SDR",
        "date": "2026-12-12",
        "url": "https://jobs/1",
    }
    providers.apollo.people = [person(1, signals=[signal]), person(2)]

    await run_sourcing(tenant_a.client.id)

    searched = providers.apollo.searched_profiles[-1]
    assert searched.hiring_job_titles == ["SDR", "Account Executive"]
    assert (searched.hiring_within_days, searched.hiring_min_jobs) == (14, 1)
    stored = await leads_of(tenant_a)
    assert stored["apollo:p-1"].signals == [signal]
    assert stored["apollo:p-2"].signals is None

    page = (await api.get("/api/v1/leads", headers=tenant_a.admin_headers)).json()
    shown = {lead["first_name"]: lead["signals"] for lead in page["items"]}
    assert shown == {"Person1": [signal], "Person2": None}


async def test_hiring_signal_needs_a_role(api: AsyncClient, tenant_a: SeededTenant) -> None:
    bad = PROFILE | {"icp": PROFILE["icp"] | {"hiring": {"job_titles": []}}}
    resp = await api.put("/api/v1/client/profile", json=bad, headers=tenant_a.admin_headers)
    assert resp.status_code == 422


async def test_funding_signal_reaches_the_search(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    funding = {"within_days": 90, "min_amount_usd": 2_000_000}
    await connect(api, tenant_a, profile=PROFILE | {"icp": PROFILE["icp"] | {"funding": funding}})
    providers.apollo.people = [person(1)]
    await run_sourcing(tenant_a.client.id)
    searched = providers.apollo.searched_profiles[-1]
    assert (searched.funding_within_days, searched.funding_min_amount) == (90, 2_000_000)


async def test_tech_signal_reaches_the_search(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders
) -> None:
    tech = {"uses_any": ["HubSpot"], "not_using": ["Salesforce"]}
    await connect(api, tenant_a, profile=PROFILE | {"icp": PROFILE["icp"] | {"tech": tech}})
    providers.apollo.people = [person(1)]
    await run_sourcing(tenant_a.client.id)
    searched = providers.apollo.searched_profiles[-1]
    assert (searched.tech_uses_any, searched.tech_not_using) == (["HubSpot"], ["Salesforce"])

    empty = PROFILE | {"icp": PROFILE["icp"] | {"tech": {"uses_any": [" "]}}}
    resp = await api.put("/api/v1/client/profile", json=empty, headers=tenant_a.admin_headers)
    assert resp.status_code == 422
