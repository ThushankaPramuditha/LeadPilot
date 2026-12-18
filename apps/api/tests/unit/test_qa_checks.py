"""Deterministic QA checks (§8.4): run in code before any LLM call."""

import pytest

from app.agents.qa.checks import company_key, misspelled_company, run_checks
from app.agents.writing import (
    ALL_VARIABLES,
    CHAR_LIMITS,
    LINKEDIN_VARIABLES,
    WORD_LIMITS,
    WritingClient,
    WritingLead,
)
from tests.fakes.messages import flat

LEAD = WritingLead(first_name="Ana", last_name="Perez", company_name="Northwind Inc.")
SELLER = WritingClient(name="Acme", offer="Pipeline", banned_phrases=["guaranteed results"])


def issues(
    variables: dict[str, str], expected: tuple[str, ...] = ALL_VARIABLES
) -> set[tuple[str, str, str]]:
    return {
        (i.variable, i.type, i.severity) for i in run_checks(variables, expected, LEAD, SELLER, 280)
    }


def test_clean_set_passes() -> None:
    assert issues(flat()) == set()


def test_company_suffixes_are_ignored() -> None:
    assert company_key("Northwind Inc.") == company_key("northwind") == "northwind"


def test_limits_cover_every_variable() -> None:
    assert set(CHAR_LIMITS) | set(WORD_LIMITS) == set(ALL_VARIABLES)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"email_1_body": "Hi {{first_name}}, Northwind..."}, ("email_1_body", "placeholder")),
        ({"li_followup_1": "About [Company]."}, ("li_followup_1", "placeholder")),
        ({"email_2_body": "We offer guaranteed results."}, ("email_2_body", "banned_claim")),
        ({"li_msg_1": "Hi Maria, thanks for connecting."}, ("li_msg_1", "wrong_name")),
        ({"li_msg_1": "How is Nortwind handling ramp?"}, ("li_msg_1", "wrong_name")),
        ({"li_invite": "Hi Ana, " + "x" * 300}, ("li_invite", "too_long")),  # LinkedIn's cap
        ({"email_3_body": ""}, ("email_3_body", "empty")),
    ],
)
def test_critical_checks(changes: dict[str, str], expected: tuple[str, str]) -> None:
    assert (*expected, "critical") in issues(flat(**changes))


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"li_msg_1": "Thanks, Ana. " + "word " * 90}, ("li_msg_1", "too_long")),
        ({"email_2_body": "Ana, " + "more words here " * 20}, ("email_2_body", "too_long")),
        ({"email_3_body": "Thanks, Ana."}, ("email_3_body", "too_short")),
        ({"email_1_subject": "Quick Idea For Northwind"}, ("email_1_subject", "other")),
        ({"li_followup_1": "Just following up on this."}, ("li_followup_1", "avoid_phrase")),
        ({"li_followup_2": "Great to meet you, Ana!"}, ("li_followup_2", "avoid_phrase")),
    ],
)
def test_minor_checks_never_block(changes: dict[str, str], expected: tuple[str, str]) -> None:
    found = issues(flat(**changes))
    assert (*expected, "minor") in found
    assert not [i for i in found if i[2] == "critical"]


def test_names_need_only_be_right_where_used() -> None:
    # Not naming the lead or the company is not an issue; naming them wrong is.
    assert issues(flat(li_msg_1="Thanks for connecting. How is ramp going?")) == set()
    assert misspelled_company("We work with Northwinds and others", "Northwind") is None
    assert misspelled_company("Saw the Nothwind launch", "Northwind Inc.") == "nothwind"


def test_variables_must_match_the_channels() -> None:
    li_only = {k: v for k, v in flat().items() if k in LINKEDIN_VARIABLES}
    assert issues(li_only, LINKEDIN_VARIABLES) == set()
    assert ("email_1_body", "other", "critical") in issues(flat(), LINKEDIN_VARIABLES)
    assert ("email_1_body", "empty", "critical") in issues(li_only)  # missing


def test_same_opener_on_both_channels_is_a_note() -> None:
    same = "Thanks for connecting, Ana. Northwind is growing fast."
    found = issues(flat(li_msg_1=same, email_1_body=f"Hi Ana,\n\n{same} " + "words " * 50))
    assert ("email_1_body", "other", "minor") in found
