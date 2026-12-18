"""QA agent (QA-01–04, §8.4): messages → ``QAResult``.

Deterministic checks (``checks.run_checks``) run first; the LLM review, a separate
call with its own prompt and model, runs only when they all pass.
"""

import json

from app.agents.llm import CostTracker, LLMClient, call_structured
from app.agents.qa import prompts
from app.agents.qa.checks import run_checks
from app.agents.qa.schemas import QAIssue, QAResult, QAReview, blockers
from app.agents.research.schemas import ResearchBrief
from app.agents.writing.agent import brief_json
from app.agents.writing.schemas import MessageVariables, WritingClient, WritingLead
from app.config import get_settings

_NONE = "(not known)"


async def review_messages(
    variables: MessageVariables,
    expected: tuple[str, ...],
    lead: WritingLead,
    seller: WritingClient,
    brief: ResearchBrief,
    *,
    costs: CostTracker,
    client: LLMClient | None = None,
) -> QAResult:
    settings = get_settings()
    issues = run_checks(variables, expected, lead, seller, settings.li_invite_max_chars)
    if issues:
        return QAResult(passed=False, issues=issues, stage="checks")

    review = await call_structured(
        settings.model_qa,
        prompts.PROMPT.format(
            client_name=seller.name,
            offer=seller.offer or _NONE,
            brand_voice=seller.brand_voice or "clear, friendly, professional",
            banned_phrases=", ".join(seller.banned_phrases) or "(none)",
            first_name=lead.first_name or "",
            last_name=lead.last_name or "",
            title=lead.title or _NONE,
            company=lead.company_name or _NONE,
            brief=brief_json(brief),
            messages=json.dumps(variables, indent=1),
        ),
        QAReview,
        "qa_review",
        costs=costs,
        instructions=prompts.INSTRUCTIONS,
        client=client,
    )
    # Issues must point at a real variable (or '' for the whole set).
    found = [
        QAIssue.model_validate(i.model_dump())
        for i in review.issues
        if i.variable in variables or i.variable == ""
    ]
    return QAResult(passed=not blockers(found), issues=found, stage="llm")
