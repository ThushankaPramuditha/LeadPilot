"""Research agent (§8.2): source enforcement (RES-05), caching (RES-03), call shape."""

import json

from app.agents.llm import MemoryCostTracker, Source
from app.agents.research import (
    ClientBrief,
    CompanyNotes,
    LeadFacts,
    MemoryCompanyCache,
    ResearchBrief,
    enforce_sources,
    research_lead,
    url_key,
)
from app.config import get_settings
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.research import brief_payload, web_body

COMPANY_URLS = ["https://news.example.com/northwind-series-b?utm_source=openai"]
PERSON_URLS = ["https://www.linkedin.com/in/ana-perez-123"]

LEAD = LeadFacts(
    full_name="Ana Perez",
    title="VP of Sales",
    company_name="Northwind",
    company_domain="northwind.example",
    linkedin_url="https://www.linkedin.com/in/ana-perez-123",
)
SELLER = ClientBrief(
    name="Acme", offer="Outbound pipeline for SaaS", ideal_customer="SaaS sales leaders"
)


def test_url_key_ignores_tracking_case_and_trailing_slash() -> None:
    a = "https://WWW.News.example.com/story/?utm_source=openai&id=7#top"
    assert url_key(a) == url_key("https://news.example.com/story?id=7")
    assert url_key(a) != url_key("https://news.example.com/story?id=8")


def test_enforce_sources_drops_unsourced_and_uses_exact_urls() -> None:
    brief = ResearchBrief.model_validate(brief_payload(icp_fit_score=140))
    sources = [Source(url=COMPANY_URLS[0], title="Series B")]

    kept, dropped = enforce_sources(brief, sources)

    assert dropped == 2  # one invented event, one hook without a URL
    assert [h.hook for h in kept.personalization_hooks] == ["Congrats on the Series B"]
    assert kept.personalization_hooks[0].source_url == COMPANY_URLS[0]
    assert [e.fact for e in kept.recent_events] == ["Raised a Series B"]
    assert kept.icp_fit_score == 100


async def test_research_runs_company_and_person_then_structures() -> None:
    fake = (
        FakeOpenAI()
        .reply(web_body("Northwind raised a Series B.", COMPANY_URLS))
        .reply(web_body("Ana leads sales at Northwind.", PERSON_URLS))
        .reply(structured_response(brief_payload()))
    )
    cache = MemoryCompanyCache()
    costs = MemoryCostTracker()

    result = await research_lead(LEAD, SELLER, costs=costs, cache=cache, client=fake.client)

    assert fake.pending == 0 and len(fake.requests) == 3
    assert {r["model"] for r in fake.requests} == {get_settings().model_research}
    search_requests, structure = fake.requests[:2], fake.requests[2]
    assert all(r["tools"] == [{"type": "web_search"}] for r in search_requests)
    instructions = " ".join(r["instructions"] for r in search_requests)
    assert "Professional information only" in instructions  # CMP-02
    assert "text" in structure and "tools" not in structure  # never search + strict JSON
    for url in [*COMPANY_URLS, *PERSON_URLS]:
        assert f"- {url}" in json.dumps(structure["input"])

    assert {s.url for s in result.sources} == {*COMPANY_URLS, *PERSON_URLS}
    assert result.dropped_unsourced == 2 and not result.company_cached
    assert "northwind.example" in cache.items
    assert costs.entries  # every call recorded


async def test_cached_company_skips_company_search() -> None:
    cache = MemoryCompanyCache(
        {
            "northwind.example": CompanyNotes(
                "Northwind raised a Series B.", [Source(url=COMPANY_URLS[0], title="B")]
            )
        }
    )
    fake = (
        FakeOpenAI()
        .reply(web_body("Ana leads sales at Northwind.", PERSON_URLS))
        .reply(structured_response(brief_payload()))
    )
    result = await research_lead(
        LEAD, SELLER, costs=MemoryCostTracker(), cache=cache, client=fake.client
    )
    assert len(fake.requests) == 2 and result.company_cached
    assert [h.source_url for h in result.brief.personalization_hooks] == [COMPANY_URLS[0]]


async def test_lead_without_company_only_researches_the_person() -> None:
    fake = (
        FakeOpenAI()
        .reply(web_body("Ana is a sales leader.", PERSON_URLS))
        .reply(structured_response(brief_payload(personalization_hooks=[], recent_events=[])))
    )
    lead = LeadFacts(full_name="Ana Perez", title="VP of Sales")
    result = await research_lead(
        lead, SELLER, costs=MemoryCostTracker(), cache=MemoryCompanyCache(), client=fake.client
    )
    assert len(fake.requests) == 2 and not result.company_cached
    prompt = json.dumps(fake.requests[-1])
    assert "no company to research" in prompt
