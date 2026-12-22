"""Loopster with fakes: it shares the day's leads with Apollo (half first, Apollo makes up
the rest), resumes from its cursor, and finds free work emails that are kept only when
they match the current company and pass the verifier."""

from collections.abc import Collection
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import CostRecord, Lead, SourceCursor
from app.models.enums import EmailStatus, IntegrationProvider, LeadSourceKind, LeadStatus
from app.providers import factory
from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.sources.loopster import FoundEmail
from app.services.free_email import find_free_email
from app.services.sourcing import run_sourcing
from tests.integration.conftest import FakeProviders, SeededTenant, get_platform, save_platform_key
from tests.integration.test_sourcing_validation import connect, person


class FakeLoopster:
    def __init__(self, key: str) -> None:
        self.key = key
        self.people: list[RawLead] = []
        self.cursors: list[str | None] = []
        self.emails: dict[str, FoundEmail] = {}
        self.email_calls: list[str] = []
        self.hiring_people: list[RawLead] = []
        self.hiring_calls: list[tuple[int, frozenset[str]]] = []

    async def check_credentials(self) -> bool:
        return self.key == "lp-good-key"

    async def search_markets(
        self,
        profile: ClientProfile,
        limit: int,
        *,
        state: str | None = None,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        self.cursors.append(state)
        fresh = [p for p in self.people if p.source_ref not in exclude_refs][:limit]
        more = len([p for p in self.people if p.source_ref not in exclude_refs]) > limit
        return SourcingResult(
            leads=fresh, next_page=1 if more else None, next_token="c-next" if more else None
        )

    async def search_hiring(
        self,
        profile: ClientProfile,
        limit: int,
        *,
        cursor: str | None = None,
        exclude_refs: Collection[str] = (),
        known_companies: Collection[str] = (),
    ) -> SourcingResult:
        self.hiring_calls.append((limit, frozenset(known_companies)))
        fresh = [p for p in self.hiring_people if p.source_ref not in exclude_refs][:limit]
        return SourcingResult(leads=fresh, next_page=1, next_token="h-next")

    async def find_work_email(self, linkedin_url: str, domain: str | None) -> FoundEmail | None:
        self.email_calls.append(linkedin_url)
        return self.emails.get(linkedin_url)


@pytest.fixture
def loopster(monkeypatch: pytest.MonkeyPatch) -> FakeLoopster:
    fake = FakeLoopster("lp-good-key")
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.LOOPSTER, lambda key: fake)
    return fake


def lp(n: int) -> RawLead:
    return person(100 + n, source_ref=f"loopster:p-{n}", email=None)


async def test_loopster_takes_half_and_apollo_the_rest(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, loopster: FakeLoopster
) -> None:
    await connect(api, tenant_a)  # quota 3 a day
    await save_platform_key(api, await get_platform(), "loopster", "lp-good-key")
    loopster.people = [lp(1)]  # Loopster finds one of its two
    providers.apollo.people = [person(n) for n in range(1, 6)]

    run = await run_sourcing(tenant_a.client.id)
    assert run.created == 3 and run.credits_used == 2
    assert providers.apollo.calls[-1] == "search:2:1"  # Apollo made up the difference
    async with system_session() as db:
        leads = (await db.scalars(select(Lead).where(Lead.client_id == tenant_a.client.id))).all()
        by_source = sorted(lead.source.value for lead in leads)
        assert by_source == ["apollo", "apollo", "loopster"]
        cursor = await db.scalar(
            select(SourceCursor).where(SourceCursor.source == LeadSourceKind.LOOPSTER)
        )
        assert cursor is not None and cursor.next_page is None  # Loopster ran out

    # An explicit run: Loopster is out of results, so Apollo is asked for all of it.
    run = await run_sourcing(tenant_a.client.id, limit=2, now=datetime.now(UTC) + timedelta(days=1))
    assert run.created == 2 and providers.apollo.calls[-1] == "search:2:2"


async def test_loopster_alone_resumes_from_its_cursor(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, loopster: FakeLoopster
) -> None:
    await connect(api, tenant_a)
    await save_platform_key(api, await get_platform(), "loopster", "lp-good-key")
    async with system_session() as db:  # no Apollo key: Loopster is the only search
        from app.models.platform_credential import PlatformCredential

        row = await db.scalar(
            select(PlatformCredential).where(
                PlatformCredential.provider == IntegrationProvider.APOLLO
            )
        )
        assert row is not None
        await db.delete(row)
        await db.commit()
    loopster.people = [lp(n) for n in range(1, 6)]

    first = await run_sourcing(tenant_a.client.id)
    assert first.created == 3 and loopster.cursors == [None]
    second = await run_sourcing(tenant_a.client.id, now=datetime.now(UTC) + timedelta(days=1))
    assert second.created == 2 and loopster.cursors[-1] == "c-next"
    assert [c for c in providers.apollo.calls if c.startswith("search")] == []


async def test_hiring_leads_come_first_when_the_profile_asks(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, loopster: FakeLoopster
) -> None:
    from tests.integration.test_sourcing_validation import PROFILE

    hiring = {"job_titles": ["SDR", "BDR"], "posted_within_days": 14}
    await connect(
        api, tenant_a, profile=PROFILE | {"icp": PROFILE["icp"] | {"hiring_leads": hiring}}
    )
    await save_platform_key(api, await get_platform(), "loopster", "lp-good-key")
    signal = {"kind": "hiring", "text": "Hiring: 3 open jobs for roles like SDR / BDR"}
    loopster.hiring_people = [
        person(
            200,
            source_ref="hiring:h-1",
            company_linkedin_url="https://linkedin.com/company/acme",
            signals=[signal],
        )
    ]
    loopster.people = [lp(n) for n in range(1, 6)]
    providers.apollo.people = [person(n) for n in range(1, 6)]

    run = await run_sourcing(tenant_a.client.id)  # quota 3: one each
    assert run.created == 3
    assert loopster.hiring_calls == [(1, frozenset())]
    async with system_session() as db:
        leads = (await db.scalars(select(Lead).where(Lead.client_id == tenant_a.client.id))).all()
        assert sorted(lead.source.value for lead in leads) == ["apollo", "hiring", "loopster"]
        hired = next(lead for lead in leads if lead.source == LeadSourceKind.HIRING)
        assert hired.signals and hired.signals[0]["kind"] == "hiring"

    # The next run skips the company it already used.
    await run_sourcing(tenant_a.client.id, now=datetime.now(UTC) + timedelta(days=1))
    assert loopster.hiring_calls[-1][1] == {
        "https://www.linkedin.com/company/acme",
        "company200.example",
    }


async def qualified_lead(tenant: SeededTenant, n: int, **fields: object) -> Lead:
    async with system_session() as db:
        lead = Lead(
            client_id=tenant.client.id,
            source=LeadSourceKind.LOOPSTER,
            status=LeadStatus.QUALIFIED,
            first_name="Ana",
            linkedin_url=f"https://www.linkedin.com/in/ana-{n}",
            company_domain="acme.com",
            **fields,
        )
        db.add(lead)
        await db.commit()
        return lead


async def test_free_email_is_kept_only_when_it_matches_and_checks_out(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, loopster: FakeLoopster
) -> None:
    await connect(api, tenant_a)
    await save_platform_key(api, await get_platform(), "loopster", "lp-good-key")
    good = await qualified_lead(tenant_a, 1)
    old_job = await qualified_lead(tenant_a, 2)
    bounces = await qualified_lead(tenant_a, 3)
    has_one = await qualified_lead(tenant_a, 4, email="ana4@acme.com")
    loopster.emails = {
        good.linkedin_url or "": FoundEmail("Ana1@Acme.com", True),
        old_job.linkedin_url or "": FoundEmail("ana2@oldjob.com", False),
        bounces.linkedin_url or "": FoundEmail("ana3@acme.com", True),
    }
    providers.verifier.verdicts = {"ana3@acme.com": EmailStatus.INVALID}

    cid = tenant_a.client.id
    assert await find_free_email(cid, good.id) == "ana1@acme.com"
    assert await find_free_email(cid, old_job.id) is None
    assert await find_free_email(cid, bounces.id) is None
    assert await find_free_email(cid, has_one.id) is None
    assert await find_free_email(cid, bounces.id) is None  # looked up once only
    assert len(loopster.email_calls) == 3
    checked = [c for c in providers.verifier.calls if c.startswith("verify:")]
    assert checked == ["verify:ana1@acme.com", "verify:ana3@acme.com"]

    async with system_session() as db:
        stored = await db.get(Lead, good.id)
        assert stored is not None and stored.email_status == EmailStatus.VALID
        marks = (await db.scalars(select(CostRecord).where(CostRecord.model == "loopster"))).all()
        assert len(marks) == 3 and all(m.cost_usd == 0 for m in marks)
        assert {m.source for m in marks} == {LeadSourceKind.LOOPSTER}


async def test_no_free_email_without_a_verifier(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, loopster: FakeLoopster
) -> None:
    await connect(api, tenant_a, verifier=False)
    await save_platform_key(api, await get_platform(), "loopster", "lp-good-key")
    lead = await qualified_lead(tenant_a, 1)
    assert await find_free_email(tenant_a.client.id, lead.id) is None
    assert loopster.email_calls == []
