"""Rule-based ICP scoring, 0-100 (VAL-04, ARCHITECTURE.md §8.6).

Each criterion carries a weight. A criterion the ICP leaves empty is neutral (full
points). A criterion the ICP sets but the lead lacks data for scores zero.
The gate is ``icp_score >= client.score_threshold`` (applied by validation).
"""

import re
from dataclasses import dataclass, field

from app.schemas.client import IcpProfile

WEIGHTS: dict[str, int] = {
    "title": 35,
    "seniority": 20,
    "industry": 20,
    "company_size": 15,
    "location": 10,
}
assert sum(WEIGHTS.values()) == 100

# Ordered most to least senior; first keyword hit in a title wins.
SENIORITIES: dict[str, tuple[str, ...]] = {
    "c_suite": ("chief", "ceo", "cto", "cfo", "coo", "cmo", "cro", "founder", "owner", "president"),
    "vp": ("vp", "vice president"),
    "head": ("head of", "head"),
    "director": ("director",),
    "manager": ("manager", "lead"),
    "senior": ("senior", "sr", "principal"),
    "entry": ("associate", "assistant", "junior", "jr", "intern", "coordinator", "specialist"),
}


@dataclass(frozen=True)
class LeadFacts:
    title: str | None = None
    seniority: str | None = None
    industry: str | None = None
    company_size: int | None = None
    location: str | None = None


@dataclass(frozen=True)
class ScoreResult:
    score: int
    breakdown: dict[str, int] = field(default_factory=dict)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def infer_seniority(title: str | None) -> str | None:
    if not title:
        return None
    lowered = title.casefold()
    words = _words(title)
    # Phrases first, so "vice president" is not read as "president" (c_suite).
    for level, keywords in SENIORITIES.items():
        if any(" " in kw and kw in lowered for kw in keywords):
            return level
    for level, keywords in SENIORITIES.items():
        if any(" " not in kw and kw in words for kw in keywords):
            return level
    return None


def _contains_any(value: str | None, needles: list[str]) -> bool:
    if not value:
        return False
    hay = value.casefold()
    return any(n.casefold().strip() and n.casefold().strip() in hay for n in needles)


def score_lead(lead: LeadFacts, icp: IcpProfile) -> ScoreResult:
    seniority = (lead.seniority or infer_seniority(lead.title) or "").casefold() or None
    size_constrained = icp.company_size_min is not None or icp.company_size_max is not None
    size_ok = lead.company_size is not None and (
        (icp.company_size_min is None or lead.company_size >= icp.company_size_min)
        and (icp.company_size_max is None or lead.company_size <= icp.company_size_max)
    )
    matched = {
        "title": not icp.titles or _contains_any(lead.title, icp.titles),
        "seniority": not icp.seniorities
        or (seniority is not None and seniority in {s.casefold() for s in icp.seniorities}),
        "industry": not icp.industries or _contains_any(lead.industry, icp.industries),
        "company_size": not size_constrained or size_ok,
        "location": not icp.locations or _contains_any(lead.location, icp.locations),
    }
    breakdown = {k: (WEIGHTS[k] if ok else 0) for k, ok in matched.items()}
    return ScoreResult(score=sum(breakdown.values()), breakdown=breakdown)
