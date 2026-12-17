"""QA output (§8.4). ``passed`` is computed in code: no issues means passed."""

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


class QAIssue(BaseModel):
    variable: str = Field(description="Variable name, e.g. email_1_body, or '' for the whole set")
    type: IssueType
    detail: str = Field(description="What is wrong, specifically, so a writer can fix it")


class QAReview(BaseModel):
    """What the QA model returns."""

    issues: list[QAIssue]


class QAResult(BaseModel):
    passed: bool
    issues: list[QAIssue]
    stage: Literal["checks", "llm"]  # where it stopped: code checks fail -> no LLM call
