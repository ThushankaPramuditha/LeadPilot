"""Writing and QA agents against a scripted OpenAI (no network)."""

import json

from app.agents.llm import MemoryCostTracker
from app.agents.qa import QAResult, review_messages
from app.agents.research.schemas import ResearchBrief
from app.agents.writing import (
    ALL_VARIABLES,
    LINKEDIN_VARIABLES,
    WritingClient,
    WritingLead,
    write_messages,
)
from app.config import get_settings
from app.models.enums import Channel
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.messages import draft, flat
from tests.fakes.research import brief_payload

LEAD = WritingLead(first_name="Ana", last_name="Perez", title="VP Sales", company_name="Northwind")
SELLER = WritingClient(name="Acme", offer="Pipeline for SaaS", banned_phrases=["synergy"])
BRIEF = ResearchBrief.model_validate(brief_payload())


async def test_writer_returns_only_requested_channels() -> None:
    fake = FakeOpenAI().reply(structured_response(draft()))  # model filled both anyway
    variables = await write_messages(
        LEAD, SELLER, BRIEF, [Channel.LINKEDIN], costs=MemoryCostTracker(), client=fake.client
    )
    assert tuple(variables) == LINKEDIN_VARIABLES
    request = fake.requests[0]
    assert request["model"] == get_settings().model_writing
    sent = json.dumps(request)
    assert "Channels to write: linkedin" in sent and "synergy" in sent
    assert "do_not_contact_flags" not in sent  # the writer gets facts, not the review
    assert f"at most {get_settings().li_invite_max_chars} characters" in request["instructions"]


async def test_rewrite_includes_previous_draft_and_issues() -> None:
    fake = FakeOpenAI().reply(structured_response(draft()))
    await write_messages(
        LEAD,
        SELLER,
        BRIEF,
        [Channel.LINKEDIN, Channel.EMAIL],
        costs=MemoryCostTracker(),
        previous=flat(),
        issues=["li_invite: too_long: 300 characters"],
        client=fake.client,
    )
    sent = json.dumps(fake.requests[0])
    assert "failed review" in sent and "too_long: 300 characters" in sent


async def test_qa_skips_llm_when_code_checks_fail() -> None:
    fake = FakeOpenAI()  # any request would fail the test
    result = await review_messages(
        flat(li_invite="Hi {{first_name}}"),
        ALL_VARIABLES,
        LEAD,
        SELLER,
        BRIEF,
        costs=MemoryCostTracker(),
        client=fake.client,
    )
    assert (result.passed, result.stage) == (False, "checks")
    assert fake.requests == []


async def test_qa_llm_review_decides_and_drops_unknown_variables() -> None:
    issues = [
        {
            "variable": "email_1_body",
            "type": "unsupported_fact",
            "detail": "No source for 5 SDRs",
            "severity": "blocker",
        },
        {"variable": "made_up_var", "type": "other", "detail": "ignored", "severity": "blocker"},
    ]
    fake = FakeOpenAI().reply(structured_response({"issues": issues}))
    result = await review_messages(
        flat(), ALL_VARIABLES, LEAD, SELLER, BRIEF, costs=MemoryCostTracker(), client=fake.client
    )
    assert fake.requests[0]["model"] == get_settings().model_qa
    assert (result.passed, result.stage) == (False, "llm")
    assert [(i.variable, i.type) for i in result.issues] == [("email_1_body", "unsupported_fact")]

    clean = FakeOpenAI().reply(structured_response({"issues": []}))
    ok = await review_messages(
        flat(), ALL_VARIABLES, LEAD, SELLER, BRIEF, costs=MemoryCostTracker(), client=clean.client
    )
    assert ok.passed and ok.issues == []
    schema = fake.requests[0]["text"]["format"]["schema"]
    assert "severity" in json.dumps(schema)


async def test_qa_suggestions_alone_do_not_fail() -> None:
    issues = [
        {
            "variable": "email_3_body",
            "type": "other",
            "detail": "softer close",
            "severity": "suggestion",
        }
    ]
    fake = FakeOpenAI().reply(structured_response({"issues": issues}))
    result = await review_messages(
        flat(), ALL_VARIABLES, LEAD, SELLER, BRIEF, costs=MemoryCostTracker(), client=fake.client
    )
    assert result.passed and [i.severity for i in result.issues] == ["suggestion"]


def test_stored_results_without_severity_count_as_blockers() -> None:
    old = QAResult.model_validate(
        {
            "passed": False,
            "stage": "llm",
            "issues": [{"variable": "", "type": "other", "detail": "x"}],
        }
    )
    assert old.issues[0].severity == "blocker"
