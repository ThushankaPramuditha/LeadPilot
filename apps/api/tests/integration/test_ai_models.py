"""Settings → AI models: each client picks a model per step; the pipeline uses it."""

from httpx import AsyncClient
from sqlalchemy import select

from app.config import get_settings
from app.core.db import system_session
from app.models import AuditLog, Client
from app.services.research import research_lead
from tests.integration.conftest import SeededTenant
from tests.integration.test_research import add_lead, full_run

URL = "/api/v1/client/ai-models"


async def test_defaults_come_from_env_with_prices(api: AsyncClient, tenant_a: SeededTenant) -> None:
    body = (await api.get(URL, headers=tenant_a.member_headers)).json()
    steps = {s["step"]: s for s in body["steps"]}
    assert list(steps) == ["research", "structure", "writing", "qa"]
    assert steps["writing"]["chosen"] is None
    assert steps["writing"]["default"] == get_settings().model_writing
    assert steps["research"]["web_searches"] > 0 and steps["writing"]["output_tokens"] > 0
    models = {m["id"]: m for m in body["models"]}
    assert (
        models["gpt-5.4"]["selectable"] and float(models["gpt-5.4"]["output_usd_per_million"]) > 0
    )
    assert float(body["web_search_usd"]) == 0.01


async def test_admin_chooses_models_and_it_is_audited(
    api: AsyncClient, tenant_a: SeededTenant
) -> None:
    choice = {"research": "gpt-5.4-nano", "writing": "gpt-5.4-mini"}
    resp = await api.put(URL, json=choice, headers=tenant_a.admin_headers)
    assert resp.status_code == 200, resp.text
    steps = {s["step"]: s["chosen"] for s in resp.json()["steps"]}
    assert steps == {
        "research": "gpt-5.4-nano",
        "structure": None,
        "writing": "gpt-5.4-mini",
        "qa": None,
    }
    async with system_session() as db:
        client = await db.get(Client, tenant_a.client.id)
        assert client is not None and client.ai_models == choice
        audit = await db.scalar(
            select(AuditLog).where(AuditLog.action == "client.ai_models_changed")
        )
        assert audit is not None and audit.details["to"] == choice

    # Back to the defaults.
    reset = await api.put(URL, json={}, headers=tenant_a.admin_headers)
    assert all(s["chosen"] is None for s in reset.json()["steps"])


async def test_only_known_models_and_only_admins(api: AsyncClient, tenant_a: SeededTenant) -> None:
    bad = await api.put(URL, json={"writing": "gpt-9"}, headers=tenant_a.admin_headers)
    assert bad.status_code == 422 and "Unknown model: gpt-9" in bad.text
    typo = await api.put(URL, json={"writer": "gpt-5.4"}, headers=tenant_a.admin_headers)
    assert typo.status_code == 422
    member = await api.put(URL, json={"qa": "gpt-5.4-nano"}, headers=tenant_a.member_headers)
    assert member.status_code == 403


async def test_research_uses_the_clients_models(tenant_a: SeededTenant) -> None:
    lead_id = await add_lead(tenant_a)
    async with system_session() as db:
        client = await db.get(Client, tenant_a.client.id)
        assert client is not None
        client.ai_models = {"research": "gpt-5.4-nano", "structure": "gpt-5.4-mini"}
        await db.commit()
    fake = full_run()
    run = await research_lead(tenant_a.client.id, lead_id, llm=fake.client)
    assert run.outcome == "researched"
    assert [r["model"] for r in fake.requests] == ["gpt-5.4-nano", "gpt-5.4-mini"]


async def test_writing_and_qa_use_the_clients_models(tenant_a: SeededTenant) -> None:
    from app.services.messages import write_for_lead
    from tests.fakes.llm import FakeOpenAI, structured_response
    from tests.fakes.messages import draft, review
    from tests.integration.test_messages_review import researched_lead

    lead_id = await researched_lead(tenant_a)
    async with system_session() as db:
        client = await db.get(Client, tenant_a.client.id)
        assert client is not None
        client.ai_models = {"writing": "gpt-5.4-nano", "qa": "gpt-5.4"}
        await db.commit()
    fake = FakeOpenAI().reply(structured_response(draft())).reply(structured_response(review()))
    assert (await write_for_lead(tenant_a.client.id, lead_id, llm=fake.client)).outcome == "review"
    assert [r["model"] for r in fake.requests] == ["gpt-5.4-nano", "gpt-5.4"]
