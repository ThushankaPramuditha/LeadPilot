"""Identity normalisation used for dedupe, suppression and webhook matching (§10.5).

LinkedIn URLs: lowercase, no query string or fragment, no trailing slash. We also
fold scheme and host variants (http, linkedin.com, uk.linkedin.com) to
``https://www.linkedin.com`` so the same profile always produces one key.
"""

import re
from urllib.parse import urlsplit

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")
_LINKEDIN_HOST_RE = re.compile(r"^([a-z]{2,3}\.)?(www\.)?linkedin\.com$")


def normalize_email(value: str | None) -> str | None:
    """Lowercased, trimmed email, or None if empty. Raises ValueError if malformed."""
    if value is None or not value.strip():
        return None
    email = value.strip().lower()
    if not _EMAIL_RE.match(email):
        raise ValueError(f"invalid email: {value!r}")
    return email


def email_domain(email: str | None) -> str | None:
    return email.rsplit("@", 1)[1] if email and "@" in email else None


def normalize_domain(value: str | None) -> str | None:
    """'https://www.Acme.com/about' -> 'acme.com'. None if empty."""
    if value is None or not value.strip():
        return None
    raw = value.strip().lower()
    host = urlsplit(raw if "://" in raw else f"//{raw}").hostname or ""
    host = host.removeprefix("www.").rstrip(".")
    if "." not in host:
        raise ValueError(f"invalid domain: {value!r}")
    return host


def normalize_linkedin_url(value: str | None) -> str | None:
    """Canonical LinkedIn URL, or None if empty. Raises ValueError if not LinkedIn."""
    if value is None or not value.strip():
        return None
    raw = value.strip().lower()
    parts = urlsplit(raw if "://" in raw else f"https://{raw}")
    if not _LINKEDIN_HOST_RE.match(parts.hostname or ""):
        raise ValueError(f"not a LinkedIn URL: {value!r}")
    path = parts.path.rstrip("/")
    if not path:
        raise ValueError(f"LinkedIn URL has no profile path: {value!r}")
    return f"https://www.linkedin.com{path}"
