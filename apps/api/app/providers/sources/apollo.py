"""Apollo adapter (lead source). Docs: https://docs.apollo.io/ (checked 2026-12-17).

- Base URL ``https://api.apollo.io/api/v1``, header ``x-api-key: <key>``.
- ``GET /auth/health`` -> ``{"healthy": true, "is_logged_in": true}`` when the key works.
- ``POST /mixed_people/api_search``: free (no credits), filters as query parameters,
  up to 100 people per page and 500 pages. Returns no emails and masks last names.
- ``POST /people/bulk_match``: enrichment, up to 10 people per call, ~1 credit per
  person with data (0 when nothing is found). ``matches`` lines up with ``details``,
  ``null`` where nobody matched. Top-level ``credits_consumed``.
- Hiring signal (checked 2026-12-21): the people search filters on the employer's active
  job posts (``q_organization_job_titles[]``, ``organization_job_posted_at_range[min]``,
  ``organization_num_jobs_range[min]``), still free. ``GET
  /organizations/{id}/job_postings``: 1 credit per page; each post has ``title``,
  ``url``, ``posted_at``. Used once per company, to tell the lead which role is open.
- Funding signal: the people search has no funding filter, so ``POST
  /mixed_companies/search`` (1 credit per page of up to 100 companies) finds companies
  by ``latest_funding_date_range[min]`` / ``latest_funding_amount_range[min]``, then the
  people search runs on their ``organization_ids[]`` (free). The source cursor then
  counts company pages, and a page is searched again (free) until its people run out.
- Tech stack signal: the people search filters on ``currently_using_any_of_technology_uids[]``
  and ``currently_not_using_any_of_technology_uids[]`` (free). Apollo ids are the tool's
  name in lowercase with ``_`` for spaces and dots (``tech_uid``). A lead is told "Uses X"
  only when its company's technologies (from enrichment) name a wanted tool.
- New executive signal: there is no search filter for time in role; enrichment returns
  ``employment_history`` (``current``, ``start_date``, ``title``). A director-level or
  higher lead whose current role started in the last ``NEW_ROLE_DAYS`` is told "New in
  role". Free: the data comes with the enrichment already paid for.

So: search (free), drop people we already have, then pay to enrich only new ones.
"""

import math
import re
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.models.enums import EmailStatus
from app.providers.base import ClientProfile, RawLead, SourcingResult
from app.providers.http import ProviderAuthError, ProviderError, ProviderHTTP, ProviderOutOfCredits

BASE_URL = "https://api.apollo.io/api/v1"
PER_PAGE = 100
MAX_PAGE = 500  # Apollo shows at most 500 pages x 100 people per search
ENRICH_BATCH = 10
ORG_PER_PAGE = 100
JOB_POSTS_PER_PAGE = 50
NEW_ROLE_DAYS = 90
# Seniorities (Apollo's) for which a new role is worth mentioning: they decide on buying.
EXECUTIVE_SENIORITIES = {
    "c_suite",
    "vp",
    "head",
    "director",
}  # one page per company: 1 credit, plenty to find the role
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


def tech_uid(name: str) -> str:
    """Apollo's technology id for a tool name: "Google Analytics" -> "google_analytics"."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().casefold()).strip("_")


def tech_signal(technologies: list[str], wanted: list[str]) -> dict[str, Any] | None:
    """ "Uses X" for the first wanted tool the company is known to use; None otherwise."""
    have = {tech_uid(t): t for t in technologies if t}
    for name in wanted:
        if (found := have.get(tech_uid(name))) is not None:
            return {"kind": "tech", "text": f"Uses {found}", "date": None, "url": None}
    return None


def role_start(person: dict[str, Any]) -> str | None:
    """The start date (YYYY-MM-DD, or less precise) of the person's current job."""
    for job in person.get("employment_history") or []:
        if isinstance(job, dict) and job.get("current") and (start := _text(job.get("start_date"))):
            return start[:10]
    return None


def new_role_signal(lead: RawLead, today: date) -> dict[str, Any] | None:
    """ "New in role: <title>" for an executive who started in the last NEW_ROLE_DAYS."""
    if not lead.role_started or (lead.seniority or "").casefold() not in EXECUTIVE_SENIORITIES:
        return None
    try:
        started = date.fromisoformat(lead.role_started[:10])
    except ValueError:
        return None  # a month or year only: too vague to say "new"
    if not today - timedelta(days=NEW_ROLE_DAYS) <= started <= today:
        return None
    return {
        "kind": "new_role",
        "text": f"New in role: {lead.title}" if lead.title else "New in role",
        "date": started.isoformat(),
        "url": None,
    }


def _company_filters(profile: ClientProfile) -> dict[str, Any]:
    params: dict[str, Any] = {}
    if profile.industries:
        # Apollo matches its own lowercase industry names exactly.
        params["organization_industries[]"] = [i.casefold() for i in profile.industries]
    if profile.company_size_min is not None or profile.company_size_max is not None:
        low = profile.company_size_min or 1
        high = profile.company_size_max or 1_000_000
        params["organization_num_employees_ranges[]"] = [f"{low},{high}"]
    return params


def company_search_params(
    profile: ClientProfile, page: int, *, today: date | None = None
) -> dict[str, Any]:
    """Companies that raised money recently (and fit the ICP's company filters)."""
    params: dict[str, Any] = {"page": page, "per_page": ORG_PER_PAGE, **_company_filters(profile)}
    if profile.funding_within_days:
        since = (today or datetime.now(UTC).date()) - timedelta(days=profile.funding_within_days)
        params["latest_funding_date_range[min]"] = since.isoformat()
    if profile.funding_min_amount:
        params["latest_funding_amount_range[min]"] = profile.funding_min_amount
    return params


def funding_signal(org: dict[str, Any]) -> dict[str, Any]:
    """The company's latest round as a LeadSignal dict. The search filter already says it
    raised money in the window; the stage and date are added when Apollo has them."""
    stage = _text(org.get("latest_funding_stage"))
    if stage and "not specified" in stage.casefold():
        stage = None
    return {
        "kind": "funding",
        "text": f"Raised {stage}" if stage else "Raised new funding",
        "date": (_text(org.get("latest_funding_round_date")) or "")[:10] or None,
        "url": None,
    }


def search_params(
    profile: ClientProfile,
    page: int,
    *,
    today: date | None = None,
    organization_ids: list[str] | None = None,
    organization_domains: list[str] | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {"page": page, "per_page": PER_PAGE}
    if organization_ids:
        params["organization_ids[]"] = organization_ids
    if organization_domains:
        params["q_organization_domains_list[]"] = organization_domains
    if profile.titles:
        params["person_titles[]"] = profile.titles
    seniorities = [
        value for level in profile.seniorities for value in SENIORITY_MAP.get(level.casefold(), ())
    ]
    if seniorities:
        params["person_seniorities[]"] = list(dict.fromkeys(seniorities))
    if profile.locations:
        params["person_locations[]"] = profile.locations
    if not organization_ids:  # the companies were already chosen with these filters
        params.update(_company_filters(profile))
    if profile.tech_uses_any:
        params["currently_using_any_of_technology_uids[]"] = [
            tech_uid(t) for t in profile.tech_uses_any
        ]
    if profile.tech_not_using:
        params["currently_not_using_any_of_technology_uids[]"] = [
            tech_uid(t) for t in profile.tech_not_using
        ]
    if profile.hiring_job_titles:
        params["q_organization_job_titles[]"] = profile.hiring_job_titles
        if profile.hiring_within_days:
            since = (today or datetime.now(UTC).date()) - timedelta(days=profile.hiring_within_days)
            params["organization_job_posted_at_range[min]"] = since.isoformat()
        if profile.hiring_min_jobs and profile.hiring_min_jobs > 1:
            params["organization_num_jobs_range[min]"] = profile.hiring_min_jobs
    return params


def hiring_signal(
    posts: list[dict[str, Any]], job_titles: list[str], since: date | None
) -> dict[str, Any] | None:
    """The newest open post whose title contains one of the roles (in the window), as a
    LeadSignal dict; None when no post matches, so nothing is claimed."""
    wanted = [t.casefold() for t in job_titles if t.strip()]
    best: tuple[str, dict[str, Any]] | None = None
    for post in posts:
        title = _text(post.get("title"))
        if not title or not any(w in title.casefold() for w in wanted):
            continue
        posted = (_text(post.get("posted_at")) or "")[:10]
        if since is not None and posted and posted < since.isoformat():
            continue
        if best is None or posted > best[0]:
            best = (posted, post)
    if best is None:
        return None
    posted, post = best
    return {
        "kind": "hiring",
        "text": f"Hiring: {_text(post.get('title'))}",
        "date": posted or None,
        "url": _text(post.get("url")),
    }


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
        organization_id=_text(str(org["id"])) if org.get("id") else None,
        company_linkedin_url=_text(org.get("linkedin_url")),
        technologies=_technologies(org),
        role_started=role_start(person),
    )


def _technologies(org: dict[str, Any]) -> list[str]:
    names = org.get("technology_names")
    if not isinstance(names, list):
        names = [
            t.get("name") for t in org.get("current_technologies") or [] if isinstance(t, dict)
        ]
    return [n.strip() for n in names if isinstance(n, str) and n.strip()]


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

    async def search_page(
        self,
        profile: ClientProfile,
        page: int,
        organization_ids: list[str] | None = None,
        organization_domains: list[str] | None = None,
    ) -> tuple[list[str], int]:
        """Person ids on one search page, and Apollo's total match count. Free."""
        params = search_params(
            profile,
            page,
            organization_ids=organization_ids,
            organization_domains=organization_domains,
        )
        data: dict[str, Any] = (
            await self._http.request("POST", "/mixed_people/api_search", params=params)
        ).json()
        ids = [str(p["id"]) for p in data.get("people") or [] if p.get("id")]
        return ids, int(data.get("total_entries") or 0)

    async def enrich(self, person_ids: list[str]) -> tuple[list[RawLead], int]:
        """Enrich up to 10 people. Returns the matches and the credits spent."""
        assert len(person_ids) <= ENRICH_BATCH
        return await self._bulk_match([{"id": pid} for pid in person_ids])

    async def match_linkedin(self, profile_urls: list[str]) -> tuple[list[RawLead], int]:
        """Enrich up to 10 people by their LinkedIn profile URL (~1 credit per match)."""
        assert len(profile_urls) <= ENRICH_BATCH
        return await self._bulk_match([{"linkedin_url": url} for url in profile_urls])

    async def _bulk_match(self, details: list[dict[str, str]]) -> tuple[list[RawLead], int]:
        try:
            data: dict[str, Any] = (
                await self._http.request(
                    "POST",
                    "/people/bulk_match",
                    params={"reveal_personal_emails": "false", "reveal_phone_number": "false"},
                    json={"details": details},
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

    async def funded_companies(
        self, profile: ClientProfile, page: int
    ) -> tuple[dict[str, dict[str, Any]], int]:
        """One page of recently funded companies: {organization id: funding signal}, and
        the total match count. 1 credit."""
        data: dict[str, Any] = (
            await self._http.request(
                "POST", "/mixed_companies/search", params=company_search_params(profile, page)
            )
        ).json()
        orgs = {
            str(o["id"]): funding_signal(o) for o in data.get("organizations") or [] if o.get("id")
        }
        total = (data.get("pagination") or {}).get("total_entries") or data.get("total_entries")
        return orgs, int(total or 0)

    async def job_posts(self, organization_id: str) -> list[dict[str, Any]]:
        """One page of the company's open job posts (1 credit)."""
        data: dict[str, Any] = (
            await self._http.request(
                "GET",
                f"/organizations/{organization_id}/job_postings",
                params={"page": 1, "per_page": JOB_POSTS_PER_PAGE},
            )
        ).json()
        return list(data.get("organization_job_postings") or [])

    async def add_hiring_signals(self, client: ClientProfile, result: SourcingResult) -> None:
        """Tell each new lead which matching role its company has open: one look-up per
        company. Best effort: a failed look-up leaves the lead without a signal."""
        if not client.hiring_job_titles:
            return
        since = (
            datetime.now(UTC).date() - timedelta(days=client.hiring_within_days)
            if client.hiring_within_days
            else None
        )
        found: dict[str, dict[str, Any] | None] = {}
        for lead in result.leads:
            org = lead.organization_id
            if not org:
                continue
            if org not in found:
                try:
                    posts = await self.job_posts(org)
                except ProviderError:
                    found[org] = None
                    continue
                result.credits_used += 1
                found[org] = hiring_signal(posts, client.hiring_job_titles, since)
            if (signal := found[org]) is not None:
                lead.signals = [*lead.signals, signal]

    async def search(
        self,
        client: ClientProfile,
        limit: int,
        *,
        start_page: int = 1,
        exclude_refs: Collection[str] = (),
    ) -> SourcingResult:
        if client.funding_within_days:
            result = await self._search_funded(client, limit, start_page, exclude_refs)
        else:
            result = await self._search_people(client, limit, start_page, exclude_refs)
        today = datetime.now(UTC).date()
        for lead in result.leads:
            if signal := new_role_signal(lead, today):
                lead.signals = [*lead.signals, signal]
        if client.tech_uses_any:
            for lead in result.leads:
                if signal := tech_signal(lead.technologies, client.tech_uses_any):
                    lead.signals = [*lead.signals, signal]
        await self.add_hiring_signals(client, result)
        return result

    async def people_at(
        self, profile: ClientProfile, domain: str, limit: int, exclude_refs: Collection[str] = ()
    ) -> SourcingResult:
        """Up to ``limit`` people at the company with ``domain`` who match the person
        filters of ``profile`` (titles, seniorities); company filters are not applied."""
        people_only = ClientProfile(titles=profile.titles, seniorities=profile.seniorities)
        return await self._search_people(
            people_only, limit, 1, exclude_refs, organization_domains=[domain]
        )

    async def _search_funded(
        self, client: ClientProfile, limit: int, start_page: int, exclude_refs: Collection[str]
    ) -> SourcingResult:
        """Company pages of recently funded companies, then their people. ``next_page``
        is a company page here."""
        result = SourcingResult(next_page=max(start_page, 1))
        page = max(start_page, 1)
        known = set(exclude_refs)
        while len(result.leads) < limit:
            orgs, total = await self.funded_companies(client, page)
            result.credits_used += 1
            result.total_available = total
            if not orgs:
                result.next_page = None
                break
            part = await self._search_people(
                client, limit - len(result.leads), 1, known, organization_ids=list(orgs)
            )
            for lead in part.leads:
                if lead.organization_id and (signal := orgs.get(lead.organization_id)):
                    lead.signals = [*lead.signals, signal]
            result.leads.extend(part.leads)
            result.credits_used += part.credits_used
            known.update(lead.source_ref for lead in part.leads)
            if part.error is not None or part.next_page is not None:
                # Paid call failed, or these companies still have people: this company
                # page again next time (its people search is free; known people skipped).
                result.error, result.out_of_credits = part.error, part.out_of_credits
                result.next_page = page
                break
            if len(orgs) < ORG_PER_PAGE or page * ORG_PER_PAGE >= total:
                result.next_page = None  # no more funded companies for this search
                break
            page += 1
            result.next_page = page
        return result

    async def _search_people(
        self,
        client: ClientProfile,
        limit: int,
        start_page: int,
        exclude_refs: Collection[str],
        *,
        organization_ids: list[str] | None = None,
        organization_domains: list[str] | None = None,
    ) -> SourcingResult:
        result = SourcingResult(next_page=max(start_page, 1))
        page = max(start_page, 1)
        seen: set[str] = set()
        while len(result.leads) < limit:
            if page > MAX_PAGE:
                result.next_page = None
                break
            ids, total = await self.search_page(
                client, page, organization_ids, organization_domains
            )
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
