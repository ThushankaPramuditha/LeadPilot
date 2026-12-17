"""Sign test JWTs with a throwaway RSA key."""

import time
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.auth import StaticKeyVerifier

AUDIENCE = "leadpilot-test"
_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(sub: str, *, audience: str = AUDIENCE, ttl: int = 300, **extra: Any) -> str:
    claims = {"sub": sub, "aud": audience, "exp": int(time.time()) + ttl, **extra}
    return jwt.encode(claims, _PRIVATE_KEY, algorithm="RS256")


def test_verifier() -> StaticKeyVerifier:
    return StaticKeyVerifier(_PRIVATE_KEY.public_key(), AUDIENCE)


test_verifier.__test__ = False  # type: ignore[attr-defined]  # not a pytest test
