"""Competitor engagement: parsing, the free filters and the outgoing requests. No real
calls (respx)."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import respx

from app.agents.research.schemas import ResearchBrief
from app.models.client import Client
from app.models.competitor import Competitor
from app.providers.enrichment.monid import (
    BASE_URL,
    CompanyPost,
    Engager,
    MonidClient,
    parse_company_page,
    parse_engagers,
)
from app.providers.http import ProviderHTTP
from app.providers.sources.apollo import BASE_URL as APOLLO_URL
from app.providers.sources.apollo import ApolloClient
from app.services.competitors import (
    _employee_of,
    _Engagement,
    competitors_due,
    engaged_signal,
    fits,
    profile_hash,
)
from app.services.messages import with_signals

NOW = datetime(2026, 12, 22, tzinfo=UTC)


async def _no_sleep(_: float) -> None:
    return None


def monid() -> MonidClient:
    http = ProviderHTTP(
        "monid", BASE_URL, {"Authorization": "Bearer mo-key"}, attempts=2, sleep=_no_sleep
    )
    return MonidClient("mo-key", http=http)


def test_parse_engagers_keeps_people_with_a_profile() -> None:
    output = {
        "data": {
            "items": [
                {
                    "actor": {
                        "name": "Dana  Lee",
                        "url": "https://www.linkedin.com/in/dana-lee?trk=x",
                        "headline": "VP Sales at Buyer Co",
                    },
                    "commentary": "Great point on churn",
                },
                {
                    "actor": {
                        "firstName": "Sam",
                        "lastName": "Fox",
                        "profileUrl": "https://linkedin.com/in/sam",
                    }
                },
                {"actor": {"name": "Rival Inc", "url": "https://www.linkedin.com/company/rival"}},
                {"actor": {"name": "No Url"}},
            ]
        }
    }
    dana, sam = parse_engagers(output, comments=True)
    assert dana == Engager(
        "Dana Lee",
        "https://www.linkedin.com/in/dana-lee",
        "VP Sales at Buyer Co",
        "Great point on churn",
    )
    assert (sam.name, sam.headline, sam.comment) == ("Sam Fox", None, None)
    assert parse_engagers(output)[0].comment is None  # reactions carry no comment
    assert parse_engagers(None) == []


def test_parse_company_page() -> None:
    page = parse_company_page(
        {"name": "Rival", "website": "https://rival.com", "followers": "12,400"}
    )
    assert page is not None and (page.name, page.website, page.followers) == (
        "Rival",
        "https://rival.com",
        12400,
    )
    assert parse_company_page({"data": {"company": {"name": "X"}}}) is not None
    assert parse_company_page({}) is None and parse_company_page(None) is None


def test_fits_filters_on_the_headline_for_free() -> None:
    titles, levels = ["Head of Sales", "Sales Director"], ["vp", "c_suite"]
    assert fits("Head of Sales | SaaS", titles, levels)
    assert fits("VP Revenue at Acme", titles, levels)  # seniority match
    assert fits("Founder & CEO", titles, levels)
    assert not fits("Software Engineer", titles, levels)
    assert not fits("Sales Director, open to work", titles, levels)
    assert not fits("Student at LSE", [], [])
    assert not fits("Technical Recruiter", [], [])
    assert not fits(None, [], [])
    assert fits("Operations Manager", [], [])  # no profile filters: anyone but non-buyers


def test_competitor_staff_are_spotted_from_the_headline() -> None:
    assert _employee_of("Account Executive at Rival", ["Rival"])
    assert _employee_of("AE @Rival | ex-Google", ["Rival"])
    assert not _employee_of("Head of Sales at Rivalry Labs", ["Rival"])
    assert not _employee_of("Ops lead, loves Rival's product", ["Rival"])


def test_engaged_signal_is_short_and_links_the_post() -> None:
    post = CompanyPost("How we cut churn by 30% in one quarter " * 4, "https://li/p/1", NOW)
    competitor = Competitor(name="Rival", slug="rival")
    e = _Engagement(Engager("Dana", "u", "VP", "hi"), competitor, post, commented=True)
    signal = engaged_signal(e)
    assert signal["kind"] == "engaged" and signal["url"] == "https://li/p/1"
    assert signal["text"].startswith("Commented on Rival's post: “How we cut churn")
    assert signal["text"].endswith("…”") and signal["date"] == "2026-12-22"


def test_the_writer_never_sees_the_engaged_signal() -> None:
    brief = ResearchBrief(
        company_summary="x",
        recent_events=[],
        personalization_hooks=[],
        likely_pain_points=[],
        tech_signals=[],
        icp_fit_score=80,
        icp_fit_reason="fits",
        do_not_contact_flags=[],
    )
    signal = {"kind": "engaged", "text": "Reacted to Rival's post", "date": None, "url": None}
    assert with_signals(brief, [signal]).recent_events == []


def test_competitors_are_due_on_profile_change_and_monthly() -> None:
    client = Client(name="Acme", website="acme.com", offer="Outbound", icp={})
    assert competitors_due(client, NOW)
    client.competitors_found_at, client.competitors_profile_hash = NOW, profile_hash(client)
    assert not competitors_due(client, NOW)
    client.offer = "Something else"
    assert competitors_due(client, NOW)
    client.competitors_profile_hash = profile_hash(client)
    assert competitors_due(client, NOW.replace(year=2027, month=2))


@respx.mock
async def test_post_engagers_caps_the_price() -> None:
    route = respx.post(f"{BASE_URL}/v1/run").respond(
        200, json={"status": "COMPLETED", "output": {"data": {"items": []}}, "cost": "0.0025"}
    )
    assert await monid().post_engagers("https://li/p/1", comments=False) == ([], Decimal("0.0025"))
    sent = json.loads(route.calls[0].request.content)
    assert sent["endpoint"] == "/linkedin.post_reactions"
    assert sent["input"]["body"] == {"url": "https://li/p/1", "limit": 100, "max_cost_usd": 0.005}
    await monid().post_engagers("https://li/p/1", comments=True)
    assert json.loads(route.calls[1].request.content)["endpoint"] == "/linkedin.post_comments"


@respx.mock
async def test_apollo_matches_people_by_linkedin_profile() -> None:
    route = respx.post(f"{APOLLO_URL}/people/bulk_match").respond(
        200,
        json={
            "matches": [
                {
                    "id": "p1",
                    "first_name": "Dana",
                    "linkedin_url": "https://www.linkedin.com/in/dana-lee",
                    "organization": {"name": "Buyer Co", "primary_domain": "buyer.example"},
                },
                None,
            ],
            "credits_consumed": 1,
        },
    )
    leads, credits = await ApolloClient("ap-key").match_linkedin(
        ["https://www.linkedin.com/in/dana-lee", "https://www.linkedin.com/in/nobody"]
    )
    assert credits == 1 and [lead.company_domain for lead in leads] == ["buyer.example"]
    assert json.loads(route.calls[0].request.content) == {
        "details": [
            {"linkedin_url": "https://www.linkedin.com/in/dana-lee"},
            {"linkedin_url": "https://www.linkedin.com/in/nobody"},
        ]
    }
