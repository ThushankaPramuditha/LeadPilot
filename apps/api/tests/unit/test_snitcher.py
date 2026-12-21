"""Snitcher webhook signature and payload parsing."""

import hashlib
import hmac

from app.providers.visitors.snitcher import SnitcherSecret, parse_visits
from app.services.messages import with_signals
from app.services.website_visitors import visit_signal
from tests.fakes.research import brief_payload

SECRET = "s3cret-s3cret-s3cret"
PAYLOAD = {
    "event": "new_session",
    "site_id": 1,
    "subjects": [
        {
            "last_seen": "2026-12-20T10:30:00+00:00",
            "unique_pages_visited": [
                "https://teamrocket.example/",
                "https://teamrocket.example/pricing",
                "https://teamrocket.example/pricing/",
                "https://teamrocket.example/case-studies",
            ],
            "company": {
                "name": "Acme Inc",
                "domain": "acme.example",
                "profiles": {"linkedin": {"url": "https://linkedin.com/company/acme-inc"}},
            },
        },
        {"company": {"name": "No domain"}},
    ],
}


def test_signature_is_hmac_sha256_of_the_body() -> None:
    body = b'{"event":"new_session"}'
    good = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    secret = SnitcherSecret(SECRET)
    assert secret.verify(body, good)
    assert secret.verify(body, good.upper())
    assert not secret.verify(body + b" ", good)
    assert not secret.verify(body, None)
    assert not SnitcherSecret("other-secret-value").verify(body, good)


async def test_a_short_secret_is_refused() -> None:
    assert await SnitcherSecret(SECRET).check_credentials()
    assert not await SnitcherSecret("short").check_credentials()


def test_parse_visits_and_the_signal() -> None:
    [visit] = parse_visits(PAYLOAD)
    assert visit.domain == "acme.example" and visit.company_name == "Acme Inc"
    assert visit.linkedin_url == "https://linkedin.com/company/acme-inc"
    assert visit.pages == ["/pricing", "/case-studies"]
    assert visit_signal(visit) == {
        "kind": "visit",
        "text": "Visited your website (/pricing, /case-studies)",
        "date": "2026-12-20",
        "url": None,
    }
    assert parse_visits({**PAYLOAD, "event": "contacts_revealed"}) == []


def test_the_writer_never_gets_the_visit() -> None:
    from app.agents.research.schemas import ResearchBrief

    brief = ResearchBrief.model_validate(brief_payload())
    signals = [
        {"kind": "visit", "text": "Visited your website (/pricing)"},
        {"kind": "hiring", "text": "Hiring: SDR"},
    ]
    facts = [e.fact for e in with_signals(brief, signals).recent_events]
    assert "Hiring: SDR" in facts
    assert not any("website" in f for f in facts)
