"""Per-client AI models (§7): the catalog's estimates and the per-step override."""

from decimal import Decimal

import pytest

from app.agents.llm import LLMError, require_model, use_models
from app.agents.llm.catalog import MODEL_OPTIONS, RECOMMENDED, STEP_INFO, STEPS, step_cost
from app.agents.llm.costs import price_for
from app.config import get_settings


def test_every_option_and_recommendation_has_a_price() -> None:
    assert all(price_for(m.id) for m in MODEL_OPTIONS)
    assert set(RECOMMENDED) == set(STEPS) == set(STEP_INFO)
    assert all(m in {o.id for o in MODEL_OPTIONS} for m in RECOMMENDED.values())


def test_step_cost_adds_search_fees_to_tokens() -> None:
    # research on gpt-5.4-mini: 9000 in x $0.75/M + 700 out x $4.50/M + 3 searches x $0.01
    assert step_cost("research", "gpt-5.4-mini") == Decimal("0.0067500") + Decimal(
        "0.0031500"
    ) + Decimal("0.03")
    big, small = step_cost("writing", "gpt-5.4"), step_cost("writing", "gpt-5.4-mini")
    assert big is not None and small is not None and big > small
    assert step_cost("qa", "not-a-model") is None


def test_client_choice_overrides_env_per_step() -> None:
    env = get_settings()
    with use_models({"writing": "gpt-5.4-nano", "qa": ""}):
        assert require_model("model_writing") == "gpt-5.4-nano"
        assert require_model("model_qa") == env.model_qa  # empty choice = .env
        assert require_model("model_research") == env.model_research
    assert require_model("model_writing") == env.model_writing  # reset afterwards


def test_no_choice_and_no_env_model_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "model_structure", "")
    with pytest.raises(LLMError, match="MODEL_STRUCTURE is not set"):
        require_model("model_structure")
    with use_models({"structure": "gpt-5.4-nano"}):
        assert require_model("model_structure") == "gpt-5.4-nano"
