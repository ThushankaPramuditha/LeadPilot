"""Vayne adapter: Sales Navigator people searches, cookieless. Docs:
https://www.vayne.io/api-documentation (OpenAPI: /swagger/v1/openapi-en.yaml).

Cookieless orders run on Vayne's own LinkedIn accounts, so no LinkedIn account of ours
is ever used. They need API access and cookieless access (granted on request).

- ``GET /api/credits``: free; checks the key (401 for a bad one).
- ``POST /api/shared_scraping_orders`` ``{search_url, customer_reference, limit}``:
  reserves ``limit x 2`` credits (50 at least); 402 when the balance is too low, 403
  without cookieless access, 409 for a reference already used (the order is returned).
- ``GET /api/shared_scraping_orders/{id}``: ``status`` (completed, failed,
  invalid_cookie and cancelled are final), ``scraped``, ``credits_charged``, and
  ``file_url`` (a CSV) once completed.

No emails: cookieless orders cannot enrich. The Monid email finder fills that in for
qualified leads (services.company_signals).
"""

import csv
import io
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx

from app.providers.base import RawLead
from app.providers.http import (
    ProviderAuthError,
    ProviderError,
    ProviderHTTP,
    ProviderOutOfCredits,
    _ssl_context,
)

BASE_URL = "https://www.vayne.io"
NAME = "vayne"
CREDITS_PER_PROFILE = 2
MIN_CREDITS = 50
MAX_LIMIT = 2500  # a Sales Navigator search shows about 2,500 results at most
NO_COOKIELESS = (
    "cookieless access is not enabled on this Vayne account: request it at "
    "https://www.vayne.io/shared_scrapings"
)
FINAL = frozenset({"completed", "failed", "invalid_cookie", "cancelled"})

_PEOPLE_SEARCH = re.compile(r"^https://(www\.)?linkedin\.com/sales/search/people", re.I)


@dataclass(frozen=True)
class VayneOrder:
    id: str
    status: str
    scraped: int
    total: int | None
    credits_charged: int | None
    file_url: str | None
    error: str | None

    @property
    def final(self) -> bool:
        return self.status in FINAL


def check_search_url(url: str) -> str | None:
    """Why ``url`` cannot be ordered, or None when it can."""
    url = url.strip()
    if not _PEOPLE_SEARCH.match(url):
        return "Paste the URL of a Sales Navigator people search (linkedin.com/sales/search/people)"
    if "savedSearchId" in parse_qs(urlsplit(url).query) or "savedSearchId" in url:
        return "A saved search can't be used: run it and paste the URL of its results"
    return None


def credits_for(limit: int) -> int:
    return max(limit * CREDITS_PER_PROFILE, MIN_CREDITS)


def _order(data: dict[str, Any]) -> VayneOrder:
    inner = data.get("order")
    o: dict[str, Any] = inner if isinstance(inner, dict) else data
    return VayneOrder(
        id=str(o.get("id") or ""),
        status=str(o.get("status") or ""),
        scraped=int(o.get("scraped") or 0),
        total=o.get("total") if isinstance(o.get("total"), int) else None,
        credits_charged=(
            o.get("credits_charged") if isinstance(o.get("credits_charged"), int) else None
        ),
        file_url=o.get("file_url") or None,
        error=o.get("error_message") or o.get("error_code") or None,
    )


def _key(header: str) -> str:
    return " ".join(header.replace("_", " ").casefold().split())


def _cell(row: dict[str, str], *names: str) -> str | None:
    for name in names:
        value = (row.get(name) or "").strip()
        if value and value.casefold() not in ("null", "none", "n/a"):
            return value
    return None


def _domain(value: str | None) -> str | None:
    if not value:
        return None
    host = urlsplit(value if "://" in value else f"https://{value}").hostname or ""
    return host.removeprefix("www.") or None


def leads_from_csv(text: str) -> list[RawLead]:
    """People of a simple Sales Navigator export. Column names vary a little between
    exports, so they are matched loosely (``first name`` = ``first_name``)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    leads = []
    for raw in reader:
        row = {_key(k): v for k, v in raw.items() if k}
        url = _cell(row, "linkedin url", "linkedin profile url", "profile url", "linkedin")
        first = _cell(row, "first name", "firstname")
        last = _cell(row, "last name", "lastname")
        if not first and (full := _cell(row, "full name", "name")):
            first, _, last = full.partition(" ")
        if not url or not (first or last):
            continue
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        leads.append(
            RawLead(
                source_ref=f"{NAME}:{slug}"[:255],
                first_name=first,
                last_name=last or None,
                title=_cell(row, "job title", "title", "position", "headline"),
                company_name=_cell(row, "company", "company name", "current company"),
                company_domain=_domain(
                    _cell(row, "company domain", "company website", "website", "domain")
                ),
                email=_cell(row, "email", "work email"),
                linkedin_url=url,
                location=_cell(row, "location", "person location", "geography"),
                industry=_cell(row, "industry", "company industry"),
                company_linkedin_url=_cell(
                    row, "company linkedin url", "linkedin company url", "company url"
                ),
            )
        )
    return leads


class VayneClient:
    name = NAME

    def __init__(self, api_key: str, http: ProviderHTTP | None = None) -> None:
        self._http = http or ProviderHTTP(NAME, BASE_URL, {"Authorization": f"Bearer {api_key}"})

    async def check_credentials(self) -> bool:
        try:
            data = (await self._http.request("GET", "/api/credits")).json()
        except ProviderAuthError:
            return False
        return isinstance(data, dict)

    async def _call(self, method: str, path: str, **kwargs: Any) -> VayneOrder:
        try:
            response = await self._http.request(method, path, **kwargs)
        except ProviderAuthError as exc:
            if exc.status_code == 403:
                # A working key without cookieless access: not a rejected key.
                raise ProviderError(NAME, NO_COOKIELESS, 403) from None
            raise
        except ProviderError as exc:
            if exc.status_code == 402:
                raise ProviderOutOfCredits(NAME, "not enough Vayne credits", 402) from None
            raise
        return _order(response.json())

    async def create_order(self, search_url: str, reference: str, limit: int) -> VayneOrder:
        body = {"search_url": search_url.strip(), "customer_reference": reference, "limit": limit}
        return await self._call("POST", "/api/shared_scraping_orders", json=body)

    async def get_order(self, order_id: str) -> VayneOrder:
        return await self._call("GET", f"/api/shared_scraping_orders/{order_id}")

    async def download(self, file_url: str) -> list[RawLead]:
        """The finished order's CSV (a public file link, no key sent)."""
        async with httpx.AsyncClient(timeout=120, verify=_ssl_context()) as client:
            response = await client.get(file_url)
        if response.status_code >= 400:
            raise ProviderError(NAME, f"export download: HTTP {response.status_code}")
        return leads_from_csv(response.content.decode("utf-8-sig", errors="replace"))
