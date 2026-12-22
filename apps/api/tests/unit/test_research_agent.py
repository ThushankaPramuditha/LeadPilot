"""Research agent (§8.2): source enforcement (RES-05), caching (RES-03), call shape."""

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
from app.agents.research.schemas import (
    EVENT_MAX_WORDS,
    HOOK_MAX_WORDS,
    MAX_EVENTS,
    MAX_HOOKS,
    MAX_PAINS,
    PAIN_MAX_WORDS,
    REASON_MAX_WORDS,
    SUMMARY_MAX_WORDS,
)
from app.agents.text import word_count
from app.config import get_settings
from app.models.enums import CostKind
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.research import brief_payload, sectioned_web_body, web_body

COMPANY_URLS = ["https://news.example.com/northwind-series-b?utm_source=openai"]
PERSON_URLS = ["https://www.linkedin.com/in/ana-perez-123"]

LEAD = LeadFacts(
    full_name="Ana Perez",
    title="VP of Sales",
    company_name="Northwind",
    company_domain="northwind.example",
    linkedin_url="https://www.linkedin.com/in/ana-perez-123",
    icp_score=85,
)
LOW_SCORE = LEAD.model_copy(update={"icp_score": 50})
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


def cached(notes: str = "Northwind raised a Series B.") -> MemoryCompanyCache:
    return MemoryCompanyCache(
        {"northwind.example": CompanyNotes(notes, [Source(url=COMPANY_URLS[0], title="B")])}
    )


def searches(fake: FakeOpenAI) -> list[dict]:
    return [r for r in fake.requests if "tools" in r]


async def test_one_web_search_for_company_and_person_then_structures() -> None:
    fake = (
        FakeOpenAI()
        .reply(
            sectioned_web_body(
                "Northwind raised a Series B.", COMPANY_URLS, "Ana leads sales.", PERSON_URLS
            )
        )
        .reply(structured_response(brief_payload()))
    )
    cache = MemoryCompanyCache()
    costs = MemoryCostTracker()

    result = await research_lead(LEAD, SELLER, costs=costs, cache=cache, client=fake.client)

    assert fake.pending == 0 and len(fake.requests) == 2
    search, structure = fake.requests
    settings = get_settings()
    assert search["model"] == settings.model_research
    assert search["tools"] == [{"type": "web_search", "search_context_size": "low"}]
    assert "Include person research: yes" in search["input"]
    assert "Professional information only" not in search["instructions"]  # in the prompt now
    assert "professional information only" in search["input"]  # CMP-02
    assert structure["model"] == settings.model_structure
    assert "text" in structure and "tools" not in structure  # never search + strict JSON
    for url in [*COMPANY_URLS, *PERSON_URLS]:
        assert f"- {url}" in structure["input"]

    assert {s.url for s in result.sources} == {*COMPANY_URLS, *PERSON_URLS}
    assert result.person_researched and not result.company_cached
    # Only the company part is cached, with the company's sources only.
    stored = cache.items["northwind.example"]
    assert "Series B" in stored.notes and "Ana" not in stored.notes
    assert [s.url for s in stored.sources] == COMPANY_URLS


async def test_cached_company_runs_a_short_person_only_search() -> None:
    fake = (
        FakeOpenAI()
        .reply(web_body("PERSON\nAna leads sales at Northwind.", PERSON_URLS))
        .reply(structured_response(brief_payload()))
    )
    result = await research_lead(
        LEAD, SELLER, costs=MemoryCostTracker(), cache=cached(), client=fake.client
    )
    assert len(searches(fake)) == 1 and len(fake.requests) == 2
    assert "Person: Ana Perez" in fake.requests[0]["input"]
    assert "Include person research" not in fake.requests[0]["input"]  # the short prompt
    assert result.company_cached and result.person_researched
    assert [h.source_url for h in result.brief.personalization_hooks] == [COMPANY_URLS[0]]


async def test_low_score_lead_gets_no_person_research() -> None:
    fake = (
        FakeOpenAI()
        .reply(sectioned_web_body("Northwind raised a Series B.", COMPANY_URLS))
        .reply(structured_response(brief_payload()))
    )
    cache = MemoryCompanyCache()
    result = await research_lead(
        LOW_SCORE, SELLER, costs=MemoryCostTracker(), cache=cache, client=fake.client
    )
    assert len(searches(fake)) == 1
    assert "Include person research: no" in fake.requests[0]["input"]
    assert not result.person_researched and "northwind.example" in cache.items


async def test_low_score_lead_with_cached_company_makes_no_search() -> None:
    fake = FakeOpenAI().reply(structured_response(brief_payload()))
    result = await research_lead(
        LOW_SCORE, SELLER, costs=MemoryCostTracker(), cache=cached(), client=fake.client
    )
    assert searches(fake) == [] and len(fake.requests) == 1
    assert result.models["research"] is None and result.company_cached


async def test_lead_without_company_only_researches_the_person() -> None:
    fake = (
        FakeOpenAI()
        .reply(web_body("PERSON\nAna is a sales leader.", PERSON_URLS))
        .reply(structured_response(brief_payload(personalization_hooks=[], recent_events=[])))
    )
    lead = LeadFacts(full_name="Ana Perez", title="VP of Sales", icp_score=90)
    result = await research_lead(
        lead, SELLER, costs=MemoryCostTracker(), cache=MemoryCompanyCache(), client=fake.client
    )
    assert len(searches(fake)) == 1 and not result.company_cached
    assert "Ana is a sales leader." in fake.requests[-1]["input"]


async def test_notes_without_the_person_heading_are_not_cached() -> None:
    # The model ignored the format: company and person facts can't be told apart.
    fake = (
        FakeOpenAI()
        .reply(web_body("Northwind raised a Series B. Ana leads sales.", COMPANY_URLS))
        .reply(structured_response(brief_payload()))
    )
    cache = MemoryCompanyCache()
    result = await research_lead(
        LEAD, SELLER, costs=MemoryCostTracker(), cache=cache, client=fake.client
    )
    assert cache.items == {} and {s.url for s in result.sources} == set(COMPANY_URLS)


async def test_brief_respects_the_size_limits() -> None:
    url = COMPANY_URLS[0]
    long = " ".join(["word"] * 60)
    payload = brief_payload(
        company_summary=long,
        recent_events=[{"fact": long, "date": "", "source_url": url}] * 5,
        personalization_hooks=[{"hook": long, "source_url": url, "confidence": "high"}] * 5,
        likely_pain_points=[long] * 5,
        icp_fit_reason=long,
    )
    fake = FakeOpenAI().reply(structured_response(payload))
    result = await research_lead(
        LOW_SCORE, SELLER, costs=MemoryCostTracker(), cache=cached(), client=fake.client
    )
    brief = result.brief
    assert word_count(brief.company_summary) == SUMMARY_MAX_WORDS
    assert len(brief.recent_events) == MAX_EVENTS
    assert all(word_count(e.fact) <= EVENT_MAX_WORDS for e in brief.recent_events)
    assert len(brief.personalization_hooks) == MAX_HOOKS
    assert all(word_count(h.hook) <= HOOK_MAX_WORDS for h in brief.personalization_hooks)
    assert len(brief.likely_pain_points) == MAX_PAINS
    assert all(word_count(p) <= PAIN_MAX_WORDS for p in brief.likely_pain_points)
    assert word_count(brief.icp_fit_reason) == REASON_MAX_WORDS


async def test_every_call_records_tokens_cached_tokens_and_searches() -> None:
    fake = (
        FakeOpenAI()
        .reply(sectioned_web_body("Northwind news.", COMPANY_URLS, "Ana.", PERSON_URLS))
        .reply(structured_response(brief_payload()))
    )
    costs = MemoryCostTracker()
    await research_lead(LEAD, SELLER, costs=costs, cache=MemoryCompanyCache(), client=fake.client)
    tokens = [e for e in costs.entries if e.kind == CostKind.LLM_TOKENS]
    assert [e.call for e in tokens] == ["research_web", "research_brief"]
    assert tokens[1].cached_tokens == 200 and tokens[1].input_tokens == 1200
    web = [e for e in costs.entries if e.kind == CostKind.WEB_SEARCH]
    assert [(e.call, e.quantity) for e in web] == [("research_web", 2)]


def test_stored_briefs_with_old_fields_still_load() -> None:
    old = brief_payload() | {
        "what_they_sell": "Inventory SaaS",
        "hiring_signals": ["SDRs"],
        "person_context": {"role_focus": "Sales", "public_activity": []},
    }
    assert ResearchBrief.model_validate(old).company_summary
