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


# Apollo's seniority labels that are not ours.
APOLLO_SENIORITY = {"owner": "c_suite", "founder": "c_suite", "partner": "vp", "intern": "entry"}

# A profile location that means "anywhere".
GLOBAL = frozenset({"global", "worldwide", "anywhere", "international", "any", "all"})
_US = ("united states", "usa", "u.s.", "u.s.a.")
_UK = ("united kingdom", "uk", "u.k.", "great britain", "england", "scotland", "wales")
_EUROPE = (
    "europe",
    "united kingdom",
    "uk",
    "england",
    "scotland",
    "wales",
    "ireland",
    "france",
    "germany",
    "netherlands",
    "belgium",
    "luxembourg",
    "spain",
    "portugal",
    "italy",
    "switzerland",
    "austria",
    "denmark",
    "sweden",
    "norway",
    "finland",
    "iceland",
    "poland",
    "czechia",
    "czech republic",
    "slovakia",
    "hungary",
    "romania",
    "bulgaria",
    "greece",
    "croatia",
    "slovenia",
    "serbia",
    "estonia",
    "latvia",
    "lithuania",
    "ukraine",
    "malta",
    "cyprus",
)
# What a profile location also matches in a lead's location ("City, Region, Country").
LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("usa", "us", "u.s.", "u.s.a.", "united states", "america"), _US),
    **dict.fromkeys(("uk", "u.k.", "united kingdom", "great britain", "britain", "gb"), _UK),
    **dict.fromkeys(("uae", "united arab emirates"), ("united arab emirates", "uae")),
    **dict.fromkeys(("europe", "eu", "european union"), _EUROPE),
    "north america": (*_US, "canada", "mexico"),
    **dict.fromkeys(
        ("apac", "asia pacific", "asia-pacific"),
        (
            "australia",
            "new zealand",
            "singapore",
            "india",
            "japan",
            "south korea",
            "hong kong",
            "malaysia",
            "indonesia",
            "philippines",
            "thailand",
            "vietnam",
            "china",
            "taiwan",
        ),
    ),
    **dict.fromkeys(("anz", "australia and new zealand"), ("australia", "new zealand")),
    **dict.fromkeys(
        ("latam", "latin america"),
        ("brazil", "mexico", "argentina", "chile", "colombia", "peru", "uruguay"),
    ),
    "middle east": (
        "united arab emirates",
        "uae",
        "saudi arabia",
        "qatar",
        "israel",
        "kuwait",
        "bahrain",
        "oman",
        "jordan",
    ),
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


def location_matches(location: str | None, wanted: list[str]) -> bool:
    """A profile location matches a lead's location by name, alias or region; "global"
    matches anything (even an unknown location)."""
    terms = [w.casefold().strip() for w in wanted if w.strip()]
    if not terms or any(t in GLOBAL for t in terms):
        return True
    if not location:
        return False
    hay = location.casefold()
    names = {n for t in terms for n in (t, *LOCATION_ALIASES.get(t, ()))}
    return any(re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", hay) for n in names)


def size_outside(company_size: int | None, icp: IcpProfile) -> str | None:
    """Why a known company size is outside the profile's range, else None. Outside the
    range is a hard no: a 1-person firm is not a fit, whatever else matches."""
    lo, hi = icp.company_size_min, icp.company_size_max
    if company_size is None or (lo is None and hi is None):
        return None
    if (lo is not None and company_size < lo) or (hi is not None and company_size > hi):
        wanted = f"{lo or 1}–{hi}" if hi is not None else f"{lo}+"
        return f"company size {company_size} outside {wanted}"
    return None


def score_lead(lead: LeadFacts, icp: IcpProfile) -> ScoreResult:
    seniority = (lead.seniority or infer_seniority(lead.title) or "").casefold() or None
    seniority = APOLLO_SENIORITY.get(seniority or "", seniority)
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
        "location": location_matches(lead.location, icp.locations),
    }
    breakdown = {k: (WEIGHTS[k] if ok else 0) for k, ok in matched.items()}
    return ScoreResult(score=sum(breakdown.values()), breakdown=breakdown)
