"""Research agent (RES-01–05, §8.2): lead + client → compact ``ResearchBrief``.

1. ``gather_notes``: at most one web research call per lead (MODEL_RESEARCH):
   - company not cached: one combined call (company, plus the person when the lead's
     score is at least PERSON_RESEARCH_MIN_SCORE); the company part is cached per
     domain (CompanyCache, RESEARCH_CACHE_TTL_DAYS);
   - company cached: a short person-only search, or no call for a low-score lead.
2. One ``call_structured`` (MODEL_STRUCTURE, a cheaper model) turns the notes into
   the brief. ``structure_request`` builds that request, so the Batch path can send
   the same one.
3. ``finish_brief``, in code: RES-05 (hooks and events whose ``source_url`` the
   searches did not return are dropped) and the size limits.

Pure function of its inputs plus the LLM client; the caller stores the result.
"""

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.agents.llm import (
    CostTracker,
    LLMClient,
    Source,
    WebResearchResult,
    call_structured,
    call_web_research,
    require_model,
    structured_params,
)
from app.agents.research import prompts
from app.agents.research.cache import CompanyCache, CompanyNotes
from app.agents.research.schemas import (
    EVENT_MAX_WORDS,
    HOOK_MAX_WORDS,
    MAX_EVENTS,
    MAX_HOOKS,
    MAX_PAINS,
    MAX_SIGNALS,
    PAIN_MAX_WORDS,
    REASON_MAX_WORDS,
    SIGNAL_MAX_WORDS,
    SUMMARY_MAX_WORDS,
    ClientBrief,
    LeadFacts,
    ResearchBrief,
)
from app.agents.text import clip_list, clip_words
from app.config import get_settings

_NONE = "(not known)"
_PERSON_HEADING = re.compile(r"^[\s#*_]*PERSON\b[\s:*_]*$", re.IGNORECASE | re.MULTILINE)


@dataclass
class ResearchNotes:
    company: CompanyNotes | None
    person: CompanyNotes | None
    company_cached: bool
    person_researched: bool
    web_calls: int

    @property
    def sources(self) -> list[Source]:
        both = [*(self.company.sources if self.company else [])]
        both += self.person.sources if self.person else []
        return list({s.url: s for s in both}.values())


@dataclass
class ResearchResult:
    brief: ResearchBrief
    sources: list[Source]
    models: dict[str, Any]
    company_cached: bool
    person_researched: bool = True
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


def compact(brief: ResearchBrief) -> ResearchBrief:
    """Apply the brief's size limits (§8.2), whatever the model wrote."""
    return brief.model_copy(
        update={
            "company_summary": clip_words(brief.company_summary, SUMMARY_MAX_WORDS),
            "recent_events": [
                e.model_copy(update={"fact": clip_words(e.fact, EVENT_MAX_WORDS)})
                for e in brief.recent_events[:MAX_EVENTS]
            ],
            "personalization_hooks": [
                h.model_copy(update={"hook": clip_words(h.hook, HOOK_MAX_WORDS)})
                for h in brief.personalization_hooks[:MAX_HOOKS]
            ],
            "likely_pain_points": clip_list(brief.likely_pain_points, MAX_PAINS, PAIN_MAX_WORDS),
            "tech_signals": clip_list(brief.tech_signals, MAX_SIGNALS, SIGNAL_MAX_WORDS),
            "icp_fit_reason": clip_words(brief.icp_fit_reason, REASON_MAX_WORDS),
        }
    )


def finish_brief(brief: ResearchBrief, sources: list[Source]) -> tuple[ResearchBrief, int]:
    """RES-05 source check, then the size limits."""
    kept, dropped = enforce_sources(brief, sources)
    return compact(kept), dropped


def wants_person_research(lead: LeadFacts) -> bool:
    """Person research only for leads scoring at least PERSON_RESEARCH_MIN_SCORE.
    An unscored lead gets it: there is nothing to say it is a weak fit."""
    return lead.icp_score is None or lead.icp_score >= get_settings().person_research_min_score


def _company_label(lead: LeadFacts) -> str | None:
    if lead.company_name and lead.company_domain:
        return f"{lead.company_name} ({lead.company_domain})"
    return lead.company_name or lead.company_domain


def problem_area(seller: ClientBrief) -> str:
    if seller.pain_points:
        return "; ".join(clip_list(seller.pain_points, 3, 12))
    return clip_words(seller.offer, 20) or _NONE


def split_notes(result: WebResearchResult, person: bool) -> tuple[CompanyNotes, CompanyNotes, bool]:
    """Company and person parts of one combined search, by the PERSON heading; each
    source goes with the part where it is first cited. ``split`` is False when the
    model left out the heading: then nothing can be cached safely."""
    match = _PERSON_HEADING.search(result.text) if person else None
    at = match.start() if match else len(result.text)
    company_sources = [s for s in result.sources if result.cited_at.get(s.url, 0) < at]
    person_sources = [s for s in result.sources if result.cited_at.get(s.url, 0) >= at]
    company = CompanyNotes(notes=result.text[:at].strip(), sources=company_sources)
    person_notes = CompanyNotes(notes=result.text[at:].strip(), sources=person_sources)
    return company, person_notes, (match is not None) or not person


async def gather_notes(
    lead: LeadFacts,
    seller: ClientBrief,
    *,
    costs: CostTracker,
    cache: CompanyCache,
    client: LLMClient | None = None,
) -> ResearchNotes:
    """At most one web research call (see the module docstring)."""
    settings = get_settings()
    person = wants_person_research(lead)
    company_label = _company_label(lead)

    cached = await cache.get(lead.company_domain) if lead.company_domain else None
    if cached is not None or company_label is None:
        if not person:
            return ResearchNotes(cached, None, cached is not None, False, 0)
        found = await call_web_research(
            require_model("model_research"),
            prompts.PERSON_PROMPT.format(
                full_name=lead.full_name,
                title=lead.title or _NONE,
                company_name=company_label or _NONE,
            ),
            costs=costs,
            name="research_person",
            instructions=prompts.RESEARCH_INSTRUCTIONS,
            search_context_size=settings.research_search_context,
            client=client,
        )
        notes = CompanyNotes(notes=found.text, sources=found.sources)
        return ResearchNotes(cached, notes, cached is not None, True, 1)

    found = await call_web_research(
        require_model("model_research"),
        prompts.RESEARCH_PROMPT.format(
            company_name=lead.company_name or lead.company_domain or _NONE,
            company_domain=lead.company_domain or "domain not known",
            full_name=lead.full_name,
            title=lead.title or _NONE,
            include_person="yes" if person else "no",
            client_problem_area=problem_area(seller),
        ),
        costs=costs,
        name="research_web",
        instructions=prompts.RESEARCH_INSTRUCTIONS,
        search_context_size=settings.research_search_context,
        client=client,
    )
    company, person_notes, split = split_notes(found, person)
    if split and lead.company_domain and company.notes:
        await cache.put(lead.company_domain, company)
    if not split:  # keep everything together for the brief; nothing cached
        company = CompanyNotes(notes=found.text, sources=found.sources)
        person_notes = CompanyNotes(notes="", sources=[])
    return ResearchNotes(company, person_notes if person else None, False, person, 1)


def structure_prompt(lead: LeadFacts, seller: ClientBrief, notes: ResearchNotes) -> str:
    parts = [n.notes for n in (notes.company, notes.person) if n and n.notes]
    return prompts.STRUCTURE_PROMPT.format(
        client_name=seller.name,
        offer=clip_words(seller.offer, 40) or _NONE,
        ideal_customer=clip_words(seller.ideal_customer, 30) or _NONE,
        pain_points="; ".join(clip_list(seller.pain_points, 3, 15)) or _NONE,
        full_name=lead.full_name,
        title=lead.title or _NONE,
        company=_company_label(lead) or _NONE,
        notes="\n\n".join(parts) or "(nothing found)",
        sources="\n".join(f"- {s.url}" for s in notes.sources) or "(none)",
    )


def structure_request(
    lead: LeadFacts, seller: ClientBrief, notes: ResearchNotes
) -> tuple[str, dict[str, Any]]:
    """(model, request params) of the structuring call, for live or Batch use."""
    return require_model("model_structure"), structured_params(
        structure_prompt(lead, seller, notes),
        ResearchBrief,
        "research_brief",
        instructions=prompts.STRUCTURE_INSTRUCTIONS,
    )


def models_used(notes: ResearchNotes) -> dict[str, Any]:
    """The models this lead's research used (the client's choices, else .env)."""
    return {
        "research": require_model("model_research") if notes.web_calls else None,
        "structure": require_model("model_structure"),
        "person_researched": notes.person_researched,
    }


async def research_lead(
    lead: LeadFacts,
    seller: ClientBrief,
    *,
    costs: CostTracker,
    cache: CompanyCache,
    client: LLMClient | None = None,
) -> ResearchResult:
    notes = await gather_notes(lead, seller, costs=costs, cache=cache, client=client)
    brief = await call_structured(
        require_model("model_structure"),
        structure_prompt(lead, seller, notes),
        ResearchBrief,
        "research_brief",
        costs=costs,
        instructions=prompts.STRUCTURE_INSTRUCTIONS,
        client=client,
    )
    brief, dropped = finish_brief(brief, notes.sources)
    return ResearchResult(
        brief=brief,
        sources=notes.sources,
        models=models_used(notes),
        company_cached=notes.company_cached,
        person_researched=notes.person_researched,
        dropped_unsourced=dropped,
    )
