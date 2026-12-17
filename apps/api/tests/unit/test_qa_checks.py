"""Deterministic QA checks (§8.4): run before any LLM call."""

import pytest

from app.agents.qa.checks import company_key, run_checks
from app.agents.writing import ALL_VARIABLES, LINKEDIN_VARIABLES, WritingClient, WritingLead
from tests.fakes.messages import flat

LEAD = WritingLead(first_name="Ana", last_name="Perez", company_name="Northwind Inc.")
SELLER = WritingClient(name="Acme", offer="Pipeline", banned_phrases=["game-changer"])


def issues(
    variables: dict[str, str], expected: tuple[str, ...] = ALL_VARIABLES
) -> set[tuple[str, str]]:
    return {(i.variable, i.type) for i in run_checks(variables, expected, LEAD, SELLER, 280)}


def test_clean_set_passes() -> None:
    assert issues(flat()) == set()


def test_company_suffixes_are_ignored() -> None:
    assert company_key("Northwind Inc.") == company_key("northwind") == "northwind"


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"email_1_body": "Hi {{first_name}}, Northwind..."}, ("email_1_body", "placeholder")),
        ({"li_followup_1": "Following up about [Company]."}, ("li_followup_1", "placeholder")),
        ({"li_invite": "Hi Ana, " + "x" * 300}, ("li_invite", "too_long")),
        ({"email_2_body": "Hi Ana, this is a game-changer."}, ("email_2_body", "banned_claim")),
        ({"li_msg_1": "Hi Maria, thanks for connecting."}, ("li_msg_1", "wrong_name")),
        ({"li_msg_1": "Thanks for connecting. Pipeline?"}, ("li_msg_1", "wrong_name")),
        (
            {"email_1_subject": "Quick idea", "email_1_body": "Hi Ana,\n\nQuick idea for you."},
            ("email_1_body", "wrong_name"),
        ),
        ({"email_3_body": ""}, ("email_3_body", "other")),
    ],
)
def test_each_check_catches_its_problem(changes: dict[str, str], expected: tuple[str, str]) -> None:
    assert expected in issues(flat(**changes))


def test_variables_must_match_the_channels() -> None:
    li_only = {k: v for k, v in flat().items() if k in LINKEDIN_VARIABLES}
    assert issues(li_only, LINKEDIN_VARIABLES) == set()
    assert ("email_1_body", "other") in issues(flat(), LINKEDIN_VARIABLES)  # not expected
    assert ("email_1_body", "other") in issues(li_only)  # missing


def test_same_opener_on_both_channels_is_flagged() -> None:
    same = "Thanks for connecting, Ana. Northwind is growing fast."
    found = issues(flat(li_msg_1=same, email_1_body=f"Hi Ana,\n\n{same}"))
    assert ("email_1_body", "other") in found
