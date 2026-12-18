"""Structured logging; never logs secrets or full message/reply text at INFO (§11)."""

import logging
import re

_TOKEN = re.compile(r"([?&]token=)[^&\s]+")


class RedactTokens(logging.Filter):
    """Webhook secrets may arrive as ``?token=`` (HeyReach): keep them out of access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _TOKEN.sub(r"\1[redacted]", a) if isinstance(a, str) else a for a in record.args
            )
        if isinstance(record.msg, str):
            record.msg = _TOKEN.sub(r"\1[redacted]", record.msg)
        return True


# These libraries log full request URLs at INFO. Some providers (MillionVerifier) take
# the API key in the query string, so keep them at WARNING everywhere.
_QUIET = ("httpx", "httpcore", "openai", "httpx2")


def configure_logging(level: int = logging.INFO) -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, RedactTokens) for f in access.filters):
        access.addFilter(RedactTokens())
