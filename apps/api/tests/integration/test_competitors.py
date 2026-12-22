"""Competitor engagement end to end with fakes: AI finds competitors, their pages are
checked, engagers are filtered, matched and stored as leads, nothing is paid twice."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.agents.competitors import CompanyFacts, CompetitorSuggestion
from app.core.db import system_session
from app.models import Competitor, CompetitorPost, CostRecord, Lead
from app.models.client import Client
from app.models.enums import IntegrationProvider, LeadSourceKind
from app.providers import factory
from app.providers.enrichment.monid import CompanyPage, CompanyPost, Engager
from app.services import competitors as service
from tests.integration.conftest import FakeProviders, SeededTenant, get_platform, save_platform_key
from tests.integration.test_sourcing_validation import PROFILE, person

NOW = datetime(2026, 12, 22, tzinfo=UTC)
LI = "https://www.linkedin.com/in/"


def suggestion(
    name: str, slug: str | None, confidence: str = "high", **kw: Any
) -> CompetitorSuggestion:
    return CompetitorSuggestion(
        name=name,
        website=kw.get("website", f"{name.lower()}.com"),
        linkedin_url=f"https://www.linkedin.com/company/{slug}" if slug else None,
        reason="Same offer, same buyers",
        confidence=confidence,  # type: ignore[arg-type]
    )


class FakeMonid:
    def __init__(self, key: str) -> None:
        self.key = key
        self.calls: list[str] = []
        self.pages: dict[str, CompanyPage | None] = {}
        self.posts: dict[str, list[CompanyPost]] = {}
        self.engagers: dict[tuple[str, bool], list[Engager]] = {}

    async def check_credentials(self) -> bool:
        return True

    async def company_page(self, slug: str) -> tuple[CompanyPage | None, Decimal]:
        self.calls.append(f"page:{slug}")
        return self.pages.get(slug), Decimal("0.00015")

    async def company_posts(self, slug: str, limit: int = 5) -> tuple[list[CompanyPost], Decimal]:
        self.calls.append(f"posts:{slug}")
        return self.posts.get(slug, []), Decimal("0.00015")

    async def post_engagers(
        self, post_url: str, *, comments: bool
    ) -> tuple[list[Engager], Decimal]:
        self.calls.append(f"{'comments' if comments else 'reactions'}:{post_url}")
        return self.engagers.get((post_url, comments), []), Decimal("0.0025")


@pytest.fixture
def monid(monkeypatch: pytest.MonkeyPatch) -> FakeMonid:
    fake = FakeMonid("mo-good-key")
    monkeypatch.setitem(factory.BUILDERS, IntegrationProvider.MONID, lambda key: fake)
    return fake


@pytest.fixture
def ai(monkeypatch: pytest.MonkeyPatch) -> list[CompetitorSuggestion]:
    """What the fake AI suggests; the facts it was given are kept in ``asked``."""
    answer: list[CompetitorSuggestion] = []

    async def fake_find(facts: CompanyFacts, **_: Any) -> list[CompetitorSuggestion]:
        asked.append(facts)
        return answer

    asked: list[CompanyFacts] = []
    monkeypatch.setattr(service, "find_competitors", fake_find)
    monkeypatch.setattr(service, "_asked", asked, raising=False)
    return answer


async def setup(api: AsyncClient, t: SeededTenant) -> None:
    profile = PROFILE | {"website": "https://www.acme.example/home"}
    assert (
        await api.put("/api/v1/client/profile", json=profile, headers=t.admin_headers)
    ).status_code == 200
    platform = await get_platform()
    await save_platform_key(api, platform, "apollo", "ap-good-key")
    await save_platform_key(api, platform, "monid", "mo-good-key")


async def test_ai_competitors_are_checked_before_use(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, monid: FakeMonid, ai: list
) -> None:
    await setup(api, tenant_a)
    ai.extend(
        [
            suggestion("Rival", "rival", "medium"),
            suggestion("Invented", "invented"),  # no such page
            suggestion("Namesake", "namesake"),  # the page is another company
            suggestion("Acme", "acme-itself"),  # the client itself
            suggestion("NoPage", None),  # no LinkedIn page found
            suggestion("Giant", "giant"),  # too big to be a real competitor
            suggestion("Closest", "closest", "high"),
        ]
    )
    monid.pages = {
        "rival": CompanyPage("Rival", "https://rival.com", 5000),
        "namesake": CompanyPage("Something Else Ltd", "https://else.com", 900),
        "giant": CompanyPage("Giant", "https://giant.com", 9_000_000),
        "closest": CompanyPage("Closest Inc.", None, None),
    }

    found = await service.refresh_competitors(tenant_a.client.id, now=NOW)
    assert found.kept == ["Closest Inc.", "Rival"]  # high confidence first
    facts = service._asked[0]  # type: ignore[attr-defined]
    assert (facts.name, facts.website) == ("Acme", "acme.example")
    assert "acme-itself" not in " ".join(monid.calls)  # never looked up

    resp = await api.get("/api/v1/competitors", headers=tenant_a.admin_headers)
    body = resp.json()
    assert [c["name"] for c in body["competitors"]] == ["Closest Inc.", "Rival"]
    assert body["found_at"] is not None

    # A person removes one: gone for good, even when the AI suggests it again.
    rival = next(c for c in body["competitors"] if c["name"] == "Rival")
    assert (
        await api.delete(f"/api/v1/competitors/{rival['id']}", headers=tenant_a.admin_headers)
    ).status_code == 204
    monid.calls.clear()
    await service.refresh_competitors(tenant_a.client.id, now=NOW)
    assert "page:rival" not in monid.calls
    names = [
        c["name"]
        for c in (await api.get("/api/v1/competitors", headers=tenant_a.admin_headers)).json()[
            "competitors"
        ]
    ]
    assert names == ["Closest Inc."]


async def test_engagers_become_leads_once(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, monid: FakeMonid
) -> None:
    await setup(api, tenant_a)
    async with system_session() as db:
        db.add(
            Competitor(
                client_id=tenant_a.client.id,
                name="Rival",
                domain="rival.com",
                slug="rival",
                linkedin_url="https://www.linkedin.com/company/rival",
                confidence="high",
                removed=False,
                found_at=NOW,
            )
        )
        await db.commit()
    post = CompanyPost(
        "How we cut churn by 30%", "https://li/p/new", datetime(2026, 12, 20, tzinfo=UTC)
    )
    old = CompanyPost("Old news", "https://li/p/old", datetime(2026, 10, 1, tzinfo=UTC))
    monid.posts = {"rival": [post, old]}
    monid.engagers = {
        ("https://li/p/new", True): [
            Engager("Dana Lee", f"{LI}dana", "VP of Sales at Buyer Co", "So true"),
            Engager("Rob Staff", f"{LI}rob", "Account Executive at Rival", "Proud!"),
        ],
        ("https://li/p/new", False): [
            Engager("Dana Lee", f"{LI}dana", "VP of Sales at Buyer Co"),  # also reacted
            Engager("Stu Dent", f"{LI}stu", "Student at LSE"),
            Engager("Eng Ineer", f"{LI}eng", "Software Engineer"),
            Engager("Kim Park", f"{LI}kim", "Sales Director, Retail"),
            Engager("Ex Rival", f"{LI}exr", "VP Sales"),  # Apollo says: works at Rival
        ],
    }
    providers.apollo.people = [
        person(1, linkedin_url=f"{LI}dana", title="VP of Sales", company_domain="buyer.example"),
        person(2, linkedin_url=f"{LI}kim", title="Sales Director", company_domain="shop.example"),
        person(3, linkedin_url=f"{LI}exr", title="VP Sales", company_domain="rival.com"),
    ]

    run = await service.check_engagers(tenant_a.client.id, now=NOW)
    assert (run.posts, run.engagers) == (1, 7)  # the old post is skipped
    assert run.candidates == 3  # dana (commenter first), kim, exr; staff, student, engineer out
    assert "match_linkedin:3" in providers.apollo.calls
    assert len(run.created_ids) == 2

    async with system_session() as db:
        leads = (await db.scalars(select(Lead).where(Lead.client_id == tenant_a.client.id))).all()
        posts = (await db.scalars(select(CompetitorPost))).all()
        costs = (
            await db.scalars(select(CostRecord).where(CostRecord.client_id == tenant_a.client.id))
        ).all()
        client = await db.get(Client, tenant_a.client.id)
    by_url = {lead.linkedin_url: lead for lead in leads}
    assert set(by_url) == {f"{LI}dana", f"{LI}kim"}
    dana = by_url[f"{LI}dana"]
    assert dana.source == LeadSourceKind.COMPETITOR_ENGAGEMENT
    assert dana.signals == [
        {
            "kind": "engaged",
            "text": "Commented on Rival's post: “How we cut churn by 30%”",
            "date": "2026-12-20",
            "url": "https://li/p/new",
        }
    ]
    assert by_url[f"{LI}kim"].signals[0]["text"].startswith("Reacted to Rival's post")  # type: ignore[index]
    assert [(p.post_url, p.engagers) for p in posts] == [("https://li/p/new", 7)]
    calls = sorted(c.call or "" for c in costs if c.model in ("monid", "apollo"))
    assert calls == ["competitor_posts", "match_engagers", "post_comments", "post_reactions"]
    assert client is not None and client.engagers_checked_at == NOW

    # Next week: the same post is not paid for again, known people are not looked up.
    monid.calls.clear()
    providers.apollo.calls.clear()
    again = await service.check_engagers(tenant_a.client.id, now=NOW)
    assert again.posts == 0 and again.created_ids == []
    assert monid.calls == ["posts:rival"]
    assert not any(c.startswith("match_linkedin") for c in providers.apollo.calls)


async def test_nothing_runs_without_the_keys(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, monid: FakeMonid, ai: list
) -> None:
    profile = PROFILE | {"website": "acme.example"}
    assert (
        await api.put("/api/v1/client/profile", json=profile, headers=tenant_a.admin_headers)
    ).status_code == 200
    found = await service.refresh_competitors(tenant_a.client.id, now=NOW)
    engaged = await service.check_engagers(tenant_a.client.id, now=NOW)
    assert found.skipped == "Monid is not set up" and service._asked == []  # type: ignore[attr-defined]
    assert engaged.skipped == "Monid or Apollo is not set up" and monid.calls == []


async def test_refresh_is_admin_only_and_queues_a_run(
    api: AsyncClient, tenant_a: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[str] = []
    monkeypatch.setattr("app.api.competitors.queue_competitors", lambda c: queued.append(c) or True)
    resp = await api.post("/api/v1/competitors/refresh", headers=tenant_a.admin_headers)
    assert resp.status_code == 200 and resp.json()["refresh_queued"] is True
    assert queued == [str(tenant_a.client.id)]
    member = await api.post("/api/v1/competitors/refresh", headers=tenant_a.member_headers)
    assert member.status_code == 403


async def test_profile_saves_the_website_as_a_domain(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    h = tenant_a.admin_headers
    resp = await api.put(
        "/api/v1/client/profile",
        json=PROFILE | {"website": "https://www.Acme.example/about"},
        headers=h,
    )
    assert resp.status_code == 200 and resp.json()["profile"]["website"] == "acme.example"
    bad = await api.put(
        "/api/v1/client/profile", json=PROFILE | {"website": "not a site"}, headers=h
    )
    assert bad.status_code == 422
    cleared = await api.put("/api/v1/client/profile", json=PROFILE, headers=h)
    assert cleared.json()["profile"]["website"] is None


async def test_a_competitor_whose_engagers_rarely_fit_is_paused(
    api: AsyncClient, tenant_a: SeededTenant, providers: FakeProviders, monid: FakeMonid, ai: list
) -> None:
    from app.models.enums import LeadStatus

    await setup(api, tenant_a)
    async with system_session() as db:
        weak = Competitor(
            client_id=tenant_a.client.id,
            name="Weak",
            domain="weak.com",
            slug="weak",
            linkedin_url="https://www.linkedin.com/company/weak",
            confidence="high",
            removed=False,
            found_at=NOW,
        )
        good = Competitor(
            client_id=tenant_a.client.id,
            name="Good",
            domain="good.com",
            slug="good",
            linkedin_url="https://www.linkedin.com/company/good",
            confidence="high",
            removed=False,
            found_at=NOW,
        )
        db.add_all([weak, good])
        await db.flush()
        for c in (weak, good):
            db.add(
                CompetitorPost(
                    client_id=tenant_a.client.id,
                    competitor_id=c.id,
                    post_url=f"https://li/{c.slug}",
                    engagers=10,
                )
            )
        # 12 checked leads from Weak's post, none fit; 10 from Good's, 3 fit; 5 unchecked.
        for i in range(27):
            slug, status = (
                ("weak", LeadStatus.REJECTED)
                if i < 12
                else ("good", LeadStatus.QUALIFIED if i < 15 else LeadStatus.REJECTED)
                if i < 22
                else ("weak", LeadStatus.NEW)
            )
            db.add(
                Lead(
                    client_id=tenant_a.client.id,
                    first_name=f"P{i}",
                    linkedin_url=f"{LI}p{i}",
                    source=LeadSourceKind.COMPETITOR_ENGAGEMENT,
                    status=status,
                    signals=[
                        {"kind": "engaged", "text": "x", "date": None, "url": f"https://li/{slug}"}
                    ],
                )
            )
        await db.commit()

    run = await service.check_engagers(tenant_a.client.id, now=NOW)
    assert "posts:weak" not in monid.calls and "posts:good" in monid.calls
    assert run.skipped is None

    body = (await api.get("/api/v1/competitors", headers=tenant_a.admin_headers)).json()
    rows = {c["name"]: c for c in body["competitors"]}
    assert (
        rows["Good"]["leads_found"],
        rows["Good"]["leads_qualified"],
        rows["Good"]["paused_reason"],
    ) == (10, 3, None)
    assert rows["Weak"]["paused_reason"] == "Paused automatically: only 0 of 12 of its engagers fit"
    assert [c["name"] for c in body["competitors"]] == ["Good", "Weak"]  # paused last

    # The next competitor search neither suggests nor deletes the paused one.
    ai.extend([suggestion("Weak", "weak"), suggestion("Fresh", "fresh")])
    monid.pages = {
        "weak": CompanyPage("Weak", "https://weak.com", 500),
        "fresh": CompanyPage("Fresh", "https://fresh.com", 800),
    }
    monid.calls.clear()
    found = await service.refresh_competitors(tenant_a.client.id, now=NOW)
    assert found.kept == ["Fresh"] and "page:weak" not in monid.calls
    names = {
        c["name"]
        for c in (await api.get("/api/v1/competitors", headers=tenant_a.admin_headers)).json()[
            "competitors"
        ]
    }
    assert names == {"Fresh", "Weak"}  # Good was not suggested again; Weak stays paused
