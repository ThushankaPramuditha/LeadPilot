"""Apollo adapter (lead source). Docs: https://docs.apollo.io/ (checked 2026-12-17).

- Base URL ``https://api.apollo.io/api/v1``, header ``x-api-key: <key>``.
- ``GET /auth/health`` -> ``{"healthy": true, "is_logged_in": true}`` when the key works.
- ``POST /mixed_people/api_search``: free (no credits), filters as query parameters,
  up to 100 people per page and 500 pages. Returns no emails and masks last names.
- ``POST /people/bulk_match``: enrichment, up to 10 people per call, ~1 credit per
  person with data (0 when nothing is found). ``matches`` lines up with ``details``,
  ``null`` where nobody matched. Top-level ``credits_consumed``.

So: search (free), drop people we already have, then pay to enrich only new ones.
"""

import math
from collections.abc import Collection
from typing import Any

from app.models.enums import EmailStatus
from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.http import ProviderAuthError, ProviderError, ProviderHTTP, ProviderOutOfCredits

BASE_URL = "https://api.apollo.io/api/v1"
PER_PAGE = 100
MAX_PAGE = 500  # Apollo shows at most 500 pages x 100 people per search
ENRICH_BATCH = 10
REF_PREFIX = "apollo:"

# Our seniority levels (services.scoring.SENIORITIES) -> Apollo's person_seniorities values.
SENIORITY_MAP: dict[str, tuple[str, ...]] = {
    "c_suite": ("c_suite", "owner", "founder", "partner"),
    "vp": ("vp",),
    "head": ("head",),
    "director": ("director",),
    "manager": ("manager",),
    "senior": ("senior",),
    "entry": ("entry", "intern"),
}
# Apollo's search filter values for email status; only "verified" is trusted as valid.
_VERIFIED = "verified"


def ref_for(person_id: str) -> str:
    return f"{REF_PREFIX}{person_id}"


def search_params(profile: ClientProfile, page: int) -> dict[str, Any]:
    params: dict[str, Any] = {"page": page, "per_page": PER_PAGE}
    if profile.titles:
        params["person_titles[]"] = profile.titles
    seniorities = [
        value for level in profile.seniorities for value in SENIORITY_MAP.get(level.casefold(), ())
    ]
    if seniorities:
        params["person_seniorities[]"] = list(dict.fromkeys(seniorities))
    if profile.locations:
        params["person_locations[]"] = profile.locations
    if profile.industries:
        # Apollo matches its own lowercase industry names exactly.
        params["organization_industries[]"] = [i.casefold() for i in profile.industries]
    if profile.company_size_min is not None or profile.company_size_max is not None:
        low = profile.company_size_min or 1
        high = profile.company_size_max or 1_000_000
        params["organization_num_employees_ranges[]"] = [f"{low},{high}"]
    return params


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _email(person: dict[str, Any]) -> tuple[str | None, EmailStatus]:
    email = _text(person.get("email"))
    # Apollo has used a placeholder for emails that are not unlocked.
    if not email or email.startswith("email_not_unlocked"):
        return None, EmailStatus.UNKNOWN
    status = EmailStatus.VALID if person.get("email_status") == _VERIFIED else EmailStatus.UNKNOWN
    return email, status


def lead_from_match(person: dict[str, Any]) -> RawLead:
    org: dict[str, Any] = person.get("organization") or {}
    email, email_status = _email(person)
    location = ", ".join(
        p for p in (_text(person.get(k)) for k in ("city", "state", "country")) if p
    )
    size = org.get("estimated_num_employees")
    return RawLead(
        source_ref=ref_for(str(person["id"])),
        first_name=_text(person.get("first_name")),
        last_name=_text(person.get("last_name")),
        title=_text(person.get("title")),
        company_name=_text(org.get("name")),
        company_domain=_text(org.get("primary_domain")) or _text(org.get("website_url")),
        email=email,
        email_status=email_status,
        linkedin_url=_text(person.get("linkedin_url")),
        seniority=_text(person.get("seniority")),
        industry=_text(org.get("industry")),
        company_size=size if isinstance(size, int) and size > 0 else None,
        location=location or None,
    )


class ApolloClient:
    name = "apollo"

    def __init__(self, api_key: str, http: ProviderHTTP | None = None) -> None:
        self._http = http or ProviderHTTP(self.name, BASE_URL, {"x-api-key": api_key})

    async def check_credentials(self) -> bool:
        try:
            response = await self._http.request("GET", "/auth/health")
        except ProviderAuthError:
            return False
        data: dict[str, Any] = response.json()
        return data.get("healthy") is True and data.get("is_logged_in") is True

    async def search_page(self, profile: ClientProfile, page: int) -> tuple[list[str], int]:
        """Person ids on one search page, and Apollo's total match count. Free."""
        data: dict[str, Any] = (
            await self._http.request(
                "POST", "/mixed_people/api_search", params=search_params(profile, page)
            )
        ).json()
        ids = [str(p["id"]) for p in data.get("people") or [] if p.get("id")]
        return ids, int(data.get("total_entries") or 0)

    async def enrich(self, person_ids: list[str]) -> tuple[list[RawLead], int]:
        """Enrich up to 10 people. Returns the matches and the credits spent."""
        assert len(person_ids) <= ENRICH_BATCH
        try:
            data: dict[str, Any] = (
                await self._http.request(
                    "POST",
                    "/people/bulk_match",
                    params={"reveal_personal_emails": "false", "reveal_phone_number": "false"},
                    json={"details": [{"id": pid} for pid in person_ids]},
                )
            ).json()
        except ProviderError as exc:
            if type(exc) is ProviderError and (
                exc.status_code == 402 or "credit" in str(exc).casefold()
            ):
                raise ProviderOutOfCredits(self.name, str(exc), exc.status_code) from exc
            raise
        leads = [lead_from_match(m) for m in data.get("matches") or [] if m and m.get("id")]
        credits = math.ceil(float(data.get("credits_consumed") or 0))
        return leads, credits

    async def search(
        self,
        client: ClientProfile,
        limit: int,
        *,
        start_page: int = 1,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        result = SourcingResult(next_page=max(start_page, 1))
        page = max(start_page, 1)
        seen: set[str] = set()
        while len(result.leads) < limit:
            if page > MAX_PAGE:
                result.next_page = None
                break
            ids, total = await self.search_page(client, page)
            result.total_available = total
            fresh = [i for i in ids if ref_for(i) not in exclude_refs and i not in seen]
            take = fresh[: limit - len(result.leads)]
            seen.update(take)
            try:
                for start in range(0, len(take), ENRICH_BATCH):
                    leads, credits = await self.enrich(take[start : start + ENRICH_BATCH])
                    result.leads.extend(leads)
                    result.credits_used += credits
            except ProviderError as exc:
                # Keep what was already paid for; the next run resumes on this page.
                result.error = str(exc)
                result.out_of_credits = isinstance(exc, ProviderOutOfCredits)
                result.next_page = page
                break
            if len(take) < len(fresh):
                result.next_page = page  # this page still has people we have not taken
                break
            if len(ids) < PER_PAGE or page * PER_PAGE >= total:
                result.next_page = None  # no more results for this search
                break
            page += 1
            result.next_page = page
        return result
