"""A real ``AsyncOpenAI`` client wired to a scripted in-memory transport.

The SDK's own request building and response parsing still run; only the network is
replaced. Agent tests queue recorded responses (``tests/fixtures/openai/*.json``)
and inspect what was sent.
"""

import copy
import json
from collections import deque
from pathlib import Path
from typing import Any

import httpx2
from openai import AsyncOpenAI

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "openai"


def load_response(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))
    return data


def structured_response(payload: dict[str, Any], model: str = "gpt-5-mini") -> dict[str, Any]:
    """A completed Responses API body whose output text is ``payload`` as JSON."""
    body = copy.deepcopy(load_response("structured_ok"))
    body["model"] = model
    body["output"][-1]["content"][0]["text"] = json.dumps(payload)
    return body


class FakeOpenAI:
    """Queue responses with ``reply``; every request is kept in ``requests``."""

    def __init__(self) -> None:
        self._queue: deque[tuple[int, dict[str, Any] | str, dict[str, str]]] = deque()
        self.requests: list[dict[str, Any]] = []
        self.urls: list[str] = []  # "METHOD /path" of each request
        self.client = AsyncOpenAI(
            api_key="sk-test",
            base_url="https://openai.test/v1",
            max_retries=0,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle)),
        )

    def reply(
        self,
        body: dict[str, Any] | str,  # a str is sent as plain text (e.g. a Batch JSONL file)
        status: int = 200,
        headers: dict[str, str] | None = None,
    ) -> "FakeOpenAI":
        self._queue.append((status, body, headers or {}))
        return self

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        try:
            self.requests.append(json.loads(request.content or b"{}"))
        except (UnicodeDecodeError, json.JSONDecodeError):  # multipart file upload
            self.requests.append({"_raw": request.content.decode("utf-8", "replace")})
        self.urls.append(f"{request.method} {request.url.path}")
        if not self._queue:
            raise AssertionError(f"unexpected OpenAI request: {request.method} {request.url}")
        status, body, headers = self._queue.popleft()
        if isinstance(body, str):
            return httpx2.Response(status, text=body, headers=headers)
        return httpx2.Response(status, json=body, headers=headers)

    @property
    def pending(self) -> int:
        return len(self._queue)


def error_body(
    message: str, code: str | None = None, type_: str = "server_error"
) -> dict[str, Any]:
    return {"error": {"message": message, "type": type_, "code": code, "param": None}}
