"""Which lead sources get less of the budget (source_performance.judge)."""

from decimal import Decimal

from app.models.enums import LeadSourceKind as K
from app.services.source_performance import MIN_LEADS, SourceStats, judge


def stats(source: K, leads: int, qualified: int, spend: str) -> SourceStats:
    return SourceStats(source=source, leads=leads, qualified=qualified, spend=Decimal(spend))


def test_nothing_is_judged_before_a_fair_trial() -> None:
    s = [stats(K.APOLLO, MIN_LEADS - 1, 5, "1"), stats(K.WEBSITE_VISITORS, 5, 0, "9")]
    assert judge(s, Decimal(50)) is None
    assert all(x.cut_reason is None for x in s)


def test_a_source_over_three_times_the_best_is_cut_to_a_tenth_of_the_budget() -> None:
    best = stats(K.APOLLO, 40, 20, "2")  # $0.10 a qualified lead
    close = stats(K.WEBSITE_VISITORS, 40, 10, "2.5")  # $0.25: under 3x
    weak = stats(K.COMPETITOR_ENGAGEMENT, 40, 2, "1")  # $0.50: 5x
    assert judge([best, close, weak], Decimal(50)) == K.APOLLO
    assert best.cut_reason is None and close.cut_reason is None
    assert weak.cut_reason == "a qualified lead costs $0.50, 5x the best source"
    assert weak.cap_usd == Decimal("5.00")


def test_none_qualified_is_cut_and_manual_sources_never_are() -> None:
    best = stats(K.APOLLO, 40, 20, "2")
    dud = stats(K.COMPETITOR_ENGAGEMENT, 35, 0, "0.40")
    upload = stats(K.CSV, 100, 0, "3")
    lists = stats(K.SALES_NAV, 100, 1, "9")
    judge([best, dud, upload, lists], Decimal(50))
    assert dud.cut_reason == "none of its 35 leads qualified"
    assert upload.cut_reason is None and lists.cut_reason is None


def test_without_a_budget_the_reason_shows_but_nothing_is_capped() -> None:
    weak = stats(K.COMPETITOR_ENGAGEMENT, 40, 1, "1")
    judge([stats(K.APOLLO, 40, 20, "2"), weak], None)
    assert weak.cut_reason is not None and weak.cap_usd is None
