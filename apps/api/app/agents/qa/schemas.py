"""QA output (§8.4). ``passed`` is computed in code: no blocker means passed.

A *blocker* must be fixed before sending (an unsupported claim about the lead, a wrong
name, a banned phrase). A *suggestion* is a style note a reviewer may act on; it never
fails QA on its own, so the writer is not asked to rewrite over taste. Code checks
only report blockers.
"""

from typing import Literal

from pydantic import BaseModel, Field

IssueType = Literal[
    "unsupported_fact",  # a claim the research brief does not support
    "wrong_name",  # wrong or missing person/company name
    "placeholder",  # template leftovers: {{...}}, [First Name], TODO
    "too_long",
    "banned_claim",  # a banned phrase or an overclaim
    "off_brand",  # tone does not match the client's brand voice
    "other",
]
Severity = Literal["blocker", "suggestion"]


class QAIssue(BaseModel):
    variable: str = Field(description="Variable name, e.g. email_1_body, or '' for the whole set")
    type: IssueType
    detail: str = Field(description="What is wrong, specifically, so a writer can fix it")
    # Results stored before severities existed count every issue as a blocker.
    severity: Severity = "blocker"


class ReviewIssue(QAIssue):
    severity: Severity = Field(  # no default: strict output must always choose
        description="blocker = must be fixed before sending; suggestion = optional polish"
    )


class QAReview(BaseModel):
    """What the QA model returns."""

    issues: list[ReviewIssue]


def blockers(issues: list[QAIssue]) -> list[QAIssue]:
    return [i for i in issues if i.severity == "blocker"]


class QAResult(BaseModel):
    passed: bool
    issues: list[QAIssue]
    stage: Literal["checks", "llm"]  # where it stopped: code checks fail -> no LLM call
