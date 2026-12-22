"""Competitor finder: two calls, as the onboarding drafter does. Web research on the
market, then structuring the notes. Nothing is saved or verified here
(``services.competitors`` checks every LinkedIn page before using it)."""

from dataclasses import dataclass, field

from app.agents.competitors import prompts
from app.agents.competitors.schemas import CompetitorList, CompetitorSuggestion
from app.agents.llm import CostTracker, LLMClient, call_structured, call_web_research
from app.agents.llm.client import require_model


@dataclass(frozen=True)
class CompanyFacts:
    name: str
    website: str | None
    offer: str | None
    ideal_customer: str | None
    pain_points: list[str] = field(default_factory=list)
    industries: list[str] = field(default_factory=list)
    locations: list[str] = field(default_factory=list)


def _or_unknown(value: str | list[str] | None) -> str:
    if isinstance(value, list):
        value = ", ".join(v for v in value if v)
    return value.strip() if value and value.strip() else "not stated"


async def find_competitors(
    facts: CompanyFacts, *, costs: CostTracker, client: LLMClient | None = None
) -> list[CompetitorSuggestion]:
    # The client's research and structuring models (Settings), as for lead research.
    research = await call_web_research(
        require_model("model_research"),
        prompts.RESEARCH_PROMPT.format(
            name=facts.name,
            website=_or_unknown(facts.website),
            offer=_or_unknown(facts.offer),
            ideal_customer=_or_unknown(facts.ideal_customer),
            pain_points=_or_unknown(facts.pain_points),
            industries=_or_unknown(facts.industries),
            locations=_or_unknown(facts.locations),
        ),
        costs=costs,
        name="competitor_research",
        instructions=prompts.RESEARCH_INSTRUCTIONS,
        client=client,
    )
    result = await call_structured(
        require_model("model_structure"),
        prompts.STRUCTURE_PROMPT.format(
            name=facts.name, website=_or_unknown(facts.website), notes=research.text
        ),
        CompetitorList,
        "competitor_list",
        costs=costs,
        instructions=prompts.STRUCTURE_INSTRUCTIONS,
        client=client,
    )
    return result.competitors[:8]
