"""JWT verification (ARCHITECTURE.md §3, §11).

Users sign in to the Next.js app with Auth.js (Google or email + password). For
each API call the Next.js server mints a short-lived RS256 JWT whose ``sub`` is the
user's id and sends it as ``Authorization: Bearer <token>``. We verify signature,
expiry and audience with the web server's public key (``AUTH_PUBLIC_KEY_PATH``),
then load the user in ``core/tenancy.py``.
"""

from functools import lru_cache
from typing import Any, Protocol

import jwt
from cryptography.hazmat.primitives import serialization

from app.config import get_settings

ALGORITHMS = ["RS256", "ES256"]


class AuthError(Exception):
    """Token missing, malformed, expired, or not signed by a trusted key."""


class TokenVerifier(Protocol):
    def verify(self, token: str) -> dict[str, Any]: ...


def _decode(token: str, key: Any, audience: str | None) -> dict[str, Any]:
    try:
        claims: dict[str, Any] = jwt.decode(
            token,
            key,
            algorithms=ALGORITHMS,
            audience=audience or None,
            options={"require": ["exp", "sub"], "verify_aud": bool(audience)},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(str(exc)) from exc
    return claims


class JWKSVerifier:
    """Verifies tokens against the provider's published JWKS (keys cached by PyJWT)."""

    def __init__(self, jwks_url: str, audience: str | None) -> None:
        self._jwks = jwt.PyJWKClient(jwks_url, cache_keys=True)
        self._audience = audience

    def verify(self, token: str) -> dict[str, Any]:
        try:
            key = self._jwks.get_signing_key_from_jwt(token).key
        except jwt.PyJWTError as exc:
            raise AuthError(str(exc)) from exc
        return _decode(token, key, self._audience)


class StaticKeyVerifier:
    """Verifies tokens against one known public key. For tests and local tooling."""

    def __init__(self, public_key: Any, audience: str | None) -> None:
        self._key = public_key
        self._audience = audience

    def verify(self, token: str) -> dict[str, Any]:
        return _decode(token, self._key, self._audience)


@lru_cache
def get_token_verifier() -> TokenVerifier:
    settings = get_settings()
    if settings.auth_jwks_url:
        return JWKSVerifier(settings.auth_jwks_url, settings.auth_audience)
    if settings.auth_public_key_path:
        with open(settings.auth_public_key_path, "rb") as fh:
            public_key = serialization.load_pem_public_key(fh.read())
        return StaticKeyVerifier(public_key, settings.auth_audience)
    raise RuntimeError("Set AUTH_PUBLIC_KEY_PATH (or AUTH_JWKS_URL) to verify API tokens")
