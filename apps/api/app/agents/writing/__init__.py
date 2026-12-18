"""Writing agent (WRT-01–05, §8.3)."""

from app.agents.writing.agent import (
    WrittenMessages,
    brief_json,
    client_profile,
    read_draft,
    rewrite_messages,
    write_messages,
    writing_request,
)
from app.agents.writing.schemas import (
    ALL_VARIABLES,
    CHANNEL_VARIABLES,
    CHAR_LIMITS,
    EMAIL_VARIABLES,
    LINKEDIN_VARIABLES,
    WORD_LIMITS,
    MessageDraft,
    MessageVariables,
    WritingClient,
    WritingLead,
    variables_for,
)

__all__ = [
    "ALL_VARIABLES",
    "CHANNEL_VARIABLES",
    "CHAR_LIMITS",
    "EMAIL_VARIABLES",
    "LINKEDIN_VARIABLES",
    "WORD_LIMITS",
    "MessageDraft",
    "MessageVariables",
    "WritingClient",
    "WritingLead",
    "WrittenMessages",
    "brief_json",
    "client_profile",
    "read_draft",
    "rewrite_messages",
    "variables_for",
    "write_messages",
    "writing_request",
]
