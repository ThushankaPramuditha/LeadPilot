"""Snitcher: which companies visit the client's website. Docs:
https://docs.snitcher.com/product/integrations/webhooks

Snitcher posts an automation webhook (``event`` ``new_session`` or ``new_lead``) with
``subjects[]``: one identified company each (``company.domain``, ``company.name``,
``company.profiles.linkedin.url``), its visit times and ``unique_pages_visited``.
With a secret set in Snitcher, the ``Signature`` header is the hex HMAC-SHA256 of the
raw body keyed with that secret. The client saves the same secret in LeadPilot as its
Snitcher "key"; nothing is called at Snitcher.
"""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

SIGNATURE_HEADER = "Signature"
VISIT_EVENTS = frozenset({"new_session", "new_lead"})
MIN_SECRET = 16


@dataclass(frozen=True)
class Visit:
    domain: str
    company_name: str | None
    linkedin_url: str | None
    pages: list[str]  # paths, e.g. "/pricing"
    seen_at: datetime | None


class SnitcherSecret:
    """The client's Snitcher webhook secret, held like an API key."""

    name = "snitcher"

    def __init__(self, secret: str) -> None:
        self._secret = secret.strip()

    async def check_credentials(self) -> bool:
        """No call to make: a secret is accepted when it is long enough to be safe."""
        return len(self._secret) >= MIN_SECRET

    def verify(self, body: bytes, signature: str | None) -> bool:
        if not signature or not self._secret:
            return False
        expected = hmac.new(self._secret.encode(), body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip().lower())


def _text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _when(value: Any) -> datetime | None:
    text = _text(value)
    if text is None:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _path(url: str) -> str | None:
    path = urlsplit(url if "://" in url else f"https://{url}").path.rstrip("/")
    return path or None


def parse_visits(payload: dict[str, Any]) -> list[Visit]:
    """The identified companies of a visit event; [] for other events or no domain."""
    if payload.get("event") not in VISIT_EVENTS:
        return []
    visits = []
    for subject in payload.get("subjects") or []:
        if not isinstance(subject, dict):
            continue
        company = subject.get("company") or {}
        domain = _text(company.get("domain")) or _text(company.get("website"))
        if domain is None:
            continue
        linkedin = ((company.get("profiles") or {}).get("linkedin") or {}).get("url")
        pages = []
        for url in subject.get("unique_pages_visited") or []:
            if isinstance(url, str) and (path := _path(url)) and path not in pages:
                pages.append(path)
        visits.append(
            Visit(
                domain=domain,
                company_name=_text(company.get("name")),
                linkedin_url=_text(linkedin),
                pages=pages,
                seen_at=_when(subject.get("last_seen")) or _when(subject.get("first_seen")),
            )
        )
    return visits
