"""Shared pytest setup. Never calls real external services (ARCHITECTURE.md §16)."""

import os

# Deterministic settings for tests, applied before the app reads its config.
os.environ.setdefault("ENCRYPTION_KEY", "test-only-key-0123456789abcdefghijklmnop")
os.environ.setdefault("AUTH_AUDIENCE", "leadpilot-test")
os.environ.setdefault("INTERNAL_API_KEY", "test-internal-key-0123456789")
os.environ.setdefault("OPENAI_API_KEY", "sk-test-not-real")
os.environ["APP_ENV"] = "test"  # never trust the dev login key in tests
