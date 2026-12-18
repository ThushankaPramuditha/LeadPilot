import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.auth import AuthError
from tests.jwt_helpers import _PRIVATE_KEY, make_token, test_verifier


def test_valid_token() -> None:
    assert test_verifier().verify(make_token("user_123"))["sub"] == "user_123"


def test_expired_token() -> None:
    with pytest.raises(AuthError):
        test_verifier().verify(make_token("user_123", ttl=-10))


def test_wrong_audience() -> None:
    with pytest.raises(AuthError):
        test_verifier().verify(make_token("user_123", audience="someone-else"))


def test_signed_by_other_key() -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    token = jwt.encode({"sub": "x", "aud": "leadpilot-test", "exp": 9999999999}, other, "RS256")
    with pytest.raises(AuthError):
        test_verifier().verify(token)


def test_unsigned_token_rejected() -> None:
    token = jwt.encode({"sub": "x", "aud": "leadpilot-test", "exp": 9999999999}, None, "none")
    with pytest.raises(AuthError):
        test_verifier().verify(token)


def test_missing_sub_rejected() -> None:
    token = jwt.encode({"aud": "leadpilot-test", "exp": 9999999999}, _PRIVATE_KEY, "RS256")
    with pytest.raises(AuthError):
        test_verifier().verify(token)
