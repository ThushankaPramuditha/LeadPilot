"""QA output (§8.4). ``passed`` is computed in code: no unfixed critical issue = passed.

*Critical*: must not be sent as is (an unsupported specific fact, a wrong name, a
placeholder, offensive content, a banned phrase). Unsupported facts are fixed
automatically (one sentence rewritten) and marked ``fixed``; anything left sends the
draft back to the writer (at most 2 rewrites), then to human review. *Minor*: a note
for analytics and reviewers; never blocks.

Results stored before this model used ``blocker`` / ``suggestion``; they are read as
``critical`` / ``minor``.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

IssueType = Literal[
    "unsupported_fact",  # a specific claim about the lead/company the brief does not support
    "unsupported_client_claim",  # a result or statistic about the client's product not in CLIENT
    "wrong_name",  # wrong or misspelled person/company name, or someone else's details
    "placeholder",  # template leftovers: {{...}}, [First Name], TODO
    "empty",  # a variable is missing or empty
    "too_long",
    "too_short",
    "banned_claim",  # a phrase from the client's banned list
    "avoid_phrase",  # a phrase that sounds automated (minor)
    "offensive",  # offensive, discriminatory, deceptive or pressure content
    "off_brand",  # kept for results stored before the severity model
    "other",
]
Severity = Literal["critical", "minor"]

# Only these can be critical when the QA model reports them; anything else is a note.
CRITICAL_TYPES: frozenset[str] = frozenset(
    {"unsupported_fact", "unsupported_client_claim", "wrong_name", "banned_claim", "offensive"}
)
# Critical issues QA fixes itself by rewriting the one sentence.
FIXABLE_TYPES: frozenset[str] = frozenset({"unsupported_fact", "unsupported_client_claim"})

_LEGACY_SEVERITY = {"blocker": "critical", "suggestion": "minor"}


class QAIssue(BaseModel):
    variable: str = Field(description="Variable name, e.g. email_1_body, or '' for the whole set")
    type: IssueType
    severity: Severity = "critical"
    detail: str = Field(description="What is wrong, specifically")
    sentence: str | None = None  # the exact sentence at issue, when known
    suggested_fix: str | None = None  # the replacement sentence ('' removes it)
    fixed: bool = False  # QA rewrote the sentence itself; the issue no longer applies

    @field_validator("severity", mode="before")
    @classmethod
    def _legacy(cls, value: Any) -> Any:
        return _LEGACY_SEVERITY.get(value, value)


class ReviewIssue(BaseModel):
    """One issue as the QA model reports it (strict output: every field required)."""

    variable: str = Field(description="The variable name, e.g. email_1_body")
    type: Literal[
        "unsupported_fact",
        "unsupported_client_claim",
        "wrong_name",
        "banned_claim",
        "offensive",
        "other",
    ]
    severity: Severity
    detail: str = Field(description="Under 15 words")
    sentence: str = Field(description="The exact sentence, copied character for character")
    suggested_fix: str | None = Field(
        description="CRITICAL only: the sentence without the unsupported claim, or turned "
        "into a question, keeping the rest; null for minor notes"
    )


class QAReview(BaseModel):
    """What the QA model returns."""

    passed: bool
    issues: list[ReviewIssue]


class FixedSentences(BaseModel):
    """Single-sentence fixes, in the order asked."""

    sentences: list[str]


class TrimmedMessage(BaseModel):
    variable: str
    text: str


class TrimmedMessages(BaseModel):
    messages: list[TrimmedMessage]


def open_criticals(issues: list[QAIssue]) -> list[QAIssue]:
    return [i for i in issues if i.severity == "critical" and not i.fixed]


class QAResult(BaseModel):
    passed: bool
    issues: list[QAIssue]
    stage: Literal["checks", "llm"]  # where it stopped: a critical code check → no LLM call
    trimmed: list[str] = []  # variables shortened by the trim call
    fixed: int = 0  # sentences rewritten to remove unsupported claims
