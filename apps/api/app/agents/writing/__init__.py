"""Writing agent (WRT-01–05, §8.3)."""

from app.agents.writing.agent import write_messages
from app.agents.writing.schemas import (
    ALL_VARIABLES,
    CHANNEL_VARIABLES,
    EMAIL_VARIABLES,
    LINKEDIN_VARIABLES,
    MessageVariables,
    WritingClient,
    WritingLead,
    variables_for,
)

__all__ = [
    "ALL_VARIABLES",
    "CHANNEL_VARIABLES",
    "EMAIL_VARIABLES",
    "LINKEDIN_VARIABLES",
    "MessageVariables",
    "WritingClient",
    "WritingLead",
    "variables_for",
    "write_messages",
]
