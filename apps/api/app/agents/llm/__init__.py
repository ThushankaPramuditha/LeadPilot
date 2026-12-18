"""Shared OpenAI layer (§7). Agents import from here, never from ``openai`` directly."""

from app.agents.llm.client import (
    LLMClient,
    LLMError,
    LLMIncomplete,
    LLMRefusal,
    LLMResponse,
    LLMUnavailable,
    Source,
    WebResearchResult,
    call_structured,
    call_web_research,
    cost_entries,
    get_client,
    parse_structured,
    require_model,
    structured_params,
    use_models,
)
from app.agents.llm.costs import CostEntry, CostTracker, MemoryCostTracker

__all__ = [
    "CostEntry",
    "CostTracker",
    "LLMError",
    "LLMClient",
    "LLMIncomplete",
    "LLMRefusal",
    "LLMResponse",
    "LLMUnavailable",
    "MemoryCostTracker",
    "Source",
    "WebResearchResult",
    "call_structured",
    "call_web_research",
    "cost_entries",
    "get_client",
    "parse_structured",
    "require_model",
    "structured_params",
    "use_models",
]
