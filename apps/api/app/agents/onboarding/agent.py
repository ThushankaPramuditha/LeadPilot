"""Onboarding drafter (ONB-02, §8.1): website URL -> ``OnboardingDraft``.

Two calls, never combined: web research on the site, then structuring the notes.
The draft is returned for a client admin to edit; nothing is saved here.
"""

from dataclasses import dataclass

from app.agents.llm import CostTracker, LLMClient, Source, call_structured, call_web_research
from app.agents.onboarding import prompts
from app.agents.onboarding.schemas import OnboardingDraft
from app.config import get_settings


@dataclass(frozen=True)
class OnboardingResult:
    draft: OnboardingDraft
    sources: list[Source]


async def draft_profile(
    website_url: str,
    *,
    costs: CostTracker,
    client: LLMClient | None = None,
) -> OnboardingResult:
    model = get_settings().model_onboarding
    research = await call_web_research(
        model,
        prompts.RESEARCH_PROMPT.format(website_url=website_url),
        costs=costs,
        name="onboarding_research",
        instructions=prompts.RESEARCH_INSTRUCTIONS,
        client=client,
    )
    draft = await call_structured(
        model,
        prompts.STRUCTURE_PROMPT.format(website_url=website_url, notes=research.text),
        OnboardingDraft,
        "onboarding_draft",
        costs=costs,
        instructions=prompts.STRUCTURE_INSTRUCTIONS,
        client=client,
    )
    return OnboardingResult(draft=draft, sources=research.sources)
