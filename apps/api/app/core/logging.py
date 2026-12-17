"""Structured logging; never logs secrets or full message/reply text at INFO (§11)."""

import logging

# These libraries log full request URLs at INFO. Some providers (MillionVerifier) take
# the API key in the query string, so keep them at WARNING everywhere.
_QUIET = ("httpx", "httpcore", "openai", "httpx2")


def configure_logging(level: int = logging.INFO) -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in _QUIET:
        logging.getLogger(name).setLevel(logging.WARNING)
