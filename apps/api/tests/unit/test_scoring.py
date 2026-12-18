import pytest

from app.schemas.client import IcpProfile
from app.services.scoring import WEIGHTS, LeadFacts, infer_seniority, score_lead

ICP = IcpProfile(
    titles=["sales", "revenue"],
    seniorities=["vp", "head", "director"],
    industries=["software"],
    company_size_min=50,
    company_size_max=1000,
    locations=["united states", "canada"],
)


def test_perfect_match() -> None:
    lead = LeadFacts(
        title="VP of Sales",
        industry="Computer Software",
        company_size=200,
        location="Austin, Texas, United States",
    )
    result = score_lead(lead, ICP)
    assert result.score == 100
    assert result.breakdown == WEIGHTS


def test_no_data_scores_zero() -> None:
    assert score_lead(LeadFacts(), ICP).score == 0


def test_empty_icp_is_neutral() -> None:
    assert score_lead(LeadFacts(), IcpProfile()).score == 100


def test_partial_match() -> None:
    lead = LeadFacts(title="Sales Manager", industry="Software", company_size=5000, location="UK")
    result = score_lead(lead, ICP)
    assert result.breakdown == {
        "title": 35,
        "seniority": 0,  # manager not in ICP
        "industry": 20,
        "company_size": 0,  # above max
        "location": 0,
    }
    assert result.score == 55


def test_explicit_seniority_beats_inference() -> None:
    lead = LeadFacts(title="Sales Manager", seniority="Director")
    assert score_lead(lead, ICP).breakdown["seniority"] == 20


def test_open_ended_size_range() -> None:
    icp = IcpProfile(company_size_min=100)
    assert score_lead(LeadFacts(company_size=10_000), icp).score == 100
    assert score_lead(LeadFacts(company_size=99), icp).breakdown["company_size"] == 0


@pytest.mark.parametrize(
    ("title", "level"),
    [
        ("Chief Revenue Officer", "c_suite"),
        ("Co-Founder & CEO", "c_suite"),
        ("VP Sales", "vp"),
        ("Vice President, Marketing", "vp"),
        ("Head of Growth", "head"),
        ("Sales Director", "director"),
        ("Account Manager", "manager"),
        ("Senior Engineer", "senior"),
        ("Marketing Coordinator", "entry"),
        ("Developer", None),
        ("Supervisor", None),  # "vp" must not match inside a word
    ],
)
def test_infer_seniority(title: str, level: str | None) -> None:
    assert infer_seniority(title) == level


def test_icp_rejects_inverted_size_range() -> None:
    with pytest.raises(ValueError):
        IcpProfile(company_size_min=500, company_size_max=10)
