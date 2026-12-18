"""Smoke tests pinning contracts from ARCHITECTURE.md."""

from app.agents.writing.schemas import ALL_VARIABLES
from app.models.enums import LeadStatus


def test_lead_status_values() -> None:
    assert [s.value for s in LeadStatus] == [
        "new",
        "verified",
        "qualified",
        "researched",
        "approved",
        "in_sequence",
        "replied",
        "interested",
        "not_now",
        "closed",
        "rejected",
    ]


def test_campaign_variables() -> None:
    assert ALL_VARIABLES == (
        "li_invite",
        "li_msg_1",
        "li_followup_1",
        "li_followup_2",
        "email_1_subject",
        "email_1_body",
        "email_2_body",
        "email_3_body",
    )
