"""Milestone 11: Sentry events never carry secrets or lead content."""

from app.core.monitoring import init_sentry, scrub


def test_scrub_keeps_only_method_and_path() -> None:
    event = {
        "request": {
            "method": "POST",
            "url": "https://api.example/webhooks/heyreach/abc?token=s3cr3t",
            "headers": {"Authorization": "Bearer x", "X-Webhook-Secret": "y"},
            "cookies": {"session": "z"},
            "data": {"reply_text": "private"},
            "query_string": "token=s3cr3t",
        },
        "user": {"email": "ana@example.com"},
        "breadcrumbs": {
            "values": [
                {
                    "category": "httpx",
                    "level": "info",
                    "message": "GET https://api.millionverifier.com/api/v3/?api=KEY",
                    "data": {"url": "https://api.millionverifier.com/api/v3/?api=KEY"},
                }
            ]
        },
    }
    out = scrub(event)
    assert out["request"] == {"method": "POST", "url": "https://api.example/webhooks/heyreach/abc"}
    assert "user" not in out
    assert out["breadcrumbs"]["values"] == [{"category": "httpx", "level": "info"}]
    text = str(out)
    for secret in ("s3cr3t", "Bearer", "private", "KEY", "ana@example.com"):
        assert secret not in text


def test_sentry_is_off_without_a_dsn() -> None:
    assert init_sentry("api") is False
