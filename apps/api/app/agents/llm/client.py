"""The only place that talks to OpenAI (§7).

- ``call_structured``: Responses API with strict JSON-schema output, validated into a
  Pydantic model.
- ``call_web_research``: Responses API with the ``web_search`` tool; returns text plus
  the ``url_citation`` sources.

Never combine the two in one call: research first, then structure in a second call.
``structured_params`` / ``parse_structured`` are the two halves of ``call_structured``,
so the Batch API path (``batch.py``) sends and reads exactly the same requests.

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
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import openai
from openai import AsyncOpenAI
from openai.lib._pydantic import to_strict_json_schema  # the SDK's own strict-mode converter
from openai.types.responses import Response
from pydantic import BaseModel, ValidationError

from app.agents.llm.costs import CostEntry, CostTracker, TokenUsage, entries_for_call
from app.agents.llm.retry import is_retryable, with_retries
from app.config import get_settings

log = logging.getLogger(__name__)

LLMClient = AsyncOpenAI  # agents type their ``client`` argument with this, not openai
LLMResponse = Response  # a raw response, e.g. one Batch API result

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
    # Where in ``text`` each URL is first cited, to split notes into sections.
    cited_at: dict[str, int] = field(default_factory=dict)

    @property
    def source_urls(self) -> set[str]:
        return {s.url for s in self.sources}


# One client per event loop: its connection pool is bound to the loop that created it,
# and Celery tasks may each run in a fresh loop.
_clients: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, AsyncOpenAI]" = (
    weakref.WeakKeyDictionary()
)


# The current client's model choices ({step: model}, steps as in catalog.STEPS), set by
# the services around agent calls with ``use_models``. Unset steps use .env.
_client_models: ContextVar[Mapping[str, str] | None] = ContextVar("client_models", default=None)


@contextmanager
def use_models(models: Mapping[str, str] | None) -> Iterator[None]:
    """Run agent calls with a client's model choices (falling back to .env per step)."""
    token = _client_models.set({k: v for k, v in (models or {}).items() if v})
    try:
        yield
    finally:
        _client_models.reset(token)


def require_model(setting: str) -> str:
    """The model for a step setting (e.g. "model_writing"): the client's choice, else
    the .env value; LLMError when neither is set."""
    chosen = (_client_models.get() or {}).get(setting.removeprefix("model_"))
    value: str = chosen or getattr(get_settings(), setting)
    if not value.strip():
        raise LLMError(
            f"{setting.upper()} is not set: choose a model in Settings or set it in .env"
        )
    return value.strip()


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


def _citations(resp: Response) -> tuple[list[Source], dict[str, int]]:
    """Cited sources in order, and each URL's first position in ``resp.output_text``
    (which joins the output_text parts in this same order)."""
    seen: dict[str, Source] = {}
    first_at: dict[str, int] = {}
    offset = 0
    for item in resp.output:
        if item.type != "message":
            continue
        for part in item.content:
            if part.type != "output_text":
                continue
            for ann in part.annotations or []:
                if ann.type == "url_citation" and ann.url not in seen:
                    seen[ann.url] = Source(url=ann.url, title=ann.title)
                    first_at[ann.url] = offset + ann.start_index
            offset += len(part.text)
    return list(seen.values()), first_at


def cost_entries(resp: Response, name: str, model: str, *, batch: bool = False) -> list[CostEntry]:
    """The cost entries of one response (Batch results are billed at half price)."""
    return entries_for_call(
        resp.model or model, _usage(resp), _web_search_count(resp), call=name, batch=batch
    )


async def _create(
    client: AsyncOpenAI,
    costs: CostTracker,
    name: str,
    model: str,
    **params: Any,
) -> Response:
    """Send one request (with retries) and record its cost before anything can fail."""
    if not model:
        raise LLMError(f"{name}: no model configured")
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
    await costs.record(cost_entries(resp, name, model))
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


def structured_params(
    prompt: str,
    schema: type[BaseModel],
    name: str,
    *,
    instructions: str | None = None,
    max_output_tokens: int | None = None,
) -> dict[str, Any]:
    """Request body (minus the model) for strict JSON output matching ``schema``.
    Static ``instructions`` go first so OpenAI's prompt cache can reuse them."""
    params: dict[str, Any] = {
        "input": prompt,
        "text": {
            "format": {
                "type": "json_schema",
                "name": name,
                "schema": to_strict_json_schema(schema),
                "strict": True,
            }
        },
    }
    if instructions is not None:
        params["instructions"] = instructions
    if max_output_tokens is not None:
        params["max_output_tokens"] = max_output_tokens
    return params


def parse_structured[T: BaseModel](resp: Response, schema: type[T], name: str) -> T:
    _check_finished(resp, name)
    try:
        return schema.model_validate_json(resp.output_text)
    except ValidationError as exc:
        raise LLMError(f"{name}: output does not match {schema.__name__}: {exc}") from exc


async def call_structured[T: BaseModel](
    model: str,
    prompt: str,
    schema: type[T],
    name: str,
    *,
    costs: CostTracker,
    instructions: str | None = None,
    max_output_tokens: int | None = None,
    client: AsyncOpenAI | None = None,
) -> T:
    """Ask for JSON matching ``schema`` (strict mode) and return it validated.

    ``name`` labels the schema for OpenAI, the call in logs and its cost records, e.g.
    "research_brief". ``max_output_tokens`` includes reasoning tokens.
    """
    resp = await _create(
        client or get_client(),
        costs,
        name,
        model,
        **structured_params(
            prompt,
            schema,
            name,
            instructions=instructions,
            max_output_tokens=max_output_tokens,
        ),
        timeout=STRUCTURED_TIMEOUT_S,
    )
    return parse_structured(resp, schema, name)


async def call_web_research(
    model: str,
    prompt: str,
    *,
    costs: CostTracker,
    name: str = "web_research",
    instructions: str | None = None,
    search_context_size: str | None = None,
    client: AsyncOpenAI | None = None,
) -> WebResearchResult:
    """Let the model search the web; return its notes and the URLs it cited.
    ``search_context_size`` (low | medium | high) bounds the page content each search
    adds to the input, which is billed as input tokens."""
    tool: dict[str, Any] = {"type": "web_search"}
    if search_context_size:
        tool["search_context_size"] = search_context_size
    resp = await _create(
        client or get_client(),
        costs,
        name,
        model,
        input=prompt,
        instructions=instructions,
        tools=[tool],
        timeout=WEB_RESEARCH_TIMEOUT_S,
    )
    _check_finished(resp, name)
    sources, cited_at = _citations(resp)
    return WebResearchResult(
        text=resp.output_text,
        sources=sources,
        web_searches=_web_search_count(resp),
        cited_at=cited_at,
    )
