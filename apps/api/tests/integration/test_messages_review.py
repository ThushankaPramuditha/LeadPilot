"""Write → QA (trim, sentence fixes) → rewrite with QA's issues, at most twice → review
queue (copilot, or still failing) or approve (autopilot)."""

import json
from typing import Any
from uuid import UUID

from httpx import AsyncClient
from sqlalchemy import select

from app.core.db import system_session
from app.models import (
    AuditLog,
    Client,
    Lead,
    LeadStatusHistory,
    MessageSet,
    ResearchBriefRecord,
)
from app.models.enums import ClientMode, EmailStatus, LeadSourceKind, LeadStatus
from app.services.messages import leads_awaiting_messages, write_for_lead
from tests.fakes.llm import FakeOpenAI, error_body, structured_response
from tests.fakes.messages import ANGLES, draft, flat, issue, review
from tests.fakes.research import brief_payload
from tests.integration.conftest import SeededTenant

PASS = structured_response(review())
INVENTED = "Congrats on closing your $40M Series C last week."


async def researched_lead(
    t: SeededTenant,
    *,
    mode: ClientMode = ClientMode.COPILOT,
    linkedin: bool = True,
    email_status: EmailStatus = EmailStatus.VALID,
) -> UUID:
    async with system_session() as db:
        client = await db.get(Client, t.client.id)
        assert client is not None
        client.offer, client.mode = "Pipeline for SaaS sales teams", mode
        client.banned_phrases = ["game-changer"]
        lead = Lead(
            client_id=t.client.id,
            first_name="Ana",
            last_name="Perez",
            title="VP of Sales",
            company_name="Northwind",
            company_domain="northwind.example",
            email="ana@northwind.example",
            email_status=email_status,
            linkedin_url="https://www.linkedin.com/in/ana-perez" if linkedin else None,
            source=LeadSourceKind.CSV,
            status=LeadStatus.QUALIFIED,
        )
        db.add(lead)
        await db.flush()
        db.add(ResearchBriefRecord(client_id=t.client.id, lead_id=lead.id, brief=brief_payload()))
        await db.commit()
        return lead.id


async def sets_of(lead_id: UUID) -> list[MessageSet]:
    async with system_session() as db:
        rows = await db.scalars(
            select(MessageSet).where(MessageSet.lead_id == lead_id).order_by(MessageSet.version)
        )
        return list(rows)


async def status_of(lead_id: UUID) -> LeadStatus:
    async with system_session() as db:
        lead = await db.get(Lead, lead_id)
        assert lead is not None
        return lead.status


# ---------------------------------------------------------------- writing flow


async def test_copilot_messages_wait_for_review(api: AsyncClient, tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a)
    assert await leads_awaiting_messages(tenant_a.client.id) == [lead_id]
    fake = FakeOpenAI().reply(structured_response(draft())).reply(PASS)

    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)

    assert (run.outcome, run.versions) == ("review", 1)
    [v1] = await sets_of(lead_id)
    assert v1.qa_passed and v1.approved_at is None and v1.created_by == "system:writing"
    assert v1.variables == flat() and v1.angles == ANGLES
    assert await status_of(lead_id) == LeadStatus.RESEARCHED

    queue = (await api.get("/api/v1/review", headers=tenant_a.member_headers)).json()
    assert queue["total"] == 1
    item = queue["items"][0]
    assert item["lead"]["first_name"] == "Ana" and item["message_set"]["qa_result"]["passed"]

    # Idempotent: nothing more to write.
    again = await write_for_lead(tenant_a.client.id, lead_id, llm=FakeOpenAI().client)
    assert again.outcome == "skipped"


async def test_autopilot_approves_when_qa_passes(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    fake = FakeOpenAI().reply(structured_response(draft())).reply(PASS)
    assert (await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)).outcome == (
        "approved"
    )
    [v1] = await sets_of(lead_id)
    assert v1.approved_by == "system:autopilot" and v1.approved_at is not None
    assert await status_of(lead_id) == LeadStatus.APPROVED


async def test_invented_fact_is_fixed_without_human_review(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    body = flat()["email_1_body"].replace("Congrats on the Series B.", INVENTED)
    flagged = issue(
        "email_1_body", "unsupported_fact", "critical", INVENTED, "Is new funding on the way?"
    )
    fake = (
        FakeOpenAI()
        .reply(structured_response(draft(email_1_body=body)))
        .reply(structured_response(review(flagged)))
    )
    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert (run.outcome, run.versions) == ("approved", 1)
    assert len(fake.requests) == 2  # write + QA review: no rewrite of the sequence
    [v1] = await sets_of(lead_id)
    assert INVENTED not in v1.variables["email_1_body"]
    assert "Is new funding on the way?" in v1.variables["email_1_body"]
    assert v1.qa_passed and v1.qa_result and v1.qa_result["fixed"] == 1
    assert v1.qa_result["issues"][0]["fixed"] is True
    assert await status_of(lead_id) == LeadStatus.APPROVED


def _rewrite_prompt(request: dict[str, Any]) -> str:
    """The lead-specific input of a rewrite request (after the cached instructions)."""
    content = request["input"]
    return content if isinstance(content, str) else json.dumps(content)


async def test_qa_sends_a_critical_issue_back_to_the_writer_and_the_rewrite_passes(
    tenant_a: SeededTenant,
) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    wrong = "Thanks for connecting, Anna."
    flagged = issue("li_msg_1", "wrong_name", "critical", wrong, detail="Lead is Ana, not Anna")
    fake = (
        FakeOpenAI()
        .reply(structured_response(draft(li_msg_1=wrong + " How is ramp going?")))
        .reply(structured_response(review(flagged)))
        .reply(structured_response(draft(email=False)))  # rewrite: LinkedIn only
        .reply(PASS)
    )
    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert (run.outcome, run.versions) == ("approved", 2)

    rewrite = _rewrite_prompt(fake.requests[2])
    assert "QA FOUND THESE PROBLEMS" in rewrite and "Lead is Ana, not Anna" in rewrite
    assert wrong in rewrite  # the previous draft, so the writer keeps what was fine
    assert "CHANNELS\nlinkedin\n" in rewrite  # only the channel that failed

    v1, v2 = await sets_of(lead_id)
    assert not v1.qa_passed and v1.approved_at is None
    assert v2.qa_passed and v2.approved_at is not None
    assert v2.variables["li_msg_1"] == flat()["li_msg_1"]
    assert v2.variables["email_1_body"] == v1.variables["email_1_body"]  # email kept
    assert await status_of(lead_id) == LeadStatus.APPROVED
    async with system_session() as db:
        reasons = (
            await db.scalars(
                select(LeadStatusHistory.reason).where(LeadStatusHistory.lead_id == lead_id)
            )
        ).all()
    assert "messages written, QA passed after 1 rewrite" in reasons


async def test_at_most_two_rewrites_then_review_and_nothing_is_sent(
    tenant_a: SeededTenant,
) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    problems = [
        issue("li_msg_1", "wrong_name", "critical", "Thanks for connecting, Ana."),
        issue("email_2_body", "offensive", "critical", "Ana, one more thought."),
        issue("li_invite", "banned_claim", "critical", "Would be good to connect."),
    ]
    fake = FakeOpenAI().reply(structured_response(draft()))
    for n, problem in enumerate(problems):
        fake.reply(structured_response(review(problem)))
        if n < 2:
            fake.reply(structured_response(draft()))  # a rewrite that fixes nothing new
    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert (run.outcome, run.versions) == ("review", 3)
    assert run.reason == "QA found a critical issue after 2 rewrites"
    assert len(fake.requests) == 6  # write, QA, rewrite, QA, rewrite, QA: then it stops
    sets = await sets_of(lead_id)
    assert [s.version for s in sets] == [1, 2, 3]
    assert not any(s.qa_passed or s.approved_at for s in sets)
    assert await status_of(lead_id) == LeadStatus.RESEARCHED


async def test_a_rewrite_with_the_same_problem_stops_early(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    flagged = issue("li_msg_1", "wrong_name", "critical", "Thanks for connecting, Ana.")
    fake = (
        FakeOpenAI()
        .reply(structured_response(draft()))
        .reply(structured_response(review(flagged)))
        .reply(structured_response(draft(email=False)))
        .reply(structured_response(review(flagged)))
    )
    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert (run.outcome, run.versions) == ("review", 2)  # no second rewrite: no progress
    assert len(fake.requests) == 4


async def test_a_failed_code_check_is_rewritten_too(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a, mode=ClientMode.AUTOPILOT)
    fake = (
        FakeOpenAI()
        .reply(structured_response(draft(li_invite="Hi {{first_name}}")))
        .reply(structured_response(draft(email=False)))  # rewrite (no LLM QA on v1)
        .reply(PASS)
    )
    run = await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert (run.outcome, run.versions) == ("approved", 2)
    v1, v2 = await sets_of(lead_id)
    assert v1.qa_result and v1.qa_result["stage"] == "checks"
    assert v2.variables["li_invite"] == flat()["li_invite"]


async def test_only_the_leads_channels_are_written(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a, linkedin=False)
    fake = FakeOpenAI().reply(structured_response(draft(linkedin=False))).reply(PASS)
    await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)
    [v1] = await sets_of(lead_id)
    assert set(v1.variables) == {"email_1_subject", "email_1_body", "email_2_body", "email_3_body"}


async def test_ai_failure_leaves_lead_qualified(tenant_a: SeededTenant) -> None:
    lead_id = await researched_lead(tenant_a)
    fake = FakeOpenAI().reply(error_body("bad", type_="invalid_request_error"), 400)
    assert (await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)).outcome == "failed"
    assert await sets_of(lead_id) == []
    assert await status_of(lead_id) == LeadStatus.QUALIFIED


# ---------------------------------------------------------------- review queue


async def _in_review(t: SeededTenant) -> tuple[UUID, str]:
    lead_id = await researched_lead(t)
    fake = FakeOpenAI().reply(structured_response(draft())).reply(PASS)
    await write_for_lead(t.client.id, lead_id, llm=fake.client)
    [v1] = await sets_of(lead_id)
    return lead_id, str(v1.id)


async def test_approve_from_the_queue(api: AsyncClient, tenant_a: SeededTenant) -> None:
    lead_id, set_id = await _in_review(tenant_a)
    resp = await api.post(f"/api/v1/review/{set_id}/approve", headers=tenant_a.member_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["approved_by"] == f"user:{tenant_a.member.id}"
    assert await status_of(lead_id) == LeadStatus.APPROVED

    again = await api.post(f"/api/v1/review/{set_id}/approve", headers=tenant_a.member_headers)
    assert again.status_code == 409
    assert (await api.get("/api/v1/review", headers=tenant_a.member_headers)).json()["total"] == 0
    async with system_session() as db:
        actions = (await db.scalars(select(AuditLog.action))).all()
        assert "message_set.approved" in actions


async def test_reject_from_the_queue(api: AsyncClient, tenant_a: SeededTenant) -> None:
    lead_id, set_id = await _in_review(tenant_a)
    resp = await api.post(
        f"/api/v1/review/{set_id}/reject",
        json={"reason": "Not a fit right now"},
        headers=tenant_a.admin_headers,
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "rejected"
    assert resp.json()["status_reason"] == "rejected by reviewer: Not a fit right now"


async def test_edit_creates_a_rechecked_version(
    api: AsyncClient, tenant_a: SeededTenant, monkeypatch: Any
) -> None:
    lead_id, set_id = await _in_review(tenant_a)
    h = tenant_a.admin_headers

    # Editing re-runs QA: here the edit adds a banned phrase, so code checks fail (no LLM).
    edited = flat(email_2_body="Hi Ana, our tool is a game-changer.")
    resp = await api.put(f"/api/v1/review/{set_id}", json={"variables": edited}, headers=h)
    assert resp.status_code == 200, resp.text
    v2 = resp.json()
    assert (v2["version"], v2["qa_passed"]) == (2, False)
    critical = [i for i in v2["qa_result"]["issues"] if i["severity"] == "critical"]
    assert [i["type"] for i in critical] == ["banned_claim"]
    assert v2["qa_result"]["stage"] == "checks"  # a person's text is never rewritten
    assert v2["created_by"] == f"user:{tenant_a.admin.id}"

    # The old version can no longer be approved or edited.
    stale = await api.post(f"/api/v1/review/{set_id}/approve", headers=h)
    assert stale.status_code == 409
    wrong_keys = await api.put(
        f"/api/v1/review/{v2['id']}", json={"variables": {"li_invite": "Hi"}}, headers=h
    )
    assert wrong_keys.status_code == 422

    # A reviewer may still approve a version with QA issues.
    ok = await api.post(f"/api/v1/review/{v2['id']}/approve", headers=h)
    assert ok.status_code == 200
    detail = (await api.get(f"/api/v1/leads/{lead_id}", headers=h)).json()
    assert [m["version"] for m in detail["messages"]] == [2, 1]
    assert detail["status"] == "approved"


async def test_edit_with_clean_text_runs_llm_qa(
    api: AsyncClient, tenant_a: SeededTenant, monkeypatch: Any
) -> None:
    _, set_id = await _in_review(tenant_a)
    fake = FakeOpenAI().reply(PASS)
    monkeypatch.setattr("app.agents.llm.client.get_client", lambda: fake.client)
    resp = await api.put(
        f"/api/v1/review/{set_id}", json={"variables": flat()}, headers=tenant_a.admin_headers
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["qa_passed"] and len(fake.requests) == 1


async def test_review_is_tenant_scoped(
    api: AsyncClient, tenant_a: SeededTenant, tenant_b: SeededTenant
) -> None:
    _, set_id = await _in_review(tenant_a)
    assert (await api.get("/api/v1/review", headers=tenant_b.admin_headers)).json()["total"] == 0
    for method, path, body in [
        ("POST", f"/api/v1/review/{set_id}/approve", None),
        ("POST", f"/api/v1/review/{set_id}/reject", {"reason": ""}),
        ("PUT", f"/api/v1/review/{set_id}", {"variables": flat()}),
    ]:
        resp = await api.request(method, path, json=body, headers=tenant_b.admin_headers)
        assert resp.status_code == 404, (path, resp.text)
