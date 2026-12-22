"""Loopster adapter: free people search and free work-email lookups. Docs:
https://docs.loopster.ai (API reference under /api-reference/v1).

Everything here runs on Loopster's own data ("Loopster Data"), so nothing is charged
and no LinkedIn account of ours is ever used. The key needs the editor role (to start
lookup runs); it can stay "can't start paid work".

- ``GET /v1/me``: free; checks the key (401 missing/expired, 403 ``invalid_api_key``).
- ``GET /v1/search/filters?entity=people``: the filters and their allowed values.
- ``POST /v1/search`` ``{entity: "people", filters, limit (max 50), cursor}``: free.
  Records come in index order; ``nextCursor`` is null once the matches run out. A page
  can hold fewer records than asked (titles that only look alike are set aside).
- ``POST /v1/capabilities/loopster-data-find-work-email/runs`` ``{inputs: [...]}``,
  then ``GET /v1/runs/{id}`` until it is no longer ``running`` (answers are cached for
  5 s), then ``GET /v1/runs/{id}/items``: each item's ``output`` is a JSON text,
  ``{"found", "email", "current_company_domain", "domain_matches_current_company"}``.
"""

import asyncio
import json
import math
import re
from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from typing import Any

from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.http import ProviderAuthError, ProviderError, ProviderHTTP
from app.services.scoring import GLOBAL, LOCATION_ALIASES

NAME = "loopster"
BASE_URL = "https://app.loopster.ai/api"
PAGE_MAX = 50
MAX_PAGES = 10  # per run: a page can come back short, so a few may be needed
EMAIL_TEMPLATE = "loopster-data-find-work-email"
POLL_SECONDS = 5
POLL_MAX = 24  # two minutes

# Our seniority levels (services.scoring.SENIORITIES) -> Loopster's.
SENIORITY = {
    "c_suite": ["C Suite", "Owner", "Partner"],
    "founder": ["Owner"],
    "owner": ["Owner"],
    "partner": ["Partner"],
    "vp": ["VP"],
    "head": ["Head"],
    "director": ["Director"],
    "manager": ["Manager"],
    "senior": ["Senior"],
    "entry": ["Entry"],
    "intern": ["Intern"],
}
SIZE_BANDS = (
    ("1-10", 1, 10),
    ("11-20", 11, 20),
    ("21-50", 21, 50),
    ("51-200", 51, 200),
    ("201-500", 201, 500),
    ("501-1000", 501, 1000),
    ("1001-5000", 1001, 5000),
    ("5001+", 5001, None),
)


@dataclass(frozen=True)
class FoundEmail:
    email: str
    domain_matches: bool  # the email's domain is the person's current company's


def size_bands(low: int | None, high: int | None) -> list[str]:
    """The bands whose headcount (``band_size``) is within ``low``-``high``, so their
    people pass the size check; the overlapping bands when none is (a narrow range).
    None (no filter) when neither is set."""
    if low is None and high is None:
        return []
    lo, hi = low or 0, high or math.inf
    inside = [b for b, _, _ in SIZE_BANDS if lo <= (band_size(b) or 0) <= hi]
    return inside or [b for b, b_lo, b_hi in SIZE_BANDS if b_lo <= hi and (b_hi or math.inf) >= lo]


def band_size(band: str | None) -> int | None:
    """A headcount inside a band (its middle), for scoring and the size check."""
    for name, lo, hi in SIZE_BANDS:
        if name == band:
            return (lo + hi) // 2 if hi else lo
    return None


def countries(locations: list[str]) -> list[str]:
    """Country names for the profile's locations; none (no filter) when it is global."""
    terms = [t.strip().casefold() for t in locations if t.strip()]
    if not terms or any(t in GLOBAL for t in terms):
        return []
    names: list[str] = []
    for term in terms:
        aliases = LOCATION_ALIASES.get(term)
        if aliases is None:
            names.append(term.title())
            continue
        # Full names only: abbreviations ("usa", "u.k.") are not how countries are stored.
        names += [a.title() for a in aliases if len(a) > 3 and "." not in a]
    return list(dict.fromkeys(names))


def industries(wanted: list[str], options: Collection[str]) -> list[str]:
    """Loopster industries for the profile's: an exact match, else every option that
    starts or ends with the term as a word ("Technology" -> "Information Technology",
    "IT" -> "IT Services & Consulting", but "Agencies" not -> "Insurance Agencies and
    Brokerages"). Unmatched terms are sent as they are (searched by exact spelling)."""
    out: list[str] = []
    by_fold = {o.casefold(): o for o in options}
    for term in (w.strip() for w in wanted if w.strip()):
        if term.casefold() in by_fold:
            out.append(by_fold[term.casefold()])
            continue
        word = re.escape(term)
        pattern = re.compile(rf"^{word}(?![A-Za-z])|(?<![A-Za-z]){word}$", re.I)
        hits = [o for o in options if pattern.search(o)]
        out += hits or [term]
    return list(dict.fromkeys(out))


def filters_for(profile: ClientProfile, industry_options: Collection[str]) -> dict[str, Any]:
    filters: dict[str, Any] = {}
    if profile.titles:
        filters["jobTitle"] = {"kind": "textList", "include": profile.titles, "mode": "contains"}
    levels = [lv for s in profile.seniorities for lv in SENIORITY.get(s, [])]
    if levels:
        filters["seniority"] = {"kind": "multiSelect", "include": list(dict.fromkeys(levels))}
    if profile.industries:
        include = industries(profile.industries, industry_options)
        filters["companyIndustry"] = {"kind": "multiSelect", "include": include}
    if bands := size_bands(profile.company_size_min, profile.company_size_max):
        filters["companySizeBand"] = {"kind": "multiSelect", "include": bands}
    if names := countries(profile.locations):
        filters["country"] = {"kind": "textList", "include": names}
    return filters


def raw_lead(record: dict[str, Any]) -> RawLead | None:
    f = record.get("fields") or {}
    url = f.get("linkedinUrl")
    if not url or not (f.get("firstName") or f.get("lastName")):
        return None
    return RawLead(
        source_ref=f"{NAME}:{record.get('id') or url.rstrip('/').rsplit('/', 1)[-1]}"[:255],
        first_name=f.get("firstName"),
        last_name=f.get("lastName"),
        title=f.get("title") or f.get("headline"),
        company_name=f.get("companyName"),
        company_domain=f.get("companyDomain"),
        linkedin_url=url,
        company_linkedin_url=f.get("companyLinkedinUrl"),
        seniority=(f.get("seniority") or "").casefold().replace(" ", "_") or None,
        industry=f.get("companyIndustry"),
        company_size=band_size(f.get("companySizeBand")),
        location=f.get("location") or f.get("country"),
        role_started=f.get("roleStartedAt"),
    )


class LoopsterClient:
    name = NAME

    def __init__(
        self,
        api_key: str,
        http: ProviderHTTP | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._http = http or ProviderHTTP(NAME, BASE_URL, {"Authorization": f"Bearer {api_key}"})
        self._sleep = sleep
        self._industries: list[str] | None = None

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            return (await self._http.request(method, path, **kwargs)).json()
        except ProviderAuthError as exc:
            # 403 is also a role or spend refusal: only "Invalid API key" means a bad key.
            if exc.status_code == 403 and "invalid api key" not in str(exc).casefold():
                raise ProviderError(NAME, str(exc).split(": ", 1)[-1], 403) from None
            raise

    async def check_credentials(self) -> bool:
        try:
            data = await self._request("GET", "/v1/me")
        except ProviderAuthError:
            return False
        return isinstance(data, dict) and bool(data.get("success"))

    async def industry_options(self) -> list[str]:
        if self._industries is None:
            data = await self._request("GET", "/v1/search/filters", params={"entity": "people"})
            options: list[str] = []
            for f in data.get("filters") or []:
                if f.get("id") == "companyIndustry":
                    options = [o["value"] for o in f.get("options") or [] if o.get("value")]
            self._industries = options
        return self._industries

    async def search(
        self,
        profile: ClientProfile,
        limit: int,
        *,
        cursor: str | None = None,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        """Up to ``limit`` people not in ``exclude_refs``, from ``cursor`` on. A cursor
        Loopster no longer knows starts the search over (known people are skipped)."""
        body: dict[str, Any] = {
            "entity": "people",
            "filters": filters_for(profile, await self.industry_options()),
        }
        found: list[RawLead] = []
        total: int | None = None
        exhausted = restarted = False
        for _ in range(MAX_PAGES):
            page = {**body, "limit": PAGE_MAX, "cursor": cursor}
            try:
                data = await self._request("POST", "/v1/search", json=page)
            except ProviderError as exc:
                # A cursor from an older search (they last about a day) is refused with
                # 400 invalid_cursor: start over once; known people are skipped.
                if cursor is not None and exc.status_code == 400 and not restarted:
                    cursor, restarted = None, True
                    continue
                raise
            total = data.get("approximateTotal", total)
            for record in data.get("records") or []:
                lead = raw_lead(record)
                if lead and lead.source_ref not in exclude_refs and len(found) < limit:
                    found.append(lead)
            cursor = data.get("nextCursor")
            if not cursor:
                exhausted = True
                break
            if len(found) >= limit:
                break
        return SourcingResult(
            leads=found,
            next_page=None if exhausted else 1,
            next_token=None if exhausted else cursor,
            total_available=total,
        )

    async def find_work_email(self, linkedin_url: str, domain: str | None) -> FoundEmail | None:
        """The person's work email, or None when Loopster has none (free either way)."""
        item: dict[str, Any] = {"linkedin_url": linkedin_url}
        if domain:
            item["expected_domain"] = domain
        started = await self._request(
            "POST", f"/v1/capabilities/{EMAIL_TEMPLATE}/runs", json={"inputs": [item]}
        )
        run_id = started.get("runId")
        if not run_id:
            return None
        for _ in range(POLL_MAX):
            status = (await self._request("GET", f"/v1/runs/{run_id}")).get("status")
            if status != "running":
                break
            await self._sleep(POLL_SECONDS)
        else:
            raise ProviderError(NAME, "the email lookup did not finish in time")
        items = (await self._request("GET", f"/v1/runs/{run_id}/items")).get("items") or []
        output = items[0].get("output") if items else None
        try:
            result = json.loads(output) if isinstance(output, str) else output or {}
        except ValueError:
            return None
        email = result.get("email") if isinstance(result, dict) else None
        if not result.get("found") or not isinstance(email, str) or "@" not in email:
            return None
        return FoundEmail(email, bool(result.get("domain_matches_current_company")))
