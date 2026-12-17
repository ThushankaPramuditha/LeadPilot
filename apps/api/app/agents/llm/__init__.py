"""Shared OpenAI layer (§7). Agents import from here, never from ``openai`` directly."""

from app.agents.llm.client import (
    LLMError,
    LLMIncomplete,
    LLMRefusal,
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
    "LLMIncomplete",
    "LLMRefusal",
    "MemoryCostTracker",
    "Source",
    "WebResearchResult",
    "call_structured",
    "call_web_research",
    "get_client",
]
