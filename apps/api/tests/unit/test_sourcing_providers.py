"""Apollo search/enrichment and MillionVerifier adapters (respx; no network)."""

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from app.models.enums import EmailStatus
from app.providers.base import ClientProfile, RawLead
from app.providers.http import (
    ProviderAuthError,
    ProviderHTTP,
    ProviderOutOfCredits,
    ProviderUnavailable,
)
from app.providers.sources.apollo import BASE_URL as AP
from app.providers.sources.apollo import (
    ApolloClient,
    company_search_params,
    funding_signal,
    hiring_signal,
    new_role_signal,
    role_start,
    search_params,
    tech_signal,
    tech_uid,
)
from app.providers.verification.verifier import BASE_URL as MV
from app.providers.verification.verifier import MillionVerifierClient

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def fixture(path: str) -> Any:
    return json.loads((FIXTURES / path).read_text(encoding="utf-8"))


async def _no_sleep(_: float) -> None:
    return None


def apollo() -> ApolloClient:
    return ApolloClient(
        "ap-key", ProviderHTTP("apollo", AP, {"x-api-key": "ap-key"}, attempts=2, sleep=_no_sleep)
    )


def verifier() -> MillionVerifierClient:
    return MillionVerifierClient(
        "mv-key", ProviderHTTP("verifier", MV, {}, attempts=2, sleep=_no_sleep)
    )


PROFILE = ClientProfile(
    titles=["VP Sales"],
    seniorities=["c_suite", "vp"],
    industries=["Computer Software"],
    company_size_min=50,
    locations=["United States"],
)


# ---------------------------------------------------------------- Apollo


def test_search_params_map_icp_to_apollo_filters() -> None:
    params = search_params(PROFILE, page=3)
    assert params == {
        "page": 3,
        "per_page": 100,
        "person_titles[]": ["VP Sales"],
        "person_seniorities[]": ["c_suite", "owner", "founder", "partner", "vp"],
        "person_locations[]": ["United States"],
        "organization_industries[]": ["computer software"],
        "organization_num_employees_ranges[]": ["50,1000000"],
    }
    assert search_params(ClientProfile(), 1) == {"page": 1, "per_page": 100}


@respx.mock
async def test_search_skips_known_people_and_enriches_the_rest() -> None:
    search = respx.post(f"{AP}/mixed_people/api_search").respond(
        200, json=fixture("apollo/people_search_page.json")
    )
    enrich = respx.post(f"{AP}/people/bulk_match").respond(
        200, json=fixture("apollo/bulk_match.json")
    )

    result = await apollo().search(PROFILE, 10, exclude_refs={"apollo:p-003"})

    assert search.calls.last.request.headers["x-api-key"] == "ap-key"
    assert "person_titles%5B%5D=VP+Sales" in str(search.calls.last.request.url)
    sent = json.loads(enrich.calls.last.request.content)
    assert sent == {"details": [{"id": "p-001"}, {"id": "p-002"}]}  # p-003 was known
    assert "reveal_personal_emails=false" in str(enrich.calls.last.request.url)

    [lead] = result.leads  # p-002 did not match (null)
    assert lead.model_dump() == {
        "source_ref": "apollo:p-001",
        "first_name": "Ana",
        "last_name": "Perez",
        "title": "VP of Sales",
        "company_name": "Northwind",
        "company_domain": "northwind.example",
        "email": "ana.perez@northwind.example",
        "email_status": EmailStatus.VALID,
        "linkedin_url": "http://www.linkedin.com/in/ana-perez-123",
        "seniority": "vp",
        "industry": "computer software",
        "company_size": 250,
        "location": "Austin, Texas, United States",
        "organization_id": lead.organization_id,
        "company_linkedin_url": lead.company_linkedin_url,
        "technologies": lead.technologies,
        "role_started": lead.role_started,
        "signals": [],
    }
    assert (result.credits_used, result.total_available) == (1, 3)
    assert result.next_page is None  # a short page: no more results


def test_hiring_signal_adds_job_post_filters() -> None:
    hiring = ClientProfile(hiring_job_titles=["SDR"], hiring_within_days=30, hiring_min_jobs=3)
    params = search_params(hiring, 1, today=date(2026, 12, 21))
    assert params["q_organization_job_titles[]"] == ["SDR"]
    assert params["organization_job_posted_at_range[min]"] == "2026-11-21"
    assert params["organization_num_jobs_range[min]"] == 3


def test_hiring_signal_picks_the_newest_matching_post_in_the_window() -> None:
    posts = [
        {"title": "Senior SDR", "url": "u1", "posted_at": "2026-12-01T00:00:00Z"},
        {"title": "SDR (EMEA)", "url": "u2", "posted_at": "2026-12-15T00:00:00Z"},
        {"title": "Office manager", "url": "u3", "posted_at": "2026-12-20T00:00:00Z"},
        {"title": "SDR", "url": "u4", "posted_at": "2026-10-01T00:00:00Z"},  # too old
    ]
    assert hiring_signal(posts, ["sdr"], date(2026, 11, 21)) == {
        "kind": "hiring",
        "text": "Hiring: SDR (EMEA)",
        "date": "2026-12-15",
        "url": "u2",
    }
    assert hiring_signal(posts, ["Account Executive"], None) is None


@respx.mock
async def test_search_looks_up_job_posts_once_per_company() -> None:
    respx.post(f"{AP}/mixed_people/api_search").respond(
        200, json=fixture("apollo/people_search_page.json")
    )
    match = fixture("apollo/bulk_match.json")
    org = match["matches"][0]["organization"] | {"id": "org-1"}
    match["matches"][0]["organization"] = org
    respx.post(f"{AP}/people/bulk_match").respond(200, json=match)
    today = datetime.now(UTC).date().isoformat()
    posts = respx.get(f"{AP}/organizations/org-1/job_postings").respond(
        200, json={"organization_job_postings": [{"title": "SDR", "url": "u", "posted_at": today}]}
    )
    profile = PROFILE.model_copy(update={"hiring_job_titles": ["SDR"], "hiring_within_days": 30})

    result = await apollo().search(profile, 10)

    assert posts.call_count == 1
    [lead] = result.leads
    assert lead.signals == [{"kind": "hiring", "text": "Hiring: SDR", "date": today, "url": "u"}]
    assert result.credits_used == 2  # 1 enrichment + 1 job post page


def test_funding_searches_companies_then_their_people() -> None:
    funded = PROFILE.model_copy(
        update={"funding_within_days": 180, "funding_min_amount": 5_000_000}
    )
    assert company_search_params(funded, 2, today=date(2026, 12, 21)) == {
        "page": 2,
        "per_page": 100,
        "organization_industries[]": ["computer software"],
        "organization_num_employees_ranges[]": ["50,1000000"],
        "latest_funding_date_range[min]": "2026-06-24",
        "latest_funding_amount_range[min]": 5_000_000,
    }
    people = search_params(funded, 1, organization_ids=["o1", "o2"])
    assert people["organization_ids[]"] == ["o1", "o2"]
    assert "organization_industries[]" not in people  # the companies are already chosen


def test_tech_filters_use_apollo_ids() -> None:
    tech = ClientProfile(
        tech_uses_any=["HubSpot", "Google Analytics"], tech_not_using=["Salesforce.com"]
    )
    params = search_params(tech, 1)
    assert params["currently_using_any_of_technology_uids[]"] == ["hubspot", "google_analytics"]
    assert params["currently_not_using_any_of_technology_uids[]"] == ["salesforce_com"]
    assert tech_uid("  Marketo ") == "marketo"


def test_tech_signal_only_with_data() -> None:
    assert tech_signal(["Gmail", "HubSpot"], ["Salesforce", "hubspot"]) == {
        "kind": "tech",
        "text": "Uses HubSpot",
        "date": None,
        "url": None,
    }
    assert tech_signal([], ["HubSpot"]) is None  # the company's tools are unknown: no claim


def test_new_executive_is_flagged_from_the_current_job() -> None:
    person = {
        "employment_history": [
            {"current": False, "start_date": "2019-01-01", "title": "Director"},
            {"current": True, "start_date": "2026-10-15", "title": "VP Sales"},
        ]
    }
    assert role_start(person) == "2026-10-15"
    assert role_start({}) is None

    today = date(2026, 12, 21)
    vp = RawLead(source_ref="apollo:1", title="VP Sales", seniority="vp", role_started="2026-10-15")
    assert new_role_signal(vp, today) == {
        "kind": "new_role",
        "text": "New in role: VP Sales",
        "date": "2026-10-15",
        "url": None,
    }
    old = vp.model_copy(update={"role_started": "2026-01-10"})
    manager = vp.model_copy(update={"seniority": "manager"})
    vague = vp.model_copy(update={"role_started": "2026-10"})
    assert [new_role_signal(x, today) for x in (old, manager, vague)] == [None, None, None]


def test_funding_signal_text() -> None:
    org = {"latest_funding_stage": "Series A", "latest_funding_round_date": "2026-11-03T00:00:00Z"}
    assert funding_signal(org) == {
        "kind": "funding",
        "text": "Raised Series A",
        "date": "2026-11-03",
        "url": None,
    }
    assert funding_signal({"latest_funding_stage": "Venture (Round not Specified)"})["text"] == (
        "Raised new funding"
    )


@respx.mock
async def test_funded_search_tags_leads_with_their_round() -> None:
    orgs = respx.post(f"{AP}/mixed_companies/search").respond(
        200,
        json={
            "organizations": [{"id": "org-1", "latest_funding_stage": "Seed"}],
            "pagination": {"total_entries": 1},
        },
    )
    people = respx.post(f"{AP}/mixed_people/api_search").respond(
        200, json=fixture("apollo/people_search_page.json")
    )
    match = fixture("apollo/bulk_match.json")
    match["matches"][0]["organization"] = match["matches"][0]["organization"] | {"id": "org-1"}
    respx.post(f"{AP}/people/bulk_match").respond(200, json=match)
    funded = PROFILE.model_copy(update={"funding_within_days": 90})

    result = await apollo().search(funded, 10)

    assert orgs.call_count == 1
    assert "organization_ids%5B%5D=org-1" in str(people.calls.last.request.url)
    [lead] = result.leads
    assert lead.signals[0]["text"] == "Raised Seed"
    assert result.credits_used == 2  # 1 company page + 1 enrichment
    assert result.next_page is None  # one short company page: no more


@respx.mock
async def test_search_stops_mid_page_and_resumes_there() -> None:
    respx.post(f"{AP}/mixed_people/api_search").respond(
        200, json=fixture("apollo/people_search_page.json")
    )
    enrich = respx.post(f"{AP}/people/bulk_match").respond(
        200, json=fixture("apollo/bulk_match.json")
    )
    result = await apollo().search(PROFILE, 1, start_page=4)
    assert json.loads(enrich.calls.last.request.content) == {"details": [{"id": "p-001"}]}
    assert result.next_page == 4


@respx.mock
async def test_search_keeps_paid_leads_when_credits_run_out() -> None:
    page = {"total_entries": 500, "people": [{"id": f"p-{i}"} for i in range(100)]}
    respx.post(f"{AP}/mixed_people/api_search").respond(200, json=page)
    respx.post(f"{AP}/people/bulk_match").mock(
        side_effect=[
            httpx.Response(200, json=fixture("apollo/bulk_match.json")),
            httpx.Response(422, json={"error": "You have insufficient credits"}),
        ]
    )
    result = await apollo().search(PROFILE, 50, start_page=2)
    assert len(result.leads) == 1 and result.credits_used == 1
    assert result.out_of_credits and result.error and result.next_page == 2


@respx.mock
async def test_search_with_bad_key_raises_auth_error() -> None:
    respx.post(f"{AP}/mixed_people/api_search").respond(401, json={"error": "Invalid key"})
    with pytest.raises(ProviderAuthError):
        await apollo().search(PROFILE, 5)


@respx.mock
async def test_locked_email_placeholder_is_dropped() -> None:
    body = fixture("apollo/bulk_match.json")
    body["matches"][0]["email"] = "email_not_unlocked@domain.com"
    respx.post(f"{AP}/people/bulk_match").respond(200, json=body)
    [lead], _ = await apollo().enrich(["p-001", "p-002"])
    assert lead.email is None and lead.email_status == EmailStatus.UNKNOWN


# ---------------------------------------------------------------- MillionVerifier


@respx.mock
@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("verify_ok", EmailStatus.VALID),
        ("verify_catch_all", EmailStatus.RISKY),
        ("verify_unknown", EmailStatus.UNKNOWN),
        ("verify_invalid", EmailStatus.INVALID),
        ("verify_disposable", EmailStatus.INVALID),
    ],
)
async def test_verifier_maps_results(name: str, status: EmailStatus) -> None:
    route = respx.get(f"{MV}/").respond(200, json=fixture(f"millionverifier/{name}.json"))
    assert await verifier().verify(["a@x.example", "a@x.example"]) == {"a@x.example": status}
    assert route.call_count == 1  # duplicates checked once
    params = route.calls.last.request.url.params
    assert (params["api"], params["email"], params["timeout"]) == ("mv-key", "a@x.example", "20")


@respx.mock
@pytest.mark.parametrize(
    ("name", "error"),
    [("verify_error_apikey", ProviderAuthError), ("verify_error_credits", ProviderOutOfCredits)],
)
async def test_verifier_account_errors_raise(name: str, error: type[Exception]) -> None:
    respx.get(f"{MV}/").respond(200, json=fixture(f"millionverifier/{name}.json"))
    with pytest.raises(error):
        await verifier().verify(["a@x.example"])


@respx.mock
async def test_verifier_retries_cloudflare_errors() -> None:
    respx.get(f"{MV}/").mock(
        side_effect=[
            httpx.Response(520, text="error code: 520"),
            httpx.Response(200, json=fixture("millionverifier/verify_ok.json")),
        ]
    )
    assert await verifier().verify(["a@x.example"]) == {"a@x.example": EmailStatus.VALID}


@respx.mock
async def test_verifier_gives_up_when_down() -> None:
    respx.get(f"{MV}/").respond(520, text="error code: 520")
    with pytest.raises(ProviderUnavailable):
        await verifier().verify(["a@x.example"])


@respx.mock
async def test_verifier_check_credentials() -> None:
    route = respx.get(f"{MV}/credits").respond(200, json={"credits": 1200})
    assert await verifier().check_credentials() is True
    assert route.calls.last.request.url.params["api"] == "mv-key"
    route.respond(200, json=fixture("millionverifier/credits_bad_key.json"))
    assert await verifier().check_credentials() is False


@respx.mock
async def test_people_at_searches_one_company_with_person_filters_only() -> None:
    route = respx.post(f"{AP}/mixed_people/api_search").respond(
        200, json={"people": [], "total_entries": 0}
    )
    profile = ClientProfile(
        titles=["sales"],
        seniorities=["vp"],
        locations=["United States"],
        industries=["software"],
        hiring_job_titles=["SDR"],
    )
    result = await apollo().people_at(profile, "acme.example", 2)
    url = str(route.calls.last.request.url)
    assert "q_organization_domains_list%5B%5D=acme.example" in url
    assert "person_titles%5B%5D=sales" in url
    assert "person_locations" not in url and "industry" not in url and "job_titles" not in url
    assert result.leads == [] and result.credits_used == 0
