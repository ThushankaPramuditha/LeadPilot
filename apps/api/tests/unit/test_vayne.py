"""Vayne adapter (cookieless Sales Navigator orders). No real calls (respx)."""

import json

import pytest
import respx

from app.providers.http import (
    ProviderError,
    ProviderHTTP,
    ProviderOutOfCredits,
)
from app.providers.sources.vayne import (
    BASE_URL,
    VayneClient,
    check_search_url,
    credits_for,
    leads_from_csv,
)

SEARCH = "https://www.linkedin.com/sales/search/people?query=(filters%3AList())"


async def _no_sleep(_: float) -> None:
    return None


def client() -> VayneClient:
    http = ProviderHTTP(
        "vayne", BASE_URL, {"Authorization": "Bearer vy-key"}, attempts=2, sleep=_no_sleep
    )
    return VayneClient("vy-key", http)


def test_only_a_people_search_url_is_accepted() -> None:
    assert check_search_url(SEARCH) is None
    assert check_search_url("https://linkedin.com/sales/search/people?query=x") is None
    assert "people search" in (check_search_url("https://www.linkedin.com/in/ana") or "")
    assert "people search" in (
        check_search_url("https://www.linkedin.com/sales/search/company?query=x") or ""
    )
    assert "saved search" in (check_search_url(SEARCH + "&savedSearchId=123") or "")


def test_credits_have_a_minimum() -> None:
    assert credits_for(10) == 50 and credits_for(100) == 200


def test_leads_from_csv_matches_columns_loosely() -> None:
    text = (
        "\ufefffirst name,Last_Name,Job Title,Company,LinkedIn URL,Location,Company Website\n"
        "Jane,Doe,Head of Growth,Acme,https://www.linkedin.com/in/jane-doe/,"
        '"London, England, United Kingdom",https://www.acme.example/\n'
        ",,No name,Acme,https://www.linkedin.com/in/nobody/,,\n"
        "John,Roe,CEO,Beta,,,\n"
    )
    [jane] = leads_from_csv(text)
    assert jane.source_ref == "vayne:jane-doe"
    assert (jane.first_name, jane.last_name, jane.title) == ("Jane", "Doe", "Head of Growth")
    assert jane.company_name == "Acme" and jane.company_domain == "acme.example"
    assert jane.linkedin_url == "https://www.linkedin.com/in/jane-doe/"
    assert jane.location == "London, England, United Kingdom"
    assert jane.email is None


@respx.mock
async def test_check_credentials() -> None:
    respx.get(f"{BASE_URL}/api/credits").respond(200, json={"credit_available": 100})
    assert await client().check_credentials()
    respx.get(f"{BASE_URL}/api/credits").respond(401, json={"error": "bad token"})
    assert not await client().check_credentials()


@respx.mock
async def test_create_and_get_an_order() -> None:
    route = respx.post(f"{BASE_URL}/api/shared_scraping_orders").respond(
        201, json={"order": {"id": "ss_1", "status": "queued", "scraped": 0}}
    )
    order = await client().create_order(SEARCH, "leadpilot-1", 100)
    assert json.loads(route.calls[0].request.content) == {
        "search_url": SEARCH,
        "customer_reference": "leadpilot-1",
        "limit": 100,
    }
    assert route.calls[0].request.headers["authorization"] == "Bearer vy-key"
    assert order.id == "ss_1" and not order.final

    respx.get(f"{BASE_URL}/api/shared_scraping_orders/ss_1").respond(
        200,
        json={
            "order": {
                "id": "ss_1",
                "status": "completed",
                "scraped": 40,
                "credits_charged": 80,
                "file_url": "https://files.example/x.csv",
            }
        },
    )
    done = await client().get_order("ss_1")
    assert done.final and done.scraped == 40 and done.credits_charged == 80
    assert done.file_url == "https://files.example/x.csv"


@respx.mock
async def test_refusals_say_why_without_rejecting_the_key() -> None:
    respx.post(f"{BASE_URL}/api/shared_scraping_orders").respond(402, json={"error": "credits"})
    with pytest.raises(ProviderOutOfCredits):
        await client().create_order(SEARCH, "r", 100)
    respx.post(f"{BASE_URL}/api/shared_scraping_orders").respond(403, json={"error": "no"})
    with pytest.raises(ProviderError) as info:
        await client().create_order(SEARCH, "r", 100)
    assert "cookieless access" in str(info.value)
    assert type(info.value) is ProviderError  # not a rejected key


@respx.mock
async def test_download_reads_the_csv() -> None:
    respx.get("https://files.example/x.csv").respond(
        200,
        content=b"first name,last name,linkedin url\nAna,Perez,https://www.linkedin.com/in/ana/\n",
    )
    [ana] = await client().download("https://files.example/x.csv")
    assert ana.first_name == "Ana" and ana.source_ref == "vayne:ana"
