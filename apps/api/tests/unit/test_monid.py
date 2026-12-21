"""Monid adapter and the company signals built from it. No real calls (respx)."""

import json
from datetime import UTC, datetime
from decimal import Decimal

import pytest
import respx

from app.providers.enrichment.monid import (
    BASE_URL,
    CompanyPost,
    FundingRound,
    MonidClient,
    company_slug,
    parse_email,
    parse_funding_rounds,
    parse_jobs,
    parse_posts,
    same_company,
)
from app.providers.http import ProviderError, ProviderHTTP, ProviderOutOfCredits
from app.services.company_signals import funding_signal, hiring_signal, merged, post_signal

NOW = datetime(2026, 12, 21, tzinfo=UTC)


async def _no_sleep(_: float) -> None:
    return None


def client() -> MonidClient:
    http = ProviderHTTP(
        "monid", BASE_URL, {"Authorization": "Bearer mo-key"}, attempts=2, sleep=_no_sleep
    )
    return MonidClient("mo-key", http, sleep=_no_sleep)


FUNDING_OUTPUT = {
    "data": {
        "fundingRounds": [
            {
                "name": "Seed - Northwind",
                "stage": "Seed",
                "amountUsd": 2_000_000,
                "announcedUtc": int(datetime(2023, 3, 1, tzinfo=UTC).timestamp()),
            },
            {
                "name": "Series B - Northwind",
                "stage": "Series B",
                "amountUsd": 12_500_000,
                "announcedUtc": int(datetime(2026, 9, 14, tzinfo=UTC).timestamp()),
                "leadCompanyInvestors": ["Index Ventures"],
                "leadPersonInvestors": [],
            },
        ],
        "totalResults": 2,
    }
}


@respx.mock
async def test_check_credentials_reads_the_free_balance() -> None:
    route = respx.get(f"{BASE_URL}/v1/wallet/balance").respond(
        200, json={"balance": {"value": 8.7, "currency": "USD"}}
    )
    assert await client().check_credentials() is True
    assert route.calls[0].request.headers["authorization"] == "Bearer mo-key"

    respx.get(f"{BASE_URL}/v1/wallet/balance").respond(401, json={"code": 401})
    assert await client().check_credentials() is False


@respx.mock
async def test_quick_run_returns_output_and_the_charged_cost() -> None:
    route = respx.post(f"{BASE_URL}/v1/run").respond(
        200,
        json={
            "status": "COMPLETED",
            "output": FUNDING_OUTPUT,
            "providerResponse": {"httpStatus": 200},
            "cost": {"value": 0.012, "currency": "USD"},
        },
    )
    rounds, cost = await client().funding_rounds("northwind.example")
    sent = json.loads(route.calls[0].request.content)
    assert sent == {
        "provider": "anyapi",
        "endpoint": "/company_enrichment.aviato_funding_rounds",
        "input": {"body": {"domain": "northwind.example"}},
    }
    assert cost == Decimal("0.012")
    assert [r.stage for r in rounds] == ["Seed", "Series B"]


@respx.mock
async def test_slow_run_is_polled_until_completed() -> None:
    respx.post(f"{BASE_URL}/v1/run").respond(202, json={"runId": "r1", "status": "RUNNING"})
    poll = respx.get(f"{BASE_URL}/v1/runs/r1").mock(
        side_effect=[
            respx.MockResponse(200, json={"runId": "r1", "status": "RUNNING"}),
            respx.MockResponse(
                200,
                json={
                    "runId": "r1",
                    "status": "COMPLETED",
                    "providerResponse": {"httpStatus": 200},
                    "output": {"posts": [{"text": "We are hiring!", "url": "https://x/p/1"}]},
                },
            ),
        ]
    )
    posts, cost = await client().company_posts("northwind")
    assert poll.call_count == 2
    assert posts[0].text == "We are hiring!"
    assert cost == Decimal("0.00015")  # no cost in the answer: the list price


@respx.mock
async def test_provider_error_and_empty_balance() -> None:
    respx.post(f"{BASE_URL}/v1/run").respond(
        200, json={"status": "COMPLETED", "providerResponse": {"httpStatus": 404}}
    )
    with pytest.raises(ProviderError) as info:
        await client().funding_rounds("nobody.example")
    assert info.value.status_code == 404

    respx.post(f"{BASE_URL}/v1/run").respond(402, json={"message": "insufficient balance"})
    with pytest.raises(ProviderOutOfCredits):
        await client().funding_rounds("northwind.example")


def test_company_slug() -> None:
    assert company_slug("https://www.linkedin.com/company/northwind-inc") == "northwind-inc"
    assert company_slug("http://linkedin.com/company/acme/about/") == "acme"
    assert company_slug("https://www.linkedin.com/in/ana") is None
    assert company_slug(None) is None


def test_funding_signal_uses_the_latest_round_with_amount_and_lead() -> None:
    signal = funding_signal(parse_funding_rounds(FUNDING_OUTPUT), NOW)
    assert signal == {
        "kind": "funding",
        "text": "Raised $12.5M Series B, led by Index Ventures",
        "date": "2026-09-14",
        "url": None,
    }


def test_funding_signal_skips_old_or_undated_rounds() -> None:
    old = FundingRound("Seed", "Seed", 1e6, datetime(2024, 1, 1, tzinfo=UTC), [])
    undated = FundingRound("Series A", "Series A", 5e6, None, [])
    assert funding_signal([old, undated], NOW) is None


def test_post_signal_takes_the_latest_recent_post_shortened() -> None:
    posts = parse_posts(
        {
            "data": {
                "posts": [
                    {"text": "Old news", "published_at": "2026-01-02T10:00:00Z"},
                    {
                        "text": "We just opened   our London office. " + "More soon. " * 30,
                        "url": "https://www.linkedin.com/feed/update/1",
                        "published_at": "2026-12-10T09:00:00Z",
                    },
                ]
            }
        }
    )
    signal = post_signal(posts, NOW)
    assert signal is not None
    assert signal["kind"] == "post" and signal["date"] == "2026-12-10"
    assert signal["text"].startswith("LinkedIn post: “We just opened our London office.")
    assert signal["text"].endswith("…”") and len(signal["text"]) < 190
    assert post_signal([CompanyPost("no date", None, None)], NOW) is None


def test_merged_replaces_a_plain_funding_signal() -> None:
    plain = {"kind": "funding", "text": "Raised new funding", "date": None, "url": None}
    hiring = {"kind": "hiring", "text": "Hiring: SDR", "date": None, "url": None}
    rich = {"kind": "funding", "text": "Raised $12.5M Series B", "date": "2026-09-14", "url": None}
    assert merged([plain, hiring], [rich]) == [hiring, rich]
    assert merged(None, [rich]) == [rich]


def test_parse_jobs_and_hiring_signal_prefers_wanted_roles() -> None:
    jobs = parse_jobs(
        {
            "data": {
                "jobs": [
                    {"title": "Backend Engineer", "date": "2026-12-15", "url": "https://j/1"},
                    {"title": "Senior  Recruiter", "date": "2026-12-01", "url": "https://j/2"},
                    {"title": "Recruiter (old)", "date": "2026-06-01"},
                ],
            }
        }
    )
    assert jobs.total == 3 and len(jobs.posts) == 3
    wanted = hiring_signal(jobs, ["recruiter"], NOW)
    assert wanted == {
        "kind": "hiring",
        "text": "Hiring: Senior Recruiter (3+ open roles)",
        "date": "2026-12-01",
        "url": "https://j/2",
    }
    assert hiring_signal(jobs, [], NOW)["text"].startswith("Hiring: Backend Engineer")  # type: ignore[index]
    assert hiring_signal(jobs, ["designer"], NOW) is None


def test_same_company_ignores_legal_suffixes_but_not_namesakes() -> None:
    assert same_company("Trafilea Tech Inc.", "Trafilea Tech")
    assert same_company("Youngevity International, Inc. (YGYI)", "Youngevity International")
    assert same_company("LLENTAB Poland Sp. z o.o.", "LLENTAB Poland")
    assert same_company("Trafilea", "trafilea group")
    assert not same_company("Lev", "Levi Strauss & Co.")
    assert not same_company("Wild", "Wild Fork Foods")  # too short to match by prefix
    assert not same_company(None, "Acme")


@respx.mock
async def test_company_jobs_filters_by_employer_in_one_country() -> None:
    def job(title: str, name: str, website: str, **extra: object) -> dict[str, object]:
        return {
            "title": title,
            "linkedinUrl": f"https://www.linkedin.com/jobs/view/{len(title)}/",
            "postedDate": "2026-12-10T09:00:00.000Z",
            "company": {"name": name, "website": website},
            **extra,
        }

    route = respx.post(f"{BASE_URL}/v1/run").respond(
        200,
        json={
            "status": "COMPLETED",
            "providerResponse": {"httpStatus": 200},
            "cost": {"value": 0.004},
            "output": [
                job("Account Manager", "Trafilea", "https://www.trafilea.com/"),
                job("Store Lead", "Trafilea Tech", "https://trafilea.com"),
                job("Closed role", "Trafilea", "https://trafilea.com", closedAt="2026-12-01"),
                job("Driver", "Other Corp", "https://other.example"),
            ],
        },
    )
    jobs, cost = await client().company_jobs(
        "Trafilea",
        "United Kingdom",
        company_url="https://www.linkedin.com/company/trafilea",
        domain="trafilea.com",
    )
    assert json.loads(route.calls[0].request.content)["input"] == {
        "body": {
            "searchQueries": ["Trafilea"],
            "locations": ["United Kingdom"],
            "company": ["https://www.linkedin.com/company/trafilea"],
            "maxItems": 5,
        }
    }
    assert [j.title for j in jobs.posts] == ["Account Manager", "Store Lead"]
    assert jobs.total == 2 and cost == Decimal("0.004")
    assert jobs.posts[0].posted is not None and jobs.posts[0].url


def test_parse_email_takes_only_the_verified_address() -> None:
    assert parse_email({"valid_email": "jo@acme.com", "email_status": "valid"}) == "jo@acme.com"
    assert parse_email({"email": "guess@acme.com", "email_status": "not_found"}) is None
    assert parse_email({"data": {"valid_email": "x@y.com"}}) == "x@y.com"


@respx.mock
async def test_find_email_by_name_and_domain_else_linkedin() -> None:
    route = respx.post(f"{BASE_URL}/v1/run").respond(
        200,
        json={
            "status": "COMPLETED",
            "providerResponse": {"httpStatus": 200},
            "output": {"valid_email": "ana@northwind.example"},
        },
    )
    email, cost = await client().find_email(
        first_name="Ana", last_name="Perez", domain="northwind.example", linkedin_url="li"
    )
    assert email == "ana@northwind.example" and cost == Decimal("0.0195")
    assert json.loads(route.calls[0].request.content)["input"] == {
        "body": {"first_name": "Ana", "last_name": "Perez", "domain": "northwind.example"}
    }
    await client().find_email(first_name="Ana", last_name=None, domain=None, linkedin_url="li")
    assert json.loads(route.calls[1].request.content)["input"] == {"body": {"linkedin_url": "li"}}

    route.respond(200, json={"status": "COMPLETED", "output": {"email_status": "not_found"}})
    assert await client().find_email(
        first_name="A", last_name="B", domain="c.com", linkedin_url=None
    ) == (None, Decimal(0))
