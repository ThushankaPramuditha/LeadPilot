"""Shared enums. LeadStatus is a contract (§6.1) — do not add values without updating it."""

from enum import StrEnum


class LeadStatus(StrEnum):
    NEW = "new"
    VERIFIED = "verified"
    QUALIFIED = "qualified"
    RESEARCHED = "researched"
    APPROVED = "approved"
    IN_SEQUENCE = "in_sequence"
    REPLIED = "replied"
    INTERESTED = "interested"
    NOT_NOW = "not_now"
    CLOSED = "closed"
    REJECTED = "rejected"


class ClientMode(StrEnum):
    COPILOT = "copilot"
    AUTOPILOT = "autopilot"


class UserRole(StrEnum):
    PLATFORM_ADMIN = "platform_admin"
    CLIENT_ADMIN = "client_admin"
    CLIENT_USER = "client_user"


class Channel(StrEnum):
    LINKEDIN = "linkedin"
    EMAIL = "email"


class SenderStatus(StrEnum):
    """A client's LinkedIn account or inbox being connected to the sending tools."""

    CONNECTING = "connecting"  # login running at the provider
    NEEDS_PIN = "needs_pin"  # LinkedIn sent a code; the client enters it
    CONNECTED = "connected"
    FAILED = "failed"  # see failure_reason; the client can remove it and retry


class EmailStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    RISKY = "risky"
    UNKNOWN = "unknown"


class IntegrationProvider(StrEnum):
    HEYREACH = "heyreach"
    INSTANTLY = "instantly"
    APOLLO = "apollo"
    VERIFIER = "verifier"
    SLACK = "slack"  # alerts: the "key" is the client's Slack incoming-webhook URL


class IntegrationStatus(StrEnum):
    PENDING = "pending"  # saved, not yet validated
    ACTIVE = "active"  # credentials validated
    INVALID = "invalid"  # validation failed or key revoked


class CostKind(StrEnum):
    LLM_TOKENS = "llm_tokens"
    WEB_SEARCH = "web_search"
    DATA_CREDIT = "data_credit"
    VERIFICATION = "verification"


class LeadSourceKind(StrEnum):
    APOLLO = "apollo"
    CSV = "csv"


class SuppressionReason(StrEnum):
    CUSTOMER = "customer"  # existing customer
    COMPETITOR = "competitor"
    DO_NOT_CONTACT = "do_not_contact"
    UNSUBSCRIBED = "unsubscribed"
