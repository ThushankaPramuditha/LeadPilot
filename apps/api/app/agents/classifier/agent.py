"""Reply classifier (CLS-01–03, §8.5). Entry function returning `ReplyClassification`."""

from datetime import date

from app.agents.classifier import prompts
from app.agents.classifier.schemas import ClassifierOutput, ReplyClassification
from app.agents.llm import CostTracker, LLMClient, call_structured
from app.config import get_settings

_NONE = "(not known)"
MAX_REPLY_CHARS = 6000


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


async def classify_reply(
    reply: str,
    *,
    channel: str,
    replied_to: str | None,
    first_name: str | None,
    last_name: str | None,
    title: str | None,
    company: str | None,
    today: date,
    costs: CostTracker,
    client: LLMClient | None = None,
) -> ReplyClassification:
    out = await call_structured(
        get_settings().model_classifier,
        prompts.PROMPT.format(
            today=today.isoformat(),
            channel=channel,
            first_name=first_name or "",
            last_name=last_name or "",
            title=title or _NONE,
            company=company or _NONE,
            replied_to=(replied_to or _NONE)[:3000],
            reply=reply[:MAX_REPLY_CHARS],
        ),
        ClassifierOutput,
        "reply_classification",
        costs=costs,
        instructions=prompts.INSTRUCTIONS,
        client=client,
    )
    return ReplyClassification(
        label=out.label,
        confidence=min(max(out.confidence, 0.0), 1.0),
        follow_up_date=_date(out.follow_up_date),
        referral=out.referral if out.label == "referral" else None,
        summary=out.summary.strip()[:500],
    )
