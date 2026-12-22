"""Writing and QA agents against a scripted OpenAI (no network)."""

import json
from typing import Any

from app.agents.llm import MemoryCostTracker
from app.agents.qa import QAResult, review_messages
from app.agents.research.schemas import ResearchBrief
from app.agents.writing import (
    ALL_VARIABLES,
    CHAR_LIMITS,
    LINKEDIN_VARIABLES,
    WritingClient,
    WritingLead,
    write_messages,
)
from app.agents.writing import prompts as writing_prompts
from app.config import get_settings
from app.models.enums import Channel, CostKind
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.messages import ANGLES, draft, flat, issue, review
from tests.fakes.research import brief_payload

LEAD = WritingLead(first_name="Ana", last_name="Perez", title="VP Sales", company_name="Northwind")
SELLER = WritingClient(
    name="Acme",
    offer="Pipeline for SaaS",
    ideal_customer="SaaS sales leaders",
    banned_phrases=["guaranteed results"],
    pain_points=["thin pipeline", "slow SDR ramp", "bad data", "too many tools"],
)
BRIEF = ResearchBrief.model_validate(brief_payload())
BOTH = [Channel.LINKEDIN, Channel.EMAIL]


async def qa(
    variables: dict[str, str], fake: FakeOpenAI, *, fix: bool = True, costs: Any = None
) -> Any:
    return await review_messages(
        variables,
        ALL_VARIABLES,
        LEAD,
        SELLER,
        BRIEF,
        costs=costs or MemoryCostTracker(),
        client=fake.client,
        fix=fix,
    )


def names(fake: FakeOpenAI) -> list[str]:
    return [r["text"]["format"]["name"] for r in fake.requests]


# ---------------------------------------------------------------- writer


async def test_writer_returns_only_requested_channels_and_the_angle() -> None:
    fake = FakeOpenAI().reply(structured_response(draft()))  # model filled both anyway
    written = await write_messages(
        LEAD, SELLER, BRIEF, [Channel.LINKEDIN], costs=MemoryCostTracker(), client=fake.client
    )
    assert tuple(written.variables) == LINKEDIN_VARIABLES  # contract only, no angle_used
    assert written.angles == {"linkedin": ANGLES["linkedin"]}
    request = fake.requests[0]
    settings = get_settings()
    assert request["model"] == settings.model_writing
    assert request["max_output_tokens"] == settings.writer_max_output_tokens == 700
    assert "CHANNELS\nlinkedin" in request["input"] and "guaranteed results" in request["input"]
    assert "do_not_contact_flags" not in json.dumps(request)  # facts only, not the review


async def test_static_prompt_is_identical_across_leads_of_a_client() -> None:
    other = WritingLead(first_name="Bo", title="CRO", company_name="Contoso")
    other_brief = ResearchBrief.model_validate(brief_payload(company_summary="Contoso sells X."))
    fake = FakeOpenAI().reply(structured_response(draft())).reply(structured_response(draft()))
    costs = MemoryCostTracker()
    await write_messages(LEAD, SELLER, BRIEF, BOTH, costs=costs, client=fake.client)
    await write_messages(other, SELLER, other_brief, BOTH, costs=costs, client=fake.client)
    a, b = fake.requests
    # Byte-identical static part, sent first; the client block identical next.
    assert a["instructions"] == b["instructions"] == writing_prompts.INSTRUCTIONS
    assert "{" not in a["instructions"]  # nothing left to fill: nothing variable
    client_a = a["input"].split("CHANNELS")[0]
    assert client_a == b["input"].split("CHANNELS")[0] and client_a.startswith("CLIENT\n")
    # Lead data comes last.
    assert a["input"].index("LEAD\n") > a["input"].index("CLIENT\n")
    assert a["input"].rstrip().endswith("}")  # the research brief JSON ends the prompt


async def test_writer_gets_a_compact_client_profile() -> None:
    wordy = SELLER.model_copy(update={"offer": " ".join(["offer"] * 100)})
    fake = FakeOpenAI().reply(structured_response(draft()))
    await write_messages(LEAD, wordy, BRIEF, BOTH, costs=MemoryCostTracker(), client=fake.client)
    sent = fake.requests[0]["input"]
    offer_line = next(line for line in sent.splitlines() if line.startswith("Offer: "))
    assert len(offer_line.split()) == 1 + 40
    assert "too many tools" not in sent  # at most 3 pain points


# ---------------------------------------------------------------- QA: passes


async def test_qa_passes_creative_guesses_observations_and_reworded_facts() -> None:
    creative = flat(
        li_msg_1="Thanks for connecting, Ana. Guessing outbound is a big focus after the "
        "new SDR hires? Most teams fix ramp with more headcount. Some don't need to.",
        li_followup_1="Fresh funding usually means a bigger number for sales. Is that true "
        "for Northwind this year?",  # the Series B, reworded
    )
    fake = FakeOpenAI().reply(structured_response(review()))
    outcome = await qa(creative, fake)
    assert outcome.result.passed and outcome.result.issues == []
    assert outcome.variables == creative  # nothing rewritten
    request = fake.requests[0]
    assert request["model"] == get_settings().model_qa
    assert request["max_output_tokens"] == get_settings().qa_max_output_tokens == 300
    assert "Guesses phrased as questions." in request["instructions"]


async def test_reviewer_cannot_block_on_style() -> None:
    # A "critical" outside the critical types (e.g. an opinion about tone) is only a note.
    note = issue("li_msg_1", "other", "critical", detail="too casual")
    fake = FakeOpenAI().reply(structured_response(review(note)))
    outcome = await qa(flat(), fake)
    assert outcome.result.passed and [i.severity for i in outcome.result.issues] == ["minor"]


async def test_avoid_list_phrase_is_a_minor_issue_only() -> None:
    fake = FakeOpenAI().reply(structured_response(review()))
    outcome = await qa(flat(li_followup_1="Just following up, Ana. Is ramp still a focus?"), fake)
    assert outcome.result.passed
    assert [(i.type, i.severity) for i in outcome.result.issues] == [("avoid_phrase", "minor")]


# ---------------------------------------------------------------- QA: fixes


INVENTED = "Congrats on closing your $40M Series C last week."


async def test_invented_fact_is_fixed_with_the_reviewers_sentence() -> None:
    body = flat()["email_1_body"].replace("Congrats on the Series B.", INVENTED)
    flagged = issue(
        "email_1_body",
        "unsupported_fact",
        "critical",
        sentence=INVENTED,
        fix="Congrats on the Series B.",
    )
    fake = FakeOpenAI().reply(structured_response(review(flagged)))
    outcome = await qa(flat(email_1_body=body), fake)

    assert outcome.result.passed and outcome.result.fixed == 1
    assert INVENTED not in outcome.variables["email_1_body"]
    assert "Congrats on the Series B." in outcome.variables["email_1_body"]
    assert outcome.variables["li_msg_1"] == flat()["li_msg_1"]  # only that sentence changed
    fixed = outcome.result.issues[0]
    assert fixed.fixed and fixed.sentence == INVENTED
    assert names(fake) == ["qa_review"]  # no writer re-run, no extra call


async def test_invented_fact_without_a_suggestion_gets_one_cheap_fix_call() -> None:
    body = flat()["email_1_body"].replace("Congrats on the Series B.", INVENTED)
    flagged = issue("email_1_body", "unsupported_fact", "critical", sentence=INVENTED)
    fake = (
        FakeOpenAI()
        .reply(structured_response(review(flagged)))
        .reply(structured_response({"sentences": ["Is a new funding round on the way?"]}))
    )
    outcome = await qa(flat(email_1_body=body), fake)
    assert outcome.result.passed
    assert "Is a new funding round on the way?" in outcome.variables["email_1_body"]
    assert names(fake) == ["qa_review", "qa_fix"]
    assert fake.requests[1]["model"] == get_settings().model_qa
    assert INVENTED in fake.requests[1]["input"]  # only the sentence is sent, not the set


async def test_inexact_quote_still_fixes_the_sentence_it_meant() -> None:
    # The reviewer quotes with a typo fixed and a word dropped: the closest sentence of
    # that message is fixed (with a fresh fix call), instead of the lead being blocked.
    body = flat()["email_1_body"].replace("Congrats on the Series B.", INVENTED)
    quote = "Congrats on closing the $40M Series C last week"
    flagged = issue(
        "email_1_body", "unsupported_fact", "critical", sentence=quote, fix="Unrelated."
    )
    fake = (
        FakeOpenAI()
        .reply(structured_response(review(flagged)))
        .reply(structured_response({"sentences": ["Congrats on the Series B."]}))
    )
    outcome = await qa(flat(email_1_body=body), fake)
    assert outcome.result.passed and outcome.result.fixed == 1
    assert INVENTED not in outcome.variables["email_1_body"]
    assert "Congrats on the Series B." in outcome.variables["email_1_body"]
    assert names(fake) == ["qa_review", "qa_fix"]


async def test_a_researched_fact_called_unsupported_is_only_a_note() -> None:
    # Every name and number of the sentence is in the brief (the Series B): the
    # reviewer was wrong, so the text stays as written and nothing blocks.
    flagged = issue(
        "email_1_body",
        "unsupported_fact",
        "critical",
        sentence="Congrats on the Series B.",
        fix="Saw some recent updates.",
    )
    fake = FakeOpenAI().reply(structured_response(review(flagged)))
    outcome = await qa(flat(), fake)
    assert outcome.result.passed and outcome.result.fixed == 0
    assert outcome.variables == flat()
    note = outcome.result.issues[0]
    assert note.severity == "minor" and "all in the research" in note.detail
    assert names(fake) == ["qa_review"]


def test_only_names_and_numbers_count_as_specific_terms() -> None:
    from app.agents.qa.agent import supported_by_brief

    assert supported_by_brief("Saw Northwind raised a Series B in 2026.", BRIEF, LEAD, SELLER)
    assert not supported_by_brief("Congrats on your $40M Series C.", BRIEF, LEAD, SELLER)
    # No names or numbers: the reviewer decides.
    assert not supported_by_brief("Ana, you talk a lot about ramp.", BRIEF, LEAD, SELLER)


async def test_a_suggested_fix_that_is_a_whole_message_is_not_pasted_in() -> None:
    body = flat()["email_1_body"].replace("Congrats on the Series B.", INVENTED)
    rewrite = "Ana, " + "here is a whole new message about pipeline and ramp. " * 4
    flagged = issue("email_1_body", "unsupported_fact", "critical", sentence=INVENTED, fix=rewrite)
    fake = (
        FakeOpenAI()
        .reply(structured_response(review(flagged)))
        .reply(structured_response({"sentences": ["Is a new funding round on the way?"]}))
    )
    outcome = await qa(flat(email_1_body=body), fake)
    assert outcome.result.passed
    assert "whole new message" not in outcome.variables["email_1_body"]
    assert "Is a new funding round on the way?" in outcome.variables["email_1_body"]
    assert names(fake) == ["qa_review", "qa_fix"]


async def test_a_fix_that_goes_over_the_limit_gets_one_trim() -> None:
    followup = f"{INVENTED} Worth a chat, Ana?"
    longer = "Is a new funding round on the way, " + "and is ramp a focus too, " * 8 + "Ana?"
    short = "Is a new funding round on the way? Worth a chat, Ana?"
    flagged = issue("li_followup_2", "unsupported_fact", "critical", sentence=INVENTED)
    fake = (
        FakeOpenAI()
        .reply(structured_response(review(flagged)))
        .reply(structured_response({"sentences": [longer]}))
        .reply(structured_response({"messages": [{"variable": "li_followup_2", "text": short}]}))
    )
    outcome = await qa(flat(li_followup_2=followup), fake)
    assert outcome.result.passed and outcome.result.trimmed == ["li_followup_2"]
    assert outcome.variables["li_followup_2"] == short
    assert names(fake) == ["qa_review", "qa_fix", "qa_trim"]


async def test_quote_matching_nothing_in_the_message_still_goes_to_review() -> None:
    flagged = issue(
        "email_1_body", "unsupported_fact", "critical", sentence="Totally different words here."
    )
    fake = FakeOpenAI().reply(structured_response(review(flagged)))
    outcome = await qa(flat(), fake)
    assert not outcome.result.passed and outcome.variables == flat()


async def test_reviewer_is_told_paraphrases_and_soft_characterisations_are_fine() -> None:
    fake = FakeOpenAI().reply(structured_response(review()))
    await qa(flat(), fake)
    instructions = fake.requests[0]["instructions"]
    assert "Soft characterisations" in instructions and "When unsure" in instructions


async def test_over_limit_triggers_one_trim_call_not_a_block() -> None:
    long_msg = "Thanks for connecting, Ana. " + "Ramp is hard for new teams. " * 20
    short = "Thanks for connecting, Ana. How are the new SDRs ramping?"
    fake = (
        FakeOpenAI()
        .reply(structured_response({"messages": [{"variable": "li_msg_1", "text": short}]}))
        .reply(structured_response(review()))
    )
    costs = MemoryCostTracker()
    outcome = await qa(flat(li_msg_1=long_msg), fake, costs=costs)
    assert outcome.result.passed and outcome.result.trimmed == ["li_msg_1"]
    assert outcome.variables["li_msg_1"] == short
    assert names(fake) == ["qa_trim", "qa_review"]
    assert f"at most {CHAR_LIMITS['li_msg_1']} characters" in fake.requests[0]["input"]
    # Cost records for every call, with cached tokens.
    tokens = [e for e in costs.entries if e.kind == CostKind.LLM_TOKENS]
    assert [e.call for e in tokens] == ["qa_trim", "qa_review"]
    assert all(e.cached_tokens == 200 for e in tokens)


async def test_still_too_long_after_the_trim_is_only_a_note() -> None:
    long_msg = "Thanks for connecting, Ana. " + "Ramp is hard for new teams. " * 20
    fake = (
        FakeOpenAI()
        .reply(structured_response({"messages": [{"variable": "li_msg_1", "text": long_msg}]}))
        .reply(structured_response(review()))
    )
    outcome = await qa(flat(li_msg_1=long_msg), fake)
    assert outcome.result.passed
    assert ("too_long", "minor") in {(i.type, i.severity) for i in outcome.result.issues}


# ---------------------------------------------------------------- QA: human review


async def test_wrong_company_goes_to_human_review() -> None:
    wrong = "Saw that Contoso is hiring SDRs."
    flagged = issue("li_followup_1", "wrong_name", "critical", sentence=wrong, fix=None)
    fake = FakeOpenAI().reply(structured_response(review(flagged)))
    outcome = await qa(flat(li_followup_1=wrong), fake)
    assert not outcome.result.passed and outcome.result.fixed == 0
    assert outcome.variables["li_followup_1"] == wrong  # not "fixed" by guessing
    assert names(fake) == ["qa_review"]


async def test_offensive_content_goes_to_human_review() -> None:
    flagged = issue("li_followup_2", "offensive", "critical", sentence="x", fix="y")
    fake = FakeOpenAI().reply(structured_response(review(flagged)))
    outcome = await qa(flat(), fake)
    assert not outcome.result.passed and outcome.variables == flat()


async def test_critical_code_checks_skip_the_llm() -> None:
    fake = FakeOpenAI()  # any request would fail the test
    outcome = await qa(flat(li_invite="Hi {{first_name}}"), fake)
    assert (outcome.result.passed, outcome.result.stage) == (False, "checks")
    assert fake.requests == []


async def test_human_edits_are_checked_but_never_rewritten() -> None:
    long_msg = "Thanks for connecting, Ana. " + "Ramp is hard for new teams. " * 20
    fake = FakeOpenAI().reply(structured_response(review()))
    outcome = await qa(flat(li_msg_1=long_msg), fake, fix=False)
    assert outcome.variables["li_msg_1"] == long_msg and names(fake) == ["qa_review"]
    assert outcome.result.passed  # too long is a note, never a block


def test_stored_results_keep_their_meaning() -> None:
    old = QAResult.model_validate(
        {
            "passed": False,
            "stage": "llm",
            "issues": [
                {"variable": "", "type": "other", "detail": "x"},
                {"variable": "", "type": "off_brand", "detail": "y", "severity": "blocker"},
                {"variable": "", "type": "other", "detail": "z", "severity": "suggestion"},
            ],
        }
    )
    assert [i.severity for i in old.issues] == ["critical", "critical", "minor"]
