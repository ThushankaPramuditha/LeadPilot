"""Runs the onboarding drafter for a client (ONB-02) and maps its failures to HTTP errors.

The draft is returned, never saved: the client admin edits it and saves it through
PUT /client/profile.
"""

import logging

from app.agents.llm import LLMClient, LLMError, LLMUnavailable
from app.agents.onboarding import OnboardingResult, draft_profile
from app.core.errors import UpstreamUnavailable
from app.core.tenancy import TenantContext
from app.services.costs import DbCostTracker

log = logging.getLogger(__name__)


async def draft_from_website(
    ctx: TenantContext, website_url: str, *, client: LLMClient | None = None
) -> OnboardingResult:
    try:
        return await draft_profile(website_url, costs=DbCostTracker(ctx.client_id), client=client)
    except LLMUnavailable as exc:
        log.warning("onboarding draft failed client=%s: %s", ctx.client_id, exc)
        raise UpstreamUnavailable("The AI service is unavailable; try again shortly") from exc
    except LLMError as exc:
        log.warning("onboarding draft failed client=%s: %s", ctx.client_id, exc)
        raise UpstreamUnavailable("Could not draft a profile from this website") from exc
