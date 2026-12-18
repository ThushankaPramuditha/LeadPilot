"""Research agent (RES-01–05, §8.2): lead + client → ``ResearchBrief``.

1. Company research (cached per domain, ``CompanyCache``) and person research run in
   parallel, each a ``call_web_research``.
2. One ``call_structured`` turns both sets of notes into the brief.
3. RES-05 in code: hooks and events whose ``source_url`` is not one of the URLs the
   searches returned are dropped, whatever the model wrote.

Pure function of its inputs plus the LLM client; the caller stores the result.
"""

import asyncio
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.agents.llm import (
    CostTracker,
    LLMClient,
    Source,
    call_structured,
    call_web_research,
)
from app.agents.research import prompts
from app.agents.research.cache import CompanyCache, CompanyNotes
from app.agents.research.schemas import ClientBrief, LeadFacts, ResearchBrief
from app.config import get_settings

_NONE = "(not known)"


@dataclass
class ResearchResult:
    brief: ResearchBrief
    sources: list[Source]
    models: dict[str, str]
    company_cached: bool
    dropped_unsourced: int = 0  # hooks/events removed for citing unknown URLs


def url_key(url: str) -> str:
    """Comparable form of a URL: lowercase host, no fragment, no tracking params
    (search citations carry ``utm_source=openai``), no trailing slash."""
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    path = parts.path.rstrip("/")
    host = (parts.hostname or "").removeprefix("www.")
    return urlunsplit((parts.scheme.lower() or "https", host, path, urlencode(query), ""))


def enforce_sources(brief: ResearchBrief, sources: list[Source]) -> tuple[ResearchBrief, int]:
    """Keep only hooks and events backed by a returned source; cite its exact URL."""
    known = {url_key(s.url): s.url for s in sources}

    hooks = []
    for hook in brief.personalization_hooks:
        url = known.get(url_key(hook.source_url)) if hook.source_url else None
        if url:
            hooks.append(hook.model_copy(update={"source_url": url}))
    events = []
    for event in brief.recent_events:
        url = known.get(url_key(event.source_url)) if event.source_url else None
        if url:
            events.append(event.model_copy(update={"source_url": url}))
    flags = [
        f.model_copy(update={"source_url": known.get(url_key(f.source_url), "")})
        for f in brief.do_not_contact_flags
    ]
    dropped = (len(brief.personalization_hooks) - len(hooks)) + (
        len(brief.recent_events) - len(events)
    )
    score = min(max(brief.icp_fit_score, 0), 100)
    return (
        brief.model_copy(
            update={
                "personalization_hooks": hooks,
                "recent_events": events,
                "do_not_contact_flags": flags,
                "icp_fit_score": score,
            }
        ),
        dropped,
    )


def _company_label(lead: LeadFacts) -> str | None:
    if lead.company_name and lead.company_domain:
        return f"{lead.company_name} ({lead.company_domain})"
    return lead.company_name or lead.company_domain


async def _company_notes(
    lead: LeadFacts, model: str, costs: CostTracker, cache: CompanyCache, client: LLMClient | None
) -> tuple[CompanyNotes | None, bool]:
    company = _company_label(lead)
    if company is None:
        return None, False
    if lead.company_domain and (cached := await cache.get(lead.company_domain)) is not None:
        return cached, True
    research = await call_web_research(
        model,
        prompts.COMPANY_PROMPT.format(company=company),
        costs=costs,
        name="research_company",
        instructions=prompts.COMPANY_INSTRUCTIONS,
        client=client,
    )
    notes = CompanyNotes(notes=research.text, sources=research.sources)
    if lead.company_domain:
        await cache.put(lead.company_domain, notes)
    return notes, False


async def _person_notes(
    lead: LeadFacts, model: str, costs: CostTracker, client: LLMClient | None
) -> CompanyNotes:
    research = await call_web_research(
        model,
        prompts.PERSON_PROMPT.format(
            full_name=lead.full_name,
            title=lead.title or _NONE,
            company=_company_label(lead) or _NONE,
            linkedin_url=lead.linkedin_url or _NONE,
            location=lead.location or _NONE,
        ),
        costs=costs,
        name="research_person",
        instructions=prompts.PERSON_INSTRUCTIONS,
        client=client,
    )
    return CompanyNotes(notes=research.text, sources=research.sources)


async def research_lead(
    lead: LeadFacts,
    client_brief: ClientBrief,
    *,
    costs: CostTracker,
    cache: CompanyCache,
    client: LLMClient | None = None,
) -> ResearchResult:
    model = get_settings().model_research
    (company, cached), person = await asyncio.gather(
        _company_notes(lead, model, costs, cache, client),
        _person_notes(lead, model, costs, client),
    )
    sources = list(
        {s.url: s for s in [*(company.sources if company else []), *person.sources]}.values()
    )

    brief = await call_structured(
        model,
        prompts.STRUCTURE_PROMPT.format(
            client_name=client_brief.name,
            offer=client_brief.offer,
            ideal_customer=client_brief.ideal_customer or _NONE,
            pain_points="; ".join(client_brief.pain_points) or _NONE,
            full_name=lead.full_name,
            title=lead.title or _NONE,
            company=_company_label(lead) or _NONE,
            company_notes=company.notes if company else "(no company to research)",
            person_notes=person.notes,
            sources="\n".join(f"- {s.url}" for s in sources) or "(none)",
        ),
        ResearchBrief,
        "research_brief",
        costs=costs,
        instructions=prompts.STRUCTURE_INSTRUCTIONS,
        client=client,
    )
    brief, dropped = enforce_sources(brief, sources)
    return ResearchResult(
        brief=brief,
        sources=sources,
        models={"research": model, "structure": model},
        company_cached=cached,
        dropped_unsourced=dropped,
    )
