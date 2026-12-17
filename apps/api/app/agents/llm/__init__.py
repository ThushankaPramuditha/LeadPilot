"""Shared OpenAI layer (§7). Agents import from here, never from ``openai`` directly."""

from app.agents.llm.client import (
    LLMClient,
    LLMError,
    LLMIncomplete,
    LLMRefusal,
    LLMUnavailable,
    Source,
    WebResearchResult,
    call_structured,
    call_web_research,
    get_client,
)
from app.agents.llm.costs import CostEntry, CostTracker, MemoryCostTracker

__all__ = [
    "CostEntry",
    "CostTracker",
    "LLMError",
    "LLMClient",
    "LLMIncomplete",
    "LLMRefusal",
    "LLMUnavailable",
    "MemoryCostTracker",
    "Source",
    "WebResearchResult",
    "call_structured",
    "call_web_research",
    "get_client",
]
