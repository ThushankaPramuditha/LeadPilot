"""A lead's signals reach the writer and QA as facts of the research brief."""

from app.agents.research.schemas import RecentEvent, ResearchBrief
from app.services.messages import with_signals

BRIEF = ResearchBrief(
    company_summary="Northwind sells software.",
    recent_events=[RecentEvent(fact="Opened a Berlin office", date="2026-11", source_url="u0")],
    personalization_hooks=[],
    likely_pain_points=[],
    tech_signals=[],
    icp_fit_score=80,
    icp_fit_reason="fits",
    do_not_contact_flags=[],
)


def test_signals_become_the_first_recent_events() -> None:
    signal = {"kind": "hiring", "text": "Hiring: SDR", "date": "2026-12-12", "url": "u1"}
    brief = with_signals(BRIEF, [signal])
    assert [e.fact for e in brief.recent_events] == ["Hiring: SDR", "Opened a Berlin office"]
    assert (brief.recent_events[0].date, brief.recent_events[0].source_url) == ("2026-12-12", "u1")
    assert len(BRIEF.recent_events) == 1  # the stored brief is not changed


def test_no_signals_leave_the_brief_as_it_is() -> None:
    assert with_signals(BRIEF, None) is BRIEF
    assert with_signals(BRIEF, []) is BRIEF
