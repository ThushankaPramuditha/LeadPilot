"""Loopster adapter: profile -> search filters, records -> leads, paging, email runs."""

import json

import httpx
import pytest
import respx

from app.providers.base import ClientProfile
from app.providers.http import ProviderError, ProviderHTTP
from app.providers.sources.loopster import (
    BASE_URL,
    EMAIL_TEMPLATE,
    LoopsterClient,
    band_size,
    countries,
    filters_for,
    hiring_filters,
    industries,
    markets,
    raw_lead,
    size_bands,
)

OPTIONS = ["Information Technology", "IT Services & Consulting", "Software", "Retail"]
FILTERS = {"filters": [{"id": "companyIndustry", "options": [{"value": o} for o in OPTIONS]}]}


async def _no_sleep(_: float) -> None:
    return None


def client() -> LoopsterClient:
    http = ProviderHTTP(
        "loopster", BASE_URL, {"Authorization": "Bearer lp"}, attempts=1, sleep=_no_sleep
    )
    return LoopsterClient("lp", http, sleep=_no_sleep)


def record(i: int, **fields: str) -> dict[str, object]:
    return {
        "id": f"p-{i}",
        "fields": {
            "linkedinUrl": f"https://www.linkedin.com/in/p-{i}",
            "firstName": "Ana",
            "lastName": f"Doe{i}",
            "title": "VP Sales",
            "seniority": "C Suite",
            "companyName": "Acme",
            "companyDomain": "acme.com",
            "companySizeBand": "51-200",
            "location": "Austin, Texas, United States",
            **fields,
        },
    }


def test_profile_maps_to_loopster_filters() -> None:
    profile = ClientProfile(
        titles=["VP of Sales"],
        seniorities=["c_suite", "director", "unknown"],
        industries=["Software", "Technology", "IT", "FMCG"],
        company_size_min=50,
        company_size_max=500,
        locations=["USA", "UK"],
    )
    f = filters_for(profile, OPTIONS)
    assert f["jobTitle"] == {"kind": "textList", "include": ["VP of Sales"], "mode": "contains"}
    assert f["seniority"]["include"] == ["C Suite", "Owner", "Partner", "Director"]
    assert f["companyIndustry"]["include"] == [
        "Software",
        "Information Technology",
        "IT Services & Consulting",
        "FMCG",  # no option: sent as it is
    ]
    assert f["companySizeBand"]["include"] == ["51-200", "201-500"]  # 21-50 is mostly under
    assert f["country"]["include"][:3] == ["United States", "United Kingdom", "Great Britain"]
    assert "Usa" not in f["country"]["include"]


def test_global_or_empty_profile_parts_add_no_filter() -> None:
    f = filters_for(ClientProfile(locations=["UK", "global"]), OPTIONS)
    assert f == {}
    assert countries(["Germany"]) == ["Germany"]
    assert size_bands(None, None) == [] and size_bands(6000, None) == ["5001+"]
    assert size_bands(100, 120) == ["51-200"]  # no band's middle inside: the overlapping one
    assert industries(["Agencies"], ["Insurance Agencies and Brokerages"]) == ["Agencies"]
    assert industries([" "], OPTIONS) == []


def test_record_becomes_a_lead() -> None:
    lead = raw_lead(record(1))
    assert lead is not None
    assert lead.source_ref == "loopster:p-1" and lead.seniority == "c_suite"
    assert lead.company_size == 125 == band_size("51-200")
    assert band_size("5001+") == 5001 and band_size(None) is None
    assert raw_lead({"id": "x", "fields": {"firstName": "No", "lastName": "Url"}}) is None


@respx.mock
async def test_search_pages_until_enough_and_skips_known_people() -> None:
    respx.get(f"{BASE_URL}/v1/search/filters").respond(json=FILTERS)
    pages = [
        {"records": [record(1), record(2)], "nextCursor": "c1", "approximateTotal": 90},
        {"records": [record(3), record(4)], "nextCursor": "c2"},
    ]
    route = respx.post(f"{BASE_URL}/v1/search").mock(
        side_effect=[httpx.Response(200, json=p) for p in pages]
    )
    result = await client().search(
        ClientProfile(titles=["VP Sales"]), 3, cursor="c0", exclude_refs={"loopster:p-2"}
    )
    assert [r.source_ref for r in result.leads] == ["loopster:p-1", "loopster:p-3", "loopster:p-4"]
    assert result.next_token == "c2" and result.next_page == 1 and result.total_available == 90
    sent = [json.loads(c.request.content) for c in route.calls]
    assert [b["cursor"] for b in sent] == ["c0", "c1"] and sent[0]["entity"] == "people"


@respx.mock
async def test_an_unknown_cursor_starts_over_and_the_end_is_remembered() -> None:
    respx.get(f"{BASE_URL}/v1/search/filters").respond(json=FILTERS)
    route = respx.post(f"{BASE_URL}/v1/search").mock(
        side_effect=[
            httpx.Response(400, json={"success": False, "error": "x", "code": "invalid_cursor"}),
            httpx.Response(200, json={"records": [record(1)], "nextCursor": None}),
        ]
    )
    result = await client().search(ClientProfile(), 10, cursor="stale")
    assert len(result.leads) == 1 and result.next_page is None and result.next_token is None
    assert json.loads(route.calls[1].request.content)["cursor"] is None


@respx.mock
async def test_find_work_email_runs_and_reads_the_item() -> None:
    start = respx.post(f"{BASE_URL}/v1/capabilities/{EMAIL_TEMPLATE}/runs").respond(
        202, json={"success": True, "runId": "r1", "status": "running"}
    )
    respx.get(f"{BASE_URL}/v1/runs/r1").mock(
        side_effect=[
            httpx.Response(200, json={"status": "running"}),
            httpx.Response(200, json={"status": "complete"}),
        ]
    )
    out = {"found": True, "email": "ana@acme.com", "domain_matches_current_company": True}
    respx.get(f"{BASE_URL}/v1/runs/r1/items").respond(
        json={"items": [{"status": "complete", "output": json.dumps(out)}]}
    )
    found = await client().find_work_email("https://www.linkedin.com/in/ana", "acme.com")
    assert found is not None and found.email == "ana@acme.com" and found.domain_matches
    assert json.loads(start.calls[0].request.content) == {
        "inputs": [
            {"linkedin_url": "https://www.linkedin.com/in/ana", "expected_domain": "acme.com"}
        ]
    }


@respx.mock
async def test_no_email_found_is_none() -> None:
    respx.post(f"{BASE_URL}/v1/capabilities/{EMAIL_TEMPLATE}/runs").respond(
        202, json={"runId": "r2"}
    )
    respx.get(f"{BASE_URL}/v1/runs/r2").respond(json={"status": "complete"})
    respx.get(f"{BASE_URL}/v1/runs/r2/items").respond(
        json={"items": [{"output": '{"found":false,"email":null}'}]}
    )
    assert await client().find_work_email("https://www.linkedin.com/in/x", None) is None


@respx.mock
async def test_a_bad_key_fails_the_check_but_a_role_refusal_is_not_a_bad_key() -> None:
    route = respx.get(f"{BASE_URL}/v1/me")
    route.respond(
        403, json={"success": False, "error": "Invalid API key", "code": "invalid_api_key"}
    )
    assert await client().check_credentials() is False
    route.respond(200, json={"success": True, "role": "editor"})
    assert await client().check_credentials() is True
    respx.post(f"{BASE_URL}/v1/capabilities/{EMAIL_TEMPLATE}/runs").respond(
        403,
        json={"success": False, "error": "This needs the editor role", "requiredRole": "editor"},
    )
    with pytest.raises(ProviderError) as err:
        await client().find_work_email("https://www.linkedin.com/in/x", None)
    assert type(err.value) is ProviderError and err.value.status_code == 403


def test_markets_split_by_location_and_global_is_one() -> None:
    assert markets(["UK", "USA"]) == [
        ("UK", countries(["UK"])),
        ("USA", ["United States"]),
    ]
    assert markets(["UK", "global"]) == [("all", [])] and markets([]) == [("all", [])]


def test_hiring_filters_use_job_country_codes_and_company_size() -> None:
    profile = ClientProfile(
        locations=["UK", "Germany"],
        company_size_min=50,
        company_size_max=500,
        hiring_leads_titles=["SDR"],
        hiring_leads_days=14,
    )
    assert hiring_filters(profile) == {
        "jobTitle": {"kind": "textList", "include": ["SDR"]},
        "postedWithinDays": 14,
        "hideStaffingAgencies": True,
        "employeeCount": {"kind": "numberRange", "min": 50, "max": 500},
        "jobCountry": {"kind": "multiSelect", "include": ["GB", "DE"]},
    }


@respx.mock
async def test_markets_take_turns_and_keep_their_own_cursor() -> None:
    respx.get(f"{BASE_URL}/v1/search/filters").respond(json=FILTERS)
    route = respx.post(f"{BASE_URL}/v1/search").mock(
        side_effect=[
            httpx.Response(200, json={"records": [record(1)], "nextCursor": "uk-1"}),
            httpx.Response(200, json={"records": [record(2)], "nextCursor": None}),
            httpx.Response(200, json={"records": [record(3)], "nextCursor": "uk-2"}),
        ]
    )
    profile = ClientProfile(locations=["UK", "USA"])
    first = await client().search_markets(profile, 2)
    assert [r.source_ref for r in first.leads] == ["loopster:p-1", "loopster:p-2"]
    bodies = [json.loads(c.request.content) for c in route.calls]
    assert bodies[0]["filters"]["country"]["include"][0] == "United Kingdom"
    assert bodies[1]["filters"]["country"]["include"] == ["United States"]
    state = json.loads(first.next_token or "")
    assert state == {"next": 1, "cursors": {"UK": "uk-1"}, "done": ["USA"]}

    # USA ran out: the next run asks only the UK, from its own cursor.
    second = await client().search_markets(profile, 1, state=first.next_token)
    assert len(second.leads) == 1
    last = json.loads(route.calls[2].request.content)
    assert last["cursor"] == "uk-1" and last["limit"] == 50


@respx.mock
async def test_search_hiring_finds_people_at_each_new_company() -> None:
    companies = {
        "records": [
            {
                "fields": {
                    "linkedinUrl": "https://www.linkedin.com/company/known",
                    "domain": "k.com",
                }
            },
            {
                "fields": {
                    "linkedinUrl": "https://www.linkedin.com/company/acme",
                    "domain": "acme.com",
                    "matchingJobs": 3,
                    "newestPostAt": "2026-12-20T10:00:00Z",
                    "employees": 180,
                }
            },
        ],
        "nextCursor": "co-2",
        "approximateTotal": 884,
    }
    people = {"records": [record(1), record(2), record(3)], "nextCursor": None}

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200, json=companies if body["entity"] == "companies_hiring" else people
        )

    route = respx.post(f"{BASE_URL}/v1/search").mock(side_effect=answer)
    profile = ClientProfile(titles=["CEO"], hiring_leads_titles=["SDR", "BDR"])
    result = await client().search_hiring(
        profile, 2, known_companies={"https://www.linkedin.com/company/known"}
    )
    assert [r.source_ref for r in result.leads] == ["hiring:p-1", "hiring:p-2"]
    lead = result.leads[0]
    assert lead.company_size == 180
    assert lead.signals == [
        {
            "kind": "hiring",
            "text": "Hiring: 3 open jobs for roles like SDR / BDR",
            "date": "2026-12-20",
            "url": None,
        }
    ]
    assert result.next_token == "co-2" and result.total_available == 884
    people_body = json.loads(route.calls[1].request.content)
    assert people_body["filters"]["specificCompanies"]["include"] == [
        "https://www.linkedin.com/company/acme"
    ]
    assert "companyIndustry" not in people_body["filters"]
    assert len(route.calls) == 2  # the known company was not searched
