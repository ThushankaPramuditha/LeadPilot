"""USE_OPENAI_BATCH (§7, §10.2): web research stays live; structuring and writing go
through the Batch API at half price; QA runs live on the result. Per-lead cost log."""

import json
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select

from app.agents.llm.costs import TokenUsage, token_cost
from app.config import get_settings
from app.core.db import system_session
from app.models import CostRecord, LLMBatchJob, MessageSet, ResearchBriefRecord
from app.services.costs import DbCostTracker
from app.services.llm_batches import collect, submit_pending
from app.services.messages import leads_awaiting_messages, write_for_lead
from app.services.research import leads_awaiting_research, research_lead
from tests.fakes.llm import FakeOpenAI, structured_response
from tests.fakes.messages import ANGLES, draft, review
from tests.fakes.research import brief_payload
from tests.integration.conftest import SeededTenant
from tests.integration.test_research import add_lead, full_run


@pytest.fixture
def batching(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "use_openai_batch", True)


def file_obj(file_id: str) -> dict[str, Any]:
    return {
        "id": file_id,
        "object": "file",
        "bytes": 100,
        "created_at": 0,
        "filename": "leadpilot-batch.jsonl",
        "purpose": "batch",
        "status": "processed",
    }


def batch_obj(status: str, output_file_id: str | None = None) -> dict[str, Any]:
    return {
        "id": "batch_1",
        "object": "batch",
        "endpoint": "/v1/responses",
        "input_file_id": "file-in",
        "completion_window": "24h",
        "status": status,
        "created_at": 0,
        "output_file_id": output_file_id,
    }


def output_file(*items: tuple[UUID, dict[str, Any]]) -> str:
    return "\n".join(
        json.dumps(
            {
                "id": f"line-{n}",
                "custom_id": str(job_id),
                "response": {"status_code": 200, "request_id": "req", "body": body},
                "error": None,
            }
        )
        for n, (job_id, body) in enumerate(items)
    )


async def jobs() -> list[LLMBatchJob]:
    async with system_session() as db:
        return list((await db.scalars(select(LLMBatchJob).order_by(LLMBatchJob.created_at))).all())


async def run_batch(answer: dict[str, Any], *more: dict[str, Any] | str) -> Any:
    """Submit what is pending, then collect it with ``answer`` as its result."""
    submit = FakeOpenAI().reply(file_obj("file-in")).reply(batch_obj("validating"))
    assert await submit_pending(llm=submit.client) == 1
    assert submit.urls == ["POST /v1/files", "POST /v1/batches"]
    [job] = [j for j in await jobs() if j.status == "submitted"]
    fake = (
        FakeOpenAI().reply(batch_obj("completed", "file-out")).reply(output_file((job.id, answer)))
    )
    for body in more:
        fake.reply(body)
    return await collect(llm=fake.client), submit


async def test_batch_path_structures_and_writes_at_half_price(
    tenant_a: SeededTenant, batching: None
) -> None:
    cid = tenant_a.client.id
    lead_id = await add_lead(tenant_a)

    # Research: the web search runs now; the structuring request is queued.
    live = full_run()
    live._queue.pop()  # no live structuring call
    run = await research_lead(cid, lead_id, llm=live.client)
    assert run.outcome == "queued" and live.pending == 0 and len(live.requests) == 1
    [job] = await jobs()
    assert (job.kind, job.status, job.request["model"]) == (
        "structure",
        "pending",
        get_settings().model_structure,
    )
    assert await leads_awaiting_research(cid) == []  # not picked up twice
    again = await research_lead(cid, lead_id, llm=FakeOpenAI().client)
    assert again.reason == "waiting for an OpenAI batch"

    # A batch still running changes nothing.
    still = FakeOpenAI().reply(file_obj("file-in")).reply(batch_obj("validating"))
    assert await submit_pending(llm=still.client) == 1
    uploaded = still.requests[0]["_raw"]
    assert str(job.id) in uploaded and '"url": "/v1/responses"' in uploaded
    waiting = await collect(llm=FakeOpenAI().reply(batch_obj("in_progress")).client)
    assert waiting.done == 0

    # Finished: the brief is stored and the next step is handed back.
    brief_body = structured_response(brief_payload())
    done = await collect(
        llm=FakeOpenAI()
        .reply(batch_obj("completed", "file-out"))
        .reply(output_file((job.id, brief_body)))
        .client
    )
    assert done.follow_ups == [("structure", cid, lead_id, "researched")]
    async with system_session() as db:
        assert await db.scalar(select(ResearchBriefRecord.id)) is not None
        cost = await db.scalar(select(CostRecord).where(CostRecord.call == "research_brief"))
        assert cost is not None
        live_price = token_cost(brief_body["model"], TokenUsage(1200, 200, 300))
        assert cost.cost_usd == (live_price * Decimal("0.5")).quantize(Decimal("0.000001"))

    # Writing: queued, then applied with QA run live on the batch's draft.
    assert (await write_for_lead(cid, lead_id)).outcome == "queued"
    assert await leads_awaiting_messages(cid) == []
    result, _ = await run_batch(structured_response(draft()), structured_response(review()))
    assert result.follow_ups == [("write", cid, lead_id, "review")]
    async with system_session() as db:
        [message_set] = (await db.scalars(select(MessageSet))).all()
        assert message_set.qa_passed and message_set.angles == {"email": ANGLES["email"]}
    assert [j.status for j in await jobs()] == ["done", "done"]


async def test_failed_batch_request_frees_the_lead(tenant_a: SeededTenant, batching: None) -> None:
    lead_id = await add_lead(tenant_a)
    live = full_run()
    live._queue.pop()
    await research_lead(tenant_a.client.id, lead_id, llm=live.client)
    submit = FakeOpenAI().reply(file_obj("file-in")).reply(batch_obj("validating"))
    await submit_pending(llm=submit.client)
    [job] = await jobs()
    failed_line = json.dumps(
        {
            "id": "line",
            "custom_id": str(job.id),
            "response": {"status_code": 400, "body": {"error": {"message": "bad"}}},
            "error": None,
        }
    )
    result = await collect(
        llm=FakeOpenAI().reply(batch_obj("completed", "file-out")).reply(failed_line).client
    )
    assert (result.done, result.failed) == (0, 1)
    [job] = await jobs()
    assert job.status == "failed" and job.error
    assert await leads_awaiting_research(tenant_a.client.id) == [lead_id]  # retried later


async def test_lead_over_the_cost_limit_is_logged_once(
    tenant_a: SeededTenant, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agents.llm.costs import CostEntry
    from app.models.enums import CostKind
    from app.services import costs as costs_module

    logged: list[tuple[Any, ...]] = []
    monkeypatch.setattr(costs_module.log, "warning", lambda *args: logged.append(args))
    monkeypatch.setattr(get_settings(), "max_cost_per_lead_usd", Decimal("0.05"))
    lead_id = await add_lead(tenant_a)
    tracker = DbCostTracker(tenant_a.client.id, lead_id)
    entry = CostEntry(CostKind.LLM_TOKENS, 1000, Decimal("0.03"), "m", call="write_messages")
    await tracker.record([entry])  # $0.03: under
    await tracker.record([entry])  # $0.06: crosses the limit
    await tracker.record([entry])  # $0.09: already over, not logged again
    assert len(logged) == 1
    assert "lead cost over limit" in logged[0][0] and logged[0][3] == Decimal("0.06")
