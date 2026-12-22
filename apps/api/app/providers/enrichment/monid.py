"""Monid adapter: one key and one balance for many data providers. Docs: https://docs.monid.ai

- ``GET /v1/wallet/balance``: free; used to check a key (401 for a bad one).
- ``POST /v1/run`` ``{provider, endpoint, input: {queryParams | body}}``: a paid call. A quick
  provider answers 200 with ``output``; a slow one answers 202 with ``runId``, then
  ``GET /v1/runs/{runId}`` until ``status`` is COMPLETED or FAILED. A provider's own error
  (``providerResponse.httpStatus`` >= 400) is not charged.

Endpoints used (prices per call, as Monid lists them):
- ``anyapi /company_enrichment.aviato_funding_rounds`` (body ``{domain}`` or
  ``{linkedinUrl}``), $0.012: rounds with date, amount and investors.
- ``litescrape /linkedin/company-posts`` (query ``{company: slug, limit}``), $0.00015.
- ``apify /harvestapi/linkedin-job-search`` (body ``{searchQueries, locations, company,
  maxItems}``), $0.001 + $0.001 per job: LinkedIn jobs filtered by employer (company page
  URL or name) in one country. A list of jobs (``title``, ``linkedinUrl``, ``postedDate``,
  ``company.name``/``website``); only the lead's company is kept (``same_company``).
- ``anymailfinder /find-email/person`` (body: name + domain, or ``linkedin_url``), $0.0195
  only when found: a work email checked live over SMTP (``valid_email``).
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx

from app.providers.http import (
    ProviderError,
    ProviderHTTP,
    ProviderOutOfCredits,
    ProviderUnavailable,
)

BASE_URL = "https://api.monid.ai"
NAME = "monid"
# Litescrape may spend up to 50 s on a call before Monid answers.
TIMEOUT = httpx.Timeout(70.0, connect=10.0)
POLL_INTERVAL_S = 3.0
POLL_LIMIT_S = 150.0

FUNDING = ("anyapi", "/company_enrichment.aviato_funding_rounds")
POSTS = ("litescrape", "/linkedin/company-posts")
JOBS = ("apify", "/harvestapi/linkedin-job-search")
JOBS_MAX = 5
EMAIL = ("anymailfinder", "/find-email/person")
TECH = ("dataforseo", "/domain/domain-technologies")
NEWS = ("context.dev", "/news/search")
NEWS_MAX = 10  # billed per 10 articles
NEWS_MIN_CONFIDENCE = 0.7
COMPANY_PAGE = ("litescrape", "/linkedin/company")
REACTIONS = ("anyapi", "/linkedin.post_reactions")
COMMENTS = ("anyapi", "/linkedin.post_comments")
ENGAGERS_MAX = 100  # people per post, per call
# AnyAPI picks the cheapest source under this cap (a per-call source, ~$0.0025 for up to
# 100 people) and fails over; uncapped it could bill per person (up to $0.24 a post).
ENGAGERS_MAX_COST = Decimal("0.005")
LIST_PRICE = {
    FUNDING: Decimal("0.012"),
    POSTS: Decimal("0.00015"),
    JOBS: Decimal("0.001") * (JOBS_MAX + 1),
    EMAIL: Decimal("0.0195"),
    TECH: Decimal("0.012"),
    NEWS: Decimal("0.002"),
    COMPANY_PAGE: Decimal("0.00015"),
    REACTIONS: ENGAGERS_MAX_COST,
    COMMENTS: ENGAGERS_MAX_COST,
}

_COMPANY_SLUG_RE = re.compile(r"linkedin\.com/company/([a-zA-Z0-9][a-zA-Z0-9-]{0,99})", re.I)

Sleep = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class RunResult:
    output: Any
    cost_usd: Decimal


@dataclass(frozen=True)
class FundingRound:
    name: str | None
    stage: str | None
    amount_usd: float | None
    announced: datetime | None
    lead_investors: list[str]


@dataclass(frozen=True)
class JobPost:
    title: str
    url: str | None
    posted: datetime | None
    company: str | None = None
    company_website: str | None = None


@dataclass(frozen=True)
class CompanyJobs:
    posts: list[JobPost]
    total: int | None  # at least this many open roles (the posts kept), when > 0


@dataclass(frozen=True)
class CompanyPost:
    text: str
    url: str | None
    published: datetime | None


@dataclass(frozen=True)
class Technology:
    category: str  # "<group>.<category>", e.g. "marketing.crm"
    name: str


@dataclass(frozen=True)
class NewsArticle:
    title: str
    url: str | None
    published: datetime | None


@dataclass(frozen=True)
class CompanyPage:
    name: str | None
    website: str | None
    followers: int | None


@dataclass(frozen=True)
class Engager:
    """Someone who reacted to or commented on a post."""

    name: str
    profile_url: str
    headline: str | None
    comment: str | None = None  # the comment text; None for a reaction


def company_slug(url: str | None) -> str | None:
    """The page name in a LinkedIn company URL, e.g. ``acme-inc``; None for other URLs."""
    match = _COMPANY_SLUG_RE.search(url or "")
    return match.group(1) if match else None


def _money(value: Any) -> Decimal | None:
    """A Monid money field: ``{"value": 0.01}``, ``{"amount": {"value": 0.01}}`` or a number."""
    if isinstance(value, dict):
        inner = value.get("value", value.get("amount"))
        return _money(inner)
    if isinstance(value, int | float | str):
        try:
            return Decimal(str(value))
        except ArithmeticError:
            return None
    return None


def _when(value: Any) -> datetime | None:
    """Epoch seconds (or ms) or an ISO-8601 string, as UTC; None when unreadable."""
    if isinstance(value, int | float) and value > 0:
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, UTC)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def _names(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            out.append(name.strip())
    return out


def _find_list(output: Any, key: str) -> list[Any]:
    """``output[key]`` or ``output["data"][key]``: providers nest results differently."""
    for holder in (output, output.get("data") if isinstance(output, dict) else None):
        if isinstance(holder, dict) and isinstance(holder.get(key), list):
            return list(holder[key])
    return []


def parse_funding_rounds(output: Any) -> list[FundingRound]:
    rounds = []
    for row in _find_list(output, "fundingRounds"):
        if not isinstance(row, dict):
            continue
        amount = row.get("amountUsd")
        rounds.append(
            FundingRound(
                name=row.get("name") if isinstance(row.get("name"), str) else None,
                stage=row.get("stage") if isinstance(row.get("stage"), str) else None,
                amount_usd=float(amount) if isinstance(amount, int | float) and amount else None,
                announced=_when(row.get("announcedUtc")),
                lead_investors=_names(row.get("leadCompanyInvestors"))
                + _names(row.get("leadPersonInvestors")),
            )
        )
    return rounds


def _first(row: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if row.get(key) not in (None, ""):
            return row[key]
    return None


def parse_jobs(output: Any) -> CompanyJobs:
    rows: list[Any] = list(output) if isinstance(output, list) else []
    for key in ("jobs", "job_posts", "results", "items", "data"):
        if rows:
            break
        rows = _find_list(output, key)
    posts = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = _first(row, "title", "job_title", "name")
        if not isinstance(title, str) or not title.strip():
            continue
        if row.get("closedAt"):
            continue
        url = _first(row, "linkedinUrl", "url", "link", "job_url")
        company = _first(row, "company", "company_name", "companyName")
        website = None
        if isinstance(company, dict):
            website = company.get("website")
            company = company.get("name")
        posts.append(
            JobPost(
                title=" ".join(title.split()),
                url=url if isinstance(url, str) else None,
                posted=_when(
                    _first(row, "postedDate", "date", "posted_at", "date_posted", "published_at")
                ),
                company=company if isinstance(company, str) else None,
                company_website=website if isinstance(website, str) else None,
            )
        )
    return CompanyJobs(posts, len(posts) or None)


_LEGAL_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|ltd|limited|plc|gmbh|ag|ab|as|oy|sa|sas|srl|spa|bv|nv|"
    r"sp z o o|co|corp|corporation|company|group|holding|holdings)\b"
)


def _company_key(name: str) -> str:
    key = re.sub(r"\(.*?\)", " ", name.casefold())
    key = re.sub(r"[^a-z0-9]+", " ", key)
    return " ".join(_LEGAL_SUFFIX.sub(" ", key).split())


def same_company(a: str | None, b: str | None) -> bool:
    """``Trafilea`` = ``Trafilea Tech Inc.``? Equal names without legal suffixes, or one
    starting with the other (5+ letters), so a namesake is not taken for the lead's."""
    if not a or not b:
        return False
    ka, kb = _company_key(a), _company_key(b)
    if not ka or not kb:
        return False
    short, long = sorted((ka, kb), key=len)
    return ka == kb or (len(short) >= 5 and long.startswith(short + " "))


def parse_email(output: Any) -> str | None:
    """The verified address only (``valid_email``); a guessed one is never used."""
    for holder in (output, output.get("data") if isinstance(output, dict) else None):
        if isinstance(holder, dict) and isinstance(holder.get("valid_email"), str):
            email = holder["valid_email"].strip()
            return email or None
    return None


def parse_technologies(output: Any) -> list[Technology]:
    """The technology tree of DataForSEO's domain lookup, flattened in its order."""
    items = output if isinstance(output, list) else [output]
    found: list[Technology] = []
    for item in items:
        tree = item.get("technologies") if isinstance(item, dict) else None
        if not isinstance(tree, dict):
            continue
        for group, cats in tree.items():
            if not isinstance(cats, dict):
                continue
            for cat, names in cats.items():
                for name in names if isinstance(names, list) else []:
                    if isinstance(name, str) and name.strip():
                        found.append(Technology(f"{group}.{cat}", name.strip()))
    return found


def parse_news(output: Any) -> list[NewsArticle]:
    """Articles that are mainly about the company, newest first as returned."""
    found: list[NewsArticle] = []
    for row in _find_list(output, "data"):
        if not isinstance(row, dict) or not str(row.get("title") or "").strip():
            continue
        raw_match = row.get("match")
        match: dict[str, Any] = raw_match if isinstance(raw_match, dict) else {}
        confidence = match.get("confidence")
        if match.get("level") not in (None, "primary"):
            continue
        if isinstance(confidence, int | float) and confidence < NEWS_MIN_CONFIDENCE:
            continue
        url = row.get("url")
        found.append(
            NewsArticle(
                title=" ".join(str(row["title"]).split()),
                url=url if isinstance(url, str) and url.startswith("http") else None,
                published=_when(row.get("published_at")),
            )
        )
    return found


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.replace(",", "").strip().isdigit():
        return int(value.replace(",", "").strip())
    return None


def parse_company_page(output: Any) -> CompanyPage | None:
    data = output.get("data") if isinstance(output, dict) else None
    row = data if isinstance(data, dict) else output
    if isinstance(row, dict) and isinstance(row.get("company"), dict):
        row = row["company"]
    if not isinstance(row, dict):
        return None
    name = _first(row, "name", "company_name", "title")
    website = _first(row, "website", "website_url", "websiteUrl", "url_website")
    followers = _int(_first(row, "followers", "follower_count", "followers_count", "followerCount"))
    if not name and not website:
        return None
    return CompanyPage(
        name=str(name).strip() if name else None,
        website=str(website).strip() if website else None,
        followers=followers,
    )


def _profile_url(value: Any) -> str | None:
    if isinstance(value, str) and "linkedin.com/in/" in value:
        return value.split("?")[0]
    return None


def parse_engagers(output: Any, *, comments: bool = False) -> list[Engager]:
    """People in AnyAPI's ``output.data.items[]``; each item has an ``actor``. Only
    personal profiles count (a company page reacting is skipped)."""
    found: list[Engager] = []
    for item in _find_list(output, "items"):
        if not isinstance(item, dict):
            continue
        raw_actor = item.get("actor")
        actor: dict[str, Any] = raw_actor if isinstance(raw_actor, dict) else item
        url = _profile_url(
            _first(actor, "url", "profileUrl", "profile_url", "linkedinUrl", "linkedin_url")
        )
        name = _first(actor, "name", "fullName", "full_name")
        if not name:
            name = " ".join(str(p) for p in (actor.get("firstName"), actor.get("lastName")) if p)
        if not url or not name:
            continue
        headline = _first(actor, "headline", "position", "title", "jobTitle", "occupation")
        text = _first(item, "commentary", "text", "comment") if comments else None
        found.append(
            Engager(
                name=" ".join(str(name).split()),
                profile_url=url,
                headline=" ".join(str(headline).split()) if headline else None,
                comment=str(text).strip() if text else None,
            )
        )
    return found


def parse_posts(output: Any) -> list[CompanyPost]:
    posts = []
    for row in _find_list(output, "posts"):
        if not isinstance(row, dict):
            continue
        text = row.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        url = row.get("url")
        posts.append(
            CompanyPost(
                text=" ".join(text.split()),
                url=url if isinstance(url, str) and url else None,
                published=_when(row.get("published_at")),
            )
        )
    return posts


class MonidClient:
    name = NAME

    def __init__(
        self, api_key: str, http: ProviderHTTP | None = None, sleep: Sleep | None = None
    ) -> None:
        self._http = http or ProviderHTTP(
            NAME, BASE_URL, {"Authorization": f"Bearer {api_key}"}, timeout=TIMEOUT
        )
        self._sleep = sleep or asyncio.sleep

    async def check_credentials(self) -> bool:
        try:
            data = (await self._http.request("GET", "/v1/wallet/balance")).json()
        except ProviderError as exc:
            if exc.status_code in (401, 403):
                return False
            raise
        return isinstance(data, dict) and "balance" in data

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self._http.request(method, path, **kwargs)
        except ProviderError as exc:
            if exc.status_code == 402:
                raise ProviderOutOfCredits(NAME, "the Monid balance is empty") from None
            raise
        data = response.json()
        if not isinstance(data, dict):
            raise ProviderError(NAME, "unexpected response")
        data["_http_status"] = response.status_code
        return data

    async def run(self, provider: str, endpoint: str, data_input: dict[str, Any]) -> RunResult:
        data = await self._request(
            "POST",
            "/v1/run",
            json={"provider": provider, "endpoint": endpoint, "input": data_input},
        )
        waited = 0.0
        while data.get("status") in ("READY", "RUNNING") or data["_http_status"] == 202:
            run_id = data.get("runId")
            if not run_id or waited >= POLL_LIMIT_S:
                raise ProviderUnavailable(NAME, f"{provider} {endpoint} did not finish in time")
            await self._sleep(POLL_INTERVAL_S)
            waited += POLL_INTERVAL_S
            data = await self._request("GET", f"/v1/runs/{run_id}")
        if data.get("status") == "FAILED":
            raise ProviderUnavailable(NAME, f"{provider} {endpoint} failed at Monid")
        upstream = (data.get("providerResponse") or {}).get("httpStatus")
        if isinstance(upstream, int) and upstream >= 400:
            # Not charged. 404: the provider has nothing for this company.
            raise ProviderError(NAME, f"{provider} {endpoint}: HTTP {upstream}", upstream)
        cost = _money(data.get("cost"))
        if cost is None:
            cost = LIST_PRICE.get((provider, endpoint), Decimal(0))
        return RunResult(data.get("output"), cost)

    async def technologies(self, domain: str) -> tuple[list[Technology], Decimal]:
        result = await self.run(*TECH, {"body": {"target": domain}})
        return parse_technologies(result.output), result.cost_usd

    async def company_news(
        self, since: datetime, *, domain: str | None = None, company_name: str | None = None
    ) -> tuple[list[NewsArticle], Decimal]:
        """Recent editorial coverage and press releases about one company."""
        entity = (
            {"type": "domain", "domain": domain}
            if domain
            else {"type": "name", "name": company_name or ""}
        )
        body = {
            "searchBy": {"type": "entity", "entity": entity},
            "filterBy": {
                "articleType": ["editorial", "press_release"],
                "date": {"from": int(since.timestamp() * 1000)},
            },
            # Most relevant first: the newest are often passing mentions.
            "sortBy": {"type": "relevance"},
            "limit": NEWS_MAX,
        }
        result = await self.run(*NEWS, {"body": body})
        return parse_news(result.output), result.cost_usd

    async def company_page(self, slug: str) -> tuple[CompanyPage | None, Decimal]:
        result = await self.run(*COMPANY_PAGE, {"queryParams": {"company": slug}})
        return parse_company_page(result.output), result.cost_usd

    async def post_engagers(
        self, post_url: str, *, comments: bool
    ) -> tuple[list[Engager], Decimal]:
        """People who reacted to (or commented on) one post, up to ENGAGERS_MAX."""
        body = {"url": post_url, "limit": ENGAGERS_MAX, "max_cost_usd": float(ENGAGERS_MAX_COST)}
        result = await self.run(*(COMMENTS if comments else REACTIONS), {"body": body})
        return parse_engagers(result.output, comments=comments), result.cost_usd

    async def funding_rounds(self, domain: str) -> tuple[list[FundingRound], Decimal]:
        result = await self.run(*FUNDING, {"body": {"domain": domain}})
        return parse_funding_rounds(result.output), result.cost_usd

    async def company_posts(self, slug: str, limit: int = 5) -> tuple[list[CompanyPost], Decimal]:
        result = await self.run(*POSTS, {"queryParams": {"company": slug, "limit": limit}})
        return parse_posts(result.output), result.cost_usd

    async def company_jobs(
        self,
        company_name: str,
        country: str,
        *,
        company_url: str | None = None,
        domain: str | None = None,
    ) -> tuple[CompanyJobs, Decimal]:
        """Up to JOBS_MAX open LinkedIn jobs of the company in ``country``; a job of
        another employer (a namesake) is dropped."""
        body = {
            "searchQueries": [company_name],
            "locations": [country],
            "company": [company_url or company_name],
            "maxItems": JOBS_MAX,
        }
        result = await self.run(*JOBS, {"body": body})
        found = parse_jobs(result.output)
        posts = [
            p
            for p in found.posts
            if same_company(p.company, company_name)
            or (domain and p.company_website and domain in p.company_website.casefold())
        ]
        return CompanyJobs(posts, len(posts) or None), result.cost_usd

    async def find_email(
        self,
        *,
        first_name: str | None,
        last_name: str | None,
        domain: str | None,
        linkedin_url: str | None,
        company_name: str | None = None,
    ) -> tuple[str | None, Decimal]:
        """A verified work email, by name and company (domain, else name; the finder
        resolves a name to a domain), else by LinkedIn profile."""
        if first_name and last_name and (domain or company_name):
            body = {"first_name": first_name, "last_name": last_name}
            body |= {"domain": domain} if domain else {"company_name": company_name or ""}
        elif linkedin_url:
            body = {"linkedin_url": linkedin_url}
        else:
            return None, Decimal(0)
        result = await self.run(*EMAIL, {"body": body})
        email = parse_email(result.output)
        # Billed only when found; Monid's own cost, when given, wins.
        return email, result.cost_usd if email else Decimal(0)
