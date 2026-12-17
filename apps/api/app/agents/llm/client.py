"""get_client, call_structured, call_web_research; retries; model names from config (§7)."""

from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


def get_client():  # type: ignore[no-untyped-def]
    """Lazily create one AsyncOpenAI client."""
    raise NotImplementedError


async def call_structured[T: BaseModel](model: str, prompt: str, schema: type[T], name: str) -> T:
    """Responses API with strict json_schema output; returns a validated Pydantic object."""
    raise NotImplementedError


async def call_web_research(model: str, prompt: str) -> tuple[str, list[str]]:
    """Responses API with the web_search tool; returns (text, url_citation sources)."""
    raise NotImplementedError
