"""Writing agent (WRT-01–05, §8.3): brief + client + channels → ``MessageVariables``.

One structured call. For a rewrite, the previous draft and the reviewer's issues are
added to the prompt. Pure function of its inputs; the caller stores the result.
"""

import json

from app.agents.llm import CostTracker, LLMClient, call_structured
from app.agents.research.schemas import ResearchBrief
from app.agents.writing import prompts
from app.agents.writing.schemas import (
    MessageDraft,
    MessageVariables,
    WritingClient,
    WritingLead,
    flatten,
)
from app.config import get_settings
from app.models.enums import Channel

_NONE = "(not known)"
# The writer needs the facts and hooks, not the scoring or the do-not-contact review.
_BRIEF_EXCLUDE = {"do_not_contact_flags", "icp_fit_score", "icp_fit_reason"}


def brief_json(brief: ResearchBrief) -> str:
    return brief.model_dump_json(exclude=_BRIEF_EXCLUDE, indent=1)


async def write_messages(
    lead: WritingLead,
    seller: WritingClient,
    brief: ResearchBrief,
    channels: list[Channel],
    *,
    costs: CostTracker,
    previous: MessageVariables | None = None,
    issues: list[str] | None = None,
    client: LLMClient | None = None,
) -> MessageVariables:
    settings = get_settings()
    prompt = prompts.PROMPT.format(
        client_name=seller.name,
        offer=seller.offer or _NONE,
        pain_points="; ".join(seller.pain_points) or _NONE,
        brand_voice=seller.brand_voice or "clear, friendly, professional",
        banned_phrases=", ".join(seller.banned_phrases) or "(none)",
        first_name=lead.first_name or _NONE,
        last_name=lead.last_name or _NONE,
        title=lead.title or _NONE,
        company=lead.company_name or _NONE,
        brief=brief_json(brief),
        channels=", ".join(c.value for c in channels),
    )
    if previous is not None:
        prompt += prompts.REWRITE.format(
            previous=json.dumps(previous, indent=1),
            issues="\n".join(f"- {i}" for i in issues or []) or "- (none given)",
        )
    draft = await call_structured(
        settings.model_writing,
        prompt,
        MessageDraft,
        "rewrite_messages" if previous is not None else "write_messages",
        costs=costs,
        instructions=prompts.INSTRUCTIONS.format(li_invite_max=settings.li_invite_max_chars),
        client=client,
    )
    return flatten(draft, channels)
