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
    MONID = "monid"  # company data (funding rounds, LinkedIn company posts)
    VAYNE = "vayne"  # Sales Navigator searches, run on Vayne's LinkedIn accounts
    LOOPSTER = "loopster"  # free people search and work emails (Loopster's own data)
    SNITCHER = "snitcher"  # website visitors: the "key" is the client's Snitcher webhook secret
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
    SALES_NAV = "sales_nav"  # a Sales Navigator search, run cookieless (Vayne)
    # People who reacted to or commented on a competitor's LinkedIn post (cookieless).
    COMPETITOR_ENGAGEMENT = "competitor_engagement"
    # People at companies that visited the client's website (Snitcher, then Apollo).
    WEBSITE_VISITORS = "website_visitors"
    LOOPSTER = "loopster"  # Loopster's free people search, from the profile
    HIRING = "hiring"  # people at companies hiring for the profile's roles (Loopster)


class SuppressionReason(StrEnum):
    CUSTOMER = "customer"  # existing customer
    COMPETITOR = "competitor"
    DO_NOT_CONTACT = "do_not_contact"
    UNSUBSCRIBED = "unsubscribed"
