"""Milestone 9: webhook payload parsing, stop calls, and token redaction (no network)."""

import json
import logging
from pathlib import Path
from typing import Any

import pytest
import respx

from app.core.logging import RedactTokens
from app.providers.email import instantly
from app.providers.email.instantly import BASE_URL as IN
from app.providers.email.instantly import InstantlyClient
from app.providers.http import ProviderError
from app.providers.linkedin import heyreach
from app.providers.linkedin.heyreach import BASE_URL as HR
from app.providers.linkedin.heyreach import HeyReachClient

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def fixture(path: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / path).read_text(encoding="utf-8"))
    return data


# ---------------------------------------------------------------- HeyReach


def test_heyreach_reply_uses_latest_reply_and_lead_ids() -> None:
    event = heyreach.parse_webhook(fixture("heyreach/webhook_reply.json"))
    assert (event.kind, event.event_type) == ("reply", "message_reply_received")
    assert event.text == "Happy to chat next week."
    assert event.linkedin_url == "https://www.linkedin.com/in/ana-1/"
    assert (event.member_id, event.campaign_id) == ("724131259", "235")
    assert event.occurred_at is not None and event.occurred_at.hour == 10


def test_heyreach_both_reply_event_types_dedupe_to_one() -> None:
    first = fixture("heyreach/webhook_reply.json")
    every = {**first, "event_type": "EVERY_MESSAGE_REPLY_RECEIVED", "correlation_id": "other"}
    a, b = heyreach.parse_webhook(first), heyreach.parse_webhook(every)
    assert b.kind == "reply" and a.dedupe_basis == b.dedupe_basis


def test_heyreach_other_events() -> None:
    accepted = heyreach.parse_webhook(
        {"event_type": "CONNECTION_REQUEST_ACCEPTED", "lead": {"id": 5}, "correlation_id": "c1"}
    )
    assert (accepted.kind, accepted.member_id, accepted.dedupe_basis) == (
        "connection_accepted",
        "5",
        "id|c1",
    )
    odd = heyreach.parse_webhook({"lead": "not an object"})
    assert (odd.kind, odd.event_type, odd.linkedin_url) == ("other", "unknown", None)


@respx.mock
async def test_heyreach_stop_with_member_id() -> None:
    route = respx.post(f"{HR}/campaign/StopLeadInCampaign").respond(200)
    await HeyReachClient("k").stop_lead("235", "https://www.linkedin.com/in/ana", "724")
    assert json.loads(route.calls.last.request.content) == {
        "campaignId": 235,
        "leadMemberId": "724",
        "leadUrl": "https://www.linkedin.com/in/ana",
    }


@respx.mock
async def test_heyreach_stop_looks_up_member_id() -> None:
    lookup = respx.post(f"{HR}/lead/GetLead").respond(200, json={"linkedin_id": "63456789"})
    stop = respx.post(f"{HR}/campaign/StopLeadInCampaign").respond(200)
    await HeyReachClient("k").stop_lead("235", "https://www.linkedin.com/in/ana")
    assert json.loads(lookup.calls.last.request.content) == {
        "profileUrl": "https://www.linkedin.com/in/ana"
    }
    assert json.loads(stop.calls.last.request.content)["leadMemberId"] == "63456789"


@respx.mock
async def test_heyreach_unknown_profile_is_an_error() -> None:
    respx.post(f"{HR}/lead/GetLead").respond(200, json={})
    with pytest.raises(ProviderError, match="does not know"):
        await HeyReachClient("k").stop_lead("235", "https://www.linkedin.com/in/ghost")


# ---------------------------------------------------------------- Instantly


def test_instantly_reply_bounce_unsubscribe() -> None:
    reply = instantly.parse_webhook(fixture("instantly/webhook_reply.json"))
    assert (reply.kind, reply.text, reply.subject) == (
        "reply",
        "Sounds good, send times.",
        "Re: Northwind",
    )
    assert (reply.email, reply.campaign_id) == ("Ana1@Northwind.example", "camp-uuid")

    bounce = instantly.parse_webhook(fixture("instantly/webhook_bounce.json"))
    assert bounce.kind == "bounce" and bounce.hard_bounce
    soft = instantly.parse_webhook(
        {**fixture("instantly/webhook_bounce.json"), "bounce_type": "soft"}
    )
    assert not soft.hard_bounce

    assert instantly.parse_webhook(fixture("instantly/webhook_unsubscribe.json")).kind == (
        "unsubscribe"
    )
    assert instantly.parse_webhook({"event_type": "auto_reply_received"}).kind == "auto_reply"
    assert instantly.parse_webhook({"event_type": "email_opened"}).kind == "other"


def test_instantly_dedupe_basis_differs_by_step() -> None:
    body = fixture("instantly/webhook_reply.json")
    a = instantly.parse_webhook(body)
    assert a.dedupe_basis == instantly.parse_webhook(dict(body)).dedupe_basis
    assert a.dedupe_basis != instantly.parse_webhook({**body, "step": 2}).dedupe_basis


@respx.mock
async def test_instantly_stop_deletes_the_campaign_lead() -> None:
    listing = respx.post(f"{IN}/leads/list").respond(
        200,
        json={
            "items": [
                {"id": "lead-1", "email": "ana@northwind.example"},
                {"id": "lead-2", "email": "someone@else.example"},
            ]
        },
    )
    delete = respx.delete(f"{IN}/leads/lead-1").respond(200, json={"id": "lead-1"})
    await InstantlyClient("k").stop_lead("camp-uuid", "ana@northwind.example")
    assert json.loads(listing.calls.last.request.content) == {
        "campaign": "camp-uuid",
        "contacts": ["ana@northwind.example"],
        "limit": 10,
    }
    assert delete.called


@respx.mock
async def test_instantly_stop_when_not_in_campaign_does_nothing() -> None:
    respx.post(f"{IN}/leads/list").respond(200, json={"items": []})
    await InstantlyClient("k").stop_lead("camp-uuid", "ana@northwind.example")


# ---------------------------------------------------------------- logging


def test_access_log_redacts_webhook_token() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4", "POST", "/webhooks/heyreach/abc?token=s3cr3t&x=1", "1.1", 200),
        None,
    )
    RedactTokens().filter(record)
    assert "s3cr3t" not in record.getMessage()
    assert "token=[redacted]&x=1" in record.getMessage()
