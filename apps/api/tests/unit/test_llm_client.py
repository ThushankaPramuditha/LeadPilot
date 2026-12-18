"""Shared LLM layer (§7) against recorded Responses API payloads. No network."""

import copy
import re
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel, Field

from app.agents.llm import (
    LLMError,
    LLMIncomplete,
    LLMRefusal,
    LLMUnavailable,
    MemoryCostTracker,
    Source,
    call_structured,
    call_web_research,
    get_client,
)
from app.agents.llm.retry import MAX_ATTEMPTS
from app.config import get_settings
from app.models.enums import CostKind
from tests.fakes.llm import FakeOpenAI, error_body, load_response, structured_response


class Fit(BaseModel):
    company: str
    fit_score: int = Field(ge=0, le=100)
    tags: list[str]


# ---------------------------------------------------------------- call_structured


async def test_structured_sends_strict_schema_and_returns_model() -> None:
    fake = FakeOpenAI().reply(load_response("structured_ok"))
    costs = MemoryCostTracker()

    result = await call_structured(
        "gpt-5-mini",
        "Score Acme",
        Fit,
        "icp_fit",
        costs=costs,
        instructions="You are a scorer.",
        client=fake.client,
    )

    assert result == Fit(company="Acme", fit_score=82, tags=["saas", "b2b"])
    sent = fake.requests[0]
    assert sent["model"] == "gpt-5-mini"
    assert sent["input"] == "Score Acme"
    assert sent["instructions"] == "You are a scorer."
    fmt = sent["text"]["format"]
    assert (fmt["type"], fmt["name"], fmt["strict"]) == ("json_schema", "icp_fit", True)
    assert fmt["schema"]["additionalProperties"] is False
    assert set(fmt["schema"]["required"]) == {"company", "fit_score", "tags"}
    assert "tools" not in sent  # never web_search together with strict JSON


async def test_structured_records_token_cost() -> None:
    fake = FakeOpenAI().reply(load_response("structured_ok"))
    costs = MemoryCostTracker()
    await call_structured("gpt-5-mini", "p", Fit, "icp_fit", costs=costs, client=fake.client)

    # gpt-5-mini: 1000 uncached x $0.25 + 200 cached x $0.025 + 300 out x $2.00, per 1M
    [entry] = costs.entries
    assert entry.kind == CostKind.LLM_TOKENS
    assert entry.quantity == 1500
    assert entry.model == "gpt-5-mini-2025-08-07"
    assert entry.cost_usd == Decimal("0.000855")


async def test_structured_refusal_raises_but_still_records_cost() -> None:
    body = load_response("structured_ok")
    body["output"][-1]["content"] = [{"type": "refusal", "refusal": "I can't help with that."}]
    fake = FakeOpenAI().reply(body)
    costs = MemoryCostTracker()

    with pytest.raises(LLMRefusal, match="can't help"):
        await call_structured("gpt-5-mini", "p", Fit, "icp_fit", costs=costs, client=fake.client)
    assert len(costs.entries) == 1


async def test_structured_incomplete_raises() -> None:
    body = load_response("structured_ok")
    body["status"] = "incomplete"
    body["incomplete_details"] = {"reason": "max_output_tokens"}
    fake = FakeOpenAI().reply(body)

    with pytest.raises(LLMIncomplete, match="max_output_tokens"):
        await call_structured(
            "gpt-5-mini", "p", Fit, "icp_fit", costs=MemoryCostTracker(), client=fake.client
        )


async def test_structured_output_violating_schema_raises() -> None:
    fake = FakeOpenAI().reply(
        structured_response({"company": "Acme", "fit_score": 250, "tags": []})
    )
    with pytest.raises(LLMError, match="does not match Fit"):
        await call_structured(
            "gpt-5-mini", "p", Fit, "icp_fit", costs=MemoryCostTracker(), client=fake.client
        )


# ---------------------------------------------------------------- retries


async def test_retries_rate_limit_then_succeeds() -> None:
    fake = (
        FakeOpenAI()
        .reply(error_body("slow down", type_="rate_limit_exceeded"), 429, {"retry-after": "0"})
        .reply(error_body("oops"), 503, {"retry-after": "0"})
        .reply(load_response("structured_ok"))
    )
    costs = MemoryCostTracker()
    result = await call_structured(
        "gpt-5-mini", "p", Fit, "icp_fit", costs=costs, client=fake.client
    )
    assert result.company == "Acme"
    assert len(fake.requests) == 3
    assert len(costs.entries) == 1  # failed attempts returned no usage


async def test_bad_request_is_not_retried() -> None:
    fake = FakeOpenAI().reply(error_body("bad schema", type_="invalid_request_error"), 400)
    with pytest.raises(LLMError, match="rejected the request") as info:
        await call_structured(
            "gpt-5-mini", "p", Fit, "icp_fit", costs=MemoryCostTracker(), client=fake.client
        )
    assert not isinstance(info.value, LLMUnavailable)
    assert len(fake.requests) == 1


async def test_exhausted_quota_is_not_retried() -> None:
    body = error_body("quota", code="insufficient_quota", type_="insufficient_quota")
    fake = FakeOpenAI().reply(body, 429, {"retry-after": "0"})
    with pytest.raises(LLMError, match="RateLimitError"):
        await call_structured(
            "gpt-5-mini", "p", Fit, "icp_fit", costs=MemoryCostTracker(), client=fake.client
        )
    assert len(fake.requests) == 1


async def test_persistent_server_errors_raise_unavailable() -> None:
    fake = FakeOpenAI()
    for _ in range(MAX_ATTEMPTS):
        fake.reply(error_body("down"), 503, {"retry-after": "0"})
    with pytest.raises(LLMUnavailable):
        await call_structured(
            "gpt-5-mini", "p", Fit, "icp_fit", costs=MemoryCostTracker(), client=fake.client
        )
    assert fake.pending == 0


# ---------------------------------------------------------------- call_web_research


async def test_web_research_returns_text_and_deduplicated_citations() -> None:
    fake = FakeOpenAI().reply(load_response("web_research_ok"))
    costs = MemoryCostTracker()

    result = await call_web_research(
        "gpt-5", "Research Acme", costs=costs, name="company_research", client=fake.client
    )

    assert result.text.startswith("Acme raised a Series B")
    assert result.sources == [
        Source("https://news.example.com/acme-series-b", "Acme raises Series B"),
        Source("https://acme.example.com/careers", "Careers at Acme"),
    ]
    assert result.web_searches == 2
    sent = fake.requests[0]
    assert sent["tools"] == [{"type": "web_search"}]
    assert "text" not in sent  # no strict JSON in a search call


async def test_web_research_records_tokens_and_searches() -> None:
    fake = FakeOpenAI().reply(load_response("web_research_ok"))
    costs = MemoryCostTracker()
    await call_web_research("gpt-5", "p", costs=costs, client=fake.client)

    by_kind = {e.kind: e for e in costs.entries}
    # gpt-5: 5000 in x $1.25 + 800 out x $10.00, per 1M
    assert by_kind[CostKind.LLM_TOKENS].quantity == 5800
    assert by_kind[CostKind.LLM_TOKENS].cost_usd == Decimal("0.014250")
    assert by_kind[CostKind.WEB_SEARCH].quantity == 2
    assert by_kind[CostKind.WEB_SEARCH].cost_usd == Decimal("0.02")
    assert costs.total_usd == Decimal("0.034250")


async def test_web_research_without_citations_returns_empty_sources() -> None:
    body = copy.deepcopy(load_response("web_research_ok"))
    body["output"][-1]["content"][0]["annotations"] = []
    fake = FakeOpenAI().reply(body)
    result = await call_web_research("gpt-5", "p", costs=MemoryCostTracker(), client=fake.client)
    assert result.sources == [] and result.source_urls == set()


# ---------------------------------------------------------------- client + guardrails


async def test_get_client_is_shared_within_a_loop() -> None:
    assert get_client() is get_client()


async def test_get_client_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agents.llm import client as llm_client

    monkeypatch.setattr(llm_client, "_clients", type(llm_client._clients)())
    monkeypatch.setenv("OPENAI_API_KEY", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(LLMError, match="OPENAI_API_KEY"):
            get_client()
    finally:
        get_settings.cache_clear()


def test_only_the_llm_layer_imports_openai() -> None:
    app_dir = Path(__file__).resolve().parents[2] / "app"
    pattern = re.compile(r"^\s*(import openai|from openai)", re.MULTILINE)
    offenders = [
        str(p.relative_to(app_dir))
        for p in app_dir.rglob("*.py")
        if "llm" not in p.relative_to(app_dir).parts and pattern.search(p.read_text("utf-8"))
    ]
    assert offenders == [], f"OpenAI must be called only via app/agents/llm: {offenders}"


def test_no_hard_coded_model_names_in_agents() -> None:
    agents_dir = Path(__file__).resolve().parents[2] / "app" / "agents"
    pattern = re.compile(r"""["']gpt-[0-9]""")
    offenders = [
        str(p.relative_to(agents_dir))
        for p in agents_dir.rglob("*.py")
        # Price table and the models offered in Settings: data, never a model an agent calls.
        if p.name not in {"costs.py", "catalog.py"} and pattern.search(p.read_text("utf-8"))
    ]
    assert offenders == [], f"model names come from config (MODEL_*): {offenders}"
