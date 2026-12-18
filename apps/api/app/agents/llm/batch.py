"""OpenAI Batch API (§7): send many Responses requests as one job, billed at half price,
with results within 24 hours.

Only structured calls (brief structuring, message writing) go through here: Batch
does not run the ``web_search`` tool, so research stays live. A request body is built
with ``client.structured_params`` and its result read with ``client.parse_structured``,
so a batched call behaves exactly like a live one.
"""

import io
import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

import openai
from openai import AsyncOpenAI
from openai.types.responses import Response

from app.agents.llm.client import LLMError, LLMUnavailable, get_client
from app.agents.llm.retry import is_retryable

log = logging.getLogger(__name__)

ENDPOINT: Literal["/v1/responses"] = "/v1/responses"
# Batch states after which nothing more will happen.
FINISHED = {"completed", "failed", "expired", "cancelled"}


@dataclass(frozen=True)
class BatchRequest:
    custom_id: str  # unique within the batch; we use the job row's id
    model: str
    params: dict[str, Any]  # from structured_params()


@dataclass(frozen=True)
class BatchState:
    status: str  # validating | in_progress | finalizing | completed | failed | expired ...
    output_file_id: str | None
    error_file_id: str | None

    @property
    def finished(self) -> bool:
        return self.status in FINISHED


@dataclass(frozen=True)
class BatchItem:
    response: Response | None  # None when this request failed
    error: str | None = None


def _wrap(exc: openai.APIError, what: str) -> LLMError:
    if is_retryable(exc):
        return LLMUnavailable(f"batch {what}: OpenAI unavailable ({type(exc).__name__})")
    return LLMError(f"batch {what}: OpenAI rejected the request ({type(exc).__name__})")


def jsonl(requests: list[BatchRequest]) -> bytes:
    lines = [
        json.dumps(
            {
                "custom_id": r.custom_id,
                "method": "POST",
                "url": ENDPOINT,
                "body": {"model": r.model, **r.params},
            }
        )
        for r in requests
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


async def submit(requests: list[BatchRequest], *, client: AsyncOpenAI | None = None) -> str:
    """Upload the requests and start a batch; returns its id."""
    if not requests:
        raise ValueError("nothing to submit")
    client = client or get_client()
    try:
        upload = await client.files.create(
            file=("leadpilot-batch.jsonl", io.BytesIO(jsonl(requests))), purpose="batch"
        )
        batch = await client.batches.create(
            input_file_id=upload.id, endpoint=ENDPOINT, completion_window="24h"
        )
    except openai.APIError as exc:
        raise _wrap(exc, "submit") from exc
    log.info("openai:batch submitted id=%s requests=%d", batch.id, len(requests))
    return batch.id


async def state(batch_id: str, *, client: AsyncOpenAI | None = None) -> BatchState:
    client = client or get_client()
    try:
        batch = await client.batches.retrieve(batch_id)
    except openai.APIError as exc:
        raise _wrap(exc, "status") from exc
    return BatchState(batch.status, batch.output_file_id, batch.error_file_id)


async def _lines(file_id: str, client: AsyncOpenAI) -> list[dict[str, Any]]:
    try:
        content = await client.files.content(file_id)
    except openai.APIError as exc:
        raise _wrap(exc, "results") from exc
    return [json.loads(line) for line in content.text.splitlines() if line.strip()]


async def results(
    current: BatchState, *, client: AsyncOpenAI | None = None
) -> dict[str, BatchItem]:
    """Each finished request's response (or error), by custom_id."""
    client = client or get_client()
    items: dict[str, BatchItem] = {}
    for file_id in (current.output_file_id, current.error_file_id):
        if not file_id:
            continue
        for line in await _lines(file_id, client):
            custom_id = str(line.get("custom_id"))
            response = line.get("response") or {}
            if line.get("error") or response.get("status_code") != 200:
                detail = line.get("error") or (response.get("body") or {}).get("error")
                items[custom_id] = BatchItem(None, str(detail)[:500] if detail else "failed")
                continue
            items[custom_id] = BatchItem(Response.model_validate(response["body"]))
    return items
