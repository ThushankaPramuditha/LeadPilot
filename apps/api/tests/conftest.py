"""Shared pytest setup. Never calls real external services (ARCHITECTURE.md §16)."""

import os

# Deterministic settings for tests, applied before the app reads its config.
os.environ.setdefault("ENCRYPTION_KEY", "test-only-key-0123456789abcdefghijklmnop")
os.environ.setdefault("AUTH_AUDIENCE", "leadpilot-test")
os.environ.setdefault("INTERNAL_API_KEY", "test-internal-key-0123456789")
os.environ.setdefault("OPENAI_API_KEY", "sk-test-not-real")
# Pipeline models have no defaults (§7); distinct names show which setting a call used.
os.environ["MODEL_RESEARCH"] = "gpt-5.4"
os.environ["MODEL_STRUCTURE"] = "gpt-5.4-nano"
os.environ["MODEL_WRITING"] = "gpt-5.4-mini"
os.environ["MODEL_QA"] = "gpt-5-nano"
os.environ["USE_OPENAI_BATCH"] = "false"
os.environ["APP_ENV"] = "test"  # never trust the dev login key in tests
