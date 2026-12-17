"""Password hashing for email + password sign-in (Argon2id, OWASP-recommended).

Only hashes are stored (``users.password_hash``). ``verify`` also reports when a
stored hash uses old parameters so it can be upgraded on the next successful login.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 10
MAX_LENGTH = 200

_hasher = PasswordHasher()
# Verified against when the email is unknown, so response time does not reveal
# whether an account exists.
_DUMMY_HASH = _hasher.hash("not-a-real-password-just-for-timing")


def validate_new(password: str) -> None:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Password must be at least {MIN_LENGTH} characters")
    if len(password) > MAX_LENGTH:
        raise ValueError(f"Password must be at most {MAX_LENGTH} characters")
    if password.strip() != password:
        raise ValueError("Password must not start or end with spaces")


def hash_password(password: str) -> str:
    validate_new(password)
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> tuple[bool, bool]:
    """(matches, needs_rehash). A missing hash never matches but costs the same time."""
    try:
        _hasher.verify(stored_hash or _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False
    if stored_hash is None:
        return False, False
    return True, _hasher.check_needs_rehash(stored_hash)
