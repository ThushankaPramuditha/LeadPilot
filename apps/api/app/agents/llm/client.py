"""The only place that talks to OpenAI (§7).

- ``call_structured``: Responses API with strict JSON-schema output, validated into a
  Pydantic model.
- ``call_web_research``: Responses API with the ``web_search`` tool; returns text plus
  the ``url_citation`` sources.

Never combine the two in one call: research first, then structure in a second call.

OpenAI's own exceptions never escape: failures surface as ``LLMError`` subclasses.

Every call reports its token and web-search cost to the ``CostTracker`` passed in,
even when the answer is then rejected (refusal, truncation, invalid JSON): the
tokens were still billed. Model names always come from config, never literals.

Agents receive the client as an argument (default: ``get_client()``), so tests can
pass one wired to a fake transport.
"""

import asyncio
import logging
import time
import weakref
from dataclasses import dataclass
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.lib._pydantic import to_strict_json_schema  # the SDK's own strict-mode converter
from openai.types.responses import Response
from pydantic import BaseModel, ValidationError

from app.agents.llm.costs import CostTracker, TokenUsage, entries_for_call
from app.agents.llm.retry import is_retryable, with_retries
from app.config import get_settings

log = logging.getLogger(__name__)

LLMClient = AsyncOpenAI  # agents type their ``client`` argument with this, not openai

STRUCTURED_TIMEOUT_S = 120.0
WEB_RESEARCH_TIMEOUT_S = 300.0  # searches with reasoning can take minutes


class LLMError(Exception):
    """The call completed but produced no usable answer."""


class LLMUnavailable(LLMError):
    """OpenAI could not be reached, or kept failing (rate limit, 5xx) after retries."""


class LLMRefusal(LLMError):
    """The model declined to answer."""


class LLMIncomplete(LLMError):
    """The response stopped early (e.g. max output tokens, content filter)."""


@dataclass(frozen=True)
class Source:
    url: str
    title: str


@dataclass(frozen=True)
class WebResearchResult:
    text: str
    sources: list[Source]  # cited URLs, deduplicated, in order of first citation
    web_searches: int

    @property
    def source_urls(self) -> set[str]:
        return {s.url for s in self.sources}


# One client per event loop: its connection pool is bound to the loop that created it,
# and Celery tasks may each run in a fresh loop.
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncOpenAI]" = (
    weakref.WeakKeyDictionary()
)


def get_client() -> AsyncOpenAI:
    """The shared AsyncOpenAI client for the running event loop, created on first use."""
    loop = asyncio.get_running_loop()
    client = _clients.get(loop)
    if client is None:
        api_key = get_settings().openai_api_key
        if not api_key:
            raise LLMError("OPENAI_API_KEY is not configured")
        client = AsyncOpenAI(api_key=api_key, max_retries=0)  # retries: see retry.py
        _clients[loop] = client
    return client


# ---------------------------------------------------------------- response helpers


def _usage(resp: Response) -> TokenUsage | None:
    usage = resp.usage
    if usage is None:
        return None
    details = getattr(usage, "input_tokens_details", None)
    return TokenUsage(
        input_tokens=usage.input_tokens,
        cached_input_tokens=getattr(details, "cached_tokens", 0) or 0,
        output_tokens=usage.output_tokens,
    )


def _web_search_count(resp: Response) -> int:
    return sum(1 for item in resp.output if item.type == "web_search_call")


def _refusal(resp: Response) -> str | None:
    for item in resp.output:
        if item.type == "message":
            for part in item.content:
                if part.type == "refusal":
                    return part.refusal
    return None


def _check_finished(resp: Response, name: str) -> None:
    if resp.status == "failed":
        detail = resp.error.message if resp.error else "unknown error"
        raise LLMError(f"{name}: response failed: {detail}")
    if resp.status == "incomplete":
        reason = resp.incomplete_details.reason if resp.incomplete_details else None
        raise LLMIncomplete(f"{name}: response incomplete ({reason or 'unknown reason'})")
    if (refusal := _refusal(resp)) is not None:
        raise LLMRefusal(f"{name}: model refused: {refusal[:200]}")


def _citations(resp: Response) -> list[Source]:
    seen: dict[str, Source] = {}
    for item in resp.output:
        if item.type != "message":
            continue
        for part in item.content:
            if part.type != "output_text":
                continue
            for ann in part.annotations or []:
                if ann.type == "url_citation" and ann.url not in seen:
                    seen[ann.url] = Source(url=ann.url, title=ann.title)
    return list(seen.values())


async def _create(
    client: AsyncOpenAI,
    costs: CostTracker,
    name: str,
    model: str,
    **params: Any,
) -> Response:
    """Send one request (with retries) and record its cost before anything can fail."""
    started = time.monotonic()
    try:
        resp: Response = await with_retries(
            lambda: client.responses.create(model=model, **params),
            label=f"openai:{name}",
        )
    except openai.APIError as exc:  # callers only ever see LLMError subclasses
        if is_retryable(exc):
            raise LLMUnavailable(f"{name}: OpenAI unavailable ({type(exc).__name__})") from exc
        raise LLMError(f"{name}: OpenAI rejected the request ({type(exc).__name__})") from exc
    usage = _usage(resp)
    searches = _web_search_count(resp)
    await costs.record(entries_for_call(resp.model or model, usage, searches))
    log.info(
        "openai:%s model=%s status=%s tokens=%s searches=%d %.1fs",
        name,
        resp.model or model,
        resp.status,
        usage.total if usage else "?",
        searches,
        time.monotonic() - started,
    )
    return resp


# ---------------------------------------------------------------- public API


async def call_structured[T: BaseModel](
    model: str,
    prompt: str,
    schema: type[T],
    name: str,
    *,
    costs: CostTracker,
    instructions: str | None = None,
    client: AsyncOpenAI | None = None,
) -> T:
    """Ask for JSON matching ``schema`` (strict mode) and return it validated.

    ``name`` labels the schema for OpenAI and the call in logs, e.g. "research_brief".
    """
    resp = await _create(
        client or get_client(),
        costs,
        name,
        model,
        input=prompt,
        instructions=instructions,
        text={
            "format": {
                "type": "json_schema",
                "name": name,
                "schema": to_strict_json_schema(schema),
                "strict": True,
            }
        },
        timeout=STRUCTURED_TIMEOUT_S,
    )
    _check_finished(resp, name)
    try:
        return schema.model_validate_json(resp.output_text)
    except ValidationError as exc:
        raise LLMError(f"{name}: output does not match {schema.__name__}: {exc}") from exc


async def call_web_research(
    model: str,
    prompt: str,
    *,
    costs: CostTracker,
    name: str = "web_research",
    instructions: str | None = None,
    client: AsyncOpenAI | None = None,
) -> WebResearchResult:
    """Let the model search the web; return its notes and the URLs it cited."""
    resp = await _create(
        client or get_client(),
        costs,
        name,
        model,
        input=prompt,
        instructions=instructions,
        tools=[{"type": "web_search"}],
        timeout=WEB_RESEARCH_TIMEOUT_S,
    )
    _check_finished(resp, name)
    return WebResearchResult(
        text=resp.output_text,
        sources=_citations(resp),
        web_searches=_web_search_count(resp),
    )
