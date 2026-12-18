"""Error monitoring (Sentry) and readiness checks.

Sentry starts only when ``SENTRY_DSN`` is set. Events must never carry secrets or lead
content, so:

- no user info, request bodies, query parameters, cookies, headers, SQL parameters,
  OpenAI prompts or outputs, or stack-frame variables (a frame's locals can hold an
  API key, a reply or a message body): ``data_collection`` turns each off;
- ``scrub`` drops them again from every event, keeping only the method and the URL
  without its query string (webhook ``token``, ``Authorization``, ``X-Webhook-Secret``);
- breadcrumbs keep only their category and level: log messages and HTTP URLs may
  name a lead or carry a key in the query string (MillionVerifier).

``ALERT ...`` log lines (push or webhook gave up, budget reached) are logged at
WARNING/ERROR, so the logging integration sends ERROR ones to Sentry as events.
"""

from typing import Any

import sentry_sdk
from sqlalchemy import text

from app.config import get_settings

_REQUEST_KEEP = ("method", "url")
OFF: Any = {"mode": "off"}


def _strip_url(url: str) -> str:
    return url.split("?", 1)[0]


def scrub(event: dict[str, Any], _hint: dict[str, Any] | None = None) -> dict[str, Any]:
    """Remove anything that could carry a secret or lead content."""
    request = event.get("request")
    if isinstance(request, dict):
        kept = {k: request[k] for k in _REQUEST_KEEP if k in request}
        if "url" in kept and isinstance(kept["url"], str):
            kept["url"] = _strip_url(kept["url"])
        event["request"] = kept
    crumbs = event.get("breadcrumbs")
    if isinstance(crumbs, dict) and isinstance(crumbs.get("values"), list):
        crumbs["values"] = [
            {k: c[k] for k in ("category", "level", "timestamp", "type") if k in c}
            for c in crumbs["values"]
            if isinstance(c, dict)
        ]
    event.pop("user", None)
    return event


def init_sentry(component: str) -> bool:
    """Start Sentry for ``api`` or ``worker``; False when no DSN is configured."""
    settings = get_settings()
    if not settings.sentry_dsn:
        return False
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.app_env,
        server_name=component,
        max_request_body_size="never",
        data_collection={
            "user_info": False,
            "cookies": OFF,
            "http_headers": {"request": OFF},
            "http_bodies": [],
            "url_query_params": OFF,
            "gen_ai": {"inputs": False, "outputs": False},  # prompts hold lead data
            "database_query_data": False,
            "stack_frame_variables": False,
        },
        traces_sample_rate=settings.sentry_traces_sample_rate,
        before_send=scrub,  # type: ignore[arg-type]  # Event is a TypedDict over a dict
    )
    sentry_sdk.set_tag("component", component)
    return True


async def readiness() -> dict[str, str]:
    """``ok`` or the error type for each dependency (never the error text: it may hold
    a connection URL with a password)."""
    from app.core.db import system_session

    checks: dict[str, str] = {}
    try:
        async with system_session() as db:
            await db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        checks["database"] = type(exc).__name__
    try:
        import redis.asyncio as redis

        client = redis.from_url(get_settings().redis_url, socket_connect_timeout=2)
        try:
            await client.ping()
        finally:
            await client.aclose()
        checks["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        checks["redis"] = type(exc).__name__
    return checks
