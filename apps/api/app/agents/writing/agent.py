"""Writing agent (WRT-01–05, §8.3): brief + client + channels → messages.

One structured call (MODEL_WRITING, max WRITER_MAX_OUTPUT_TOKENS) writes every
requested channel. The model sees only the compact brief and a compact client profile,
never raw research notes. The static prompt goes first (``instructions``) and the
lead-specific data last, so OpenAI's prompt cache reuses the prefix across leads.
QA fixes small problems itself (single sentences, length); a critical problem it
cannot fix sends the draft back here (``rewrite_messages``): the same prompt plus the
previous draft and QA's issues, for the channels that failed only (§8.4).

Pure function of its inputs; the caller stores the result.
"""

import json
from dataclasses import dataclass
from typing import Any

from app.agents.llm import (
    CostTracker,
    LLMClient,
    call_structured,
    require_model,
    structured_params,
)
from app.agents.research.schemas import ResearchBrief
from app.agents.text import clip_list, clip_words
from app.agents.writing import prompts
from app.agents.writing.schemas import (
    MessageDraft,
    MessageVariables,
    WritingClient,
    WritingLead,
    angles,
    flatten,
)
from app.config import get_settings
from app.models.enums import Channel

_NONE = "(not known)"
# The writer needs the facts and hooks, not the scoring or the do-not-contact review.
_BRIEF_EXCLUDE = {"do_not_contact_flags", "icp_fit_score", "icp_fit_reason"}

# Compact client profile limits (§8.3).
OFFER_MAX_WORDS = 40
ICP_MAX_WORDS = 30
VOICE_MAX_WORDS = 25
MAX_PAIN_POINTS = 3


@dataclass(frozen=True)
class WrittenMessages:
    variables: MessageVariables
    angles: dict[str, str]  # {channel: angle_used}, analytics only


def brief_json(brief: ResearchBrief) -> str:
    """The brief as compact JSON, without what the writer and QA do not need."""
    return brief.model_dump_json(exclude=_BRIEF_EXCLUDE)


def client_profile(seller: WritingClient, *, banned: bool = True) -> str:
    """The client in a few short lines; identical for all of a client's leads."""
    lines = [
        f"Name: {seller.name}",
        f"Offer: {clip_words(seller.offer, OFFER_MAX_WORDS) or _NONE}",
        f"Ideal customer: {clip_words(seller.ideal_customer, ICP_MAX_WORDS) or _NONE}",
        "Brand voice: "
        + (clip_words(seller.brand_voice, VOICE_MAX_WORDS) or "clear, friendly, professional"),
        "Pain points solved: "
        + ("; ".join(clip_list(seller.pain_points, MAX_PAIN_POINTS, 15)) or _NONE),
    ]
    if banned:
        lines.append("Never use: " + (", ".join(p for p in seller.banned_phrases if p) or "(none)"))
    return "\n".join(lines)


def lead_prompt(
    lead: WritingLead, seller: WritingClient, brief: ResearchBrief, channels: list[Channel]
) -> str:
    name = " ".join(p for p in (lead.first_name, lead.last_name) if p) or _NONE
    return prompts.LEAD_PROMPT.format(
        client_profile=client_profile(seller),
        channels=", ".join(c.value for c in channels),
        lead_name=name,
        lead_title=lead.title or _NONE,
        lead_company=lead.company_name or _NONE,
        research_brief=brief_json(brief),
    )


def writing_request(
    lead: WritingLead, seller: WritingClient, brief: ResearchBrief, channels: list[Channel]
) -> tuple[str, dict[str, Any]]:
    """(model, request params) of the writing call, for live or Batch use."""
    return require_model("model_writing"), structured_params(
        lead_prompt(lead, seller, brief, channels),
        MessageDraft,
        "write_messages",
        instructions=prompts.INSTRUCTIONS,
        max_output_tokens=get_settings().writer_max_output_tokens,
    )


def read_draft(draft: MessageDraft, channels: list[Channel]) -> WrittenMessages:
    return WrittenMessages(flatten(draft, channels), angles(draft, channels))


async def write_messages(
    lead: WritingLead,
    seller: WritingClient,
    brief: ResearchBrief,
    channels: list[Channel],
    *,
    costs: CostTracker,
    client: LLMClient | None = None,
) -> WrittenMessages:
    draft = await call_structured(
        require_model("model_writing"),
        lead_prompt(lead, seller, brief, channels),
        MessageDraft,
        "write_messages",
        costs=costs,
        instructions=prompts.INSTRUCTIONS,
        max_output_tokens=get_settings().writer_max_output_tokens,
        client=client,
    )
    return read_draft(draft, channels)


async def rewrite_messages(
    lead: WritingLead,
    seller: WritingClient,
    brief: ResearchBrief,
    channels: list[Channel],
    previous: MessageVariables,
    issues: list[str],
    *,
    costs: CostTracker,
    client: LLMClient | None = None,
) -> WrittenMessages:
    """Rewrite ``channels`` after QA failed them. ``previous``: the draft QA saw (those
    channels' variables); ``issues``: QA's problems, one line each."""
    prompt = lead_prompt(lead, seller, brief, channels) + prompts.REWRITE.format(
        previous=json.dumps(previous, indent=1, ensure_ascii=False),
        issues="\n".join(f"- {i}" for i in issues) or "- (none given)",
    )
    draft = await call_structured(
        require_model("model_writing"),
        prompt,
        MessageDraft,
        "rewrite_messages",
        costs=costs,
        instructions=prompts.INSTRUCTIONS,
        max_output_tokens=get_settings().writer_max_output_tokens,
        client=client,
    )
    return read_draft(draft, channels)
