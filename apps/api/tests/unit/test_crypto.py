import pytest

from app.core.crypto import (
    CryptoError,
    LocalKeyWrapper,
    decrypt_secret,
    encrypt_secret,
    generate_webhook_secret,
    hash_webhook_secret,
    verify_webhook_secret,
)

KEY_A = LocalKeyWrapper("a" * 40)
KEY_B = LocalKeyWrapper("b" * 40)


def test_round_trip() -> None:
    token = encrypt_secret("sk-live-123", "client-1:apollo", KEY_A)
    assert "sk-live-123" not in token
    assert decrypt_secret(token, "client-1:apollo", KEY_A) == "sk-live-123"


def test_each_encryption_uses_fresh_keys() -> None:
    assert encrypt_secret("same", "ctx", KEY_A) != encrypt_secret("same", "ctx", KEY_A)


def test_wrong_context_fails() -> None:
    token = encrypt_secret("secret", "client-1:apollo", KEY_A)
    with pytest.raises(CryptoError):
        decrypt_secret(token, "client-2:apollo", KEY_A)


def test_wrong_key_fails() -> None:
    token = encrypt_secret("secret", "ctx", KEY_A)
    with pytest.raises(CryptoError):
        decrypt_secret(token, "ctx", KEY_B)


@pytest.mark.parametrize("token", ["", "garbage", "v1:local:!!:!!", "v9:local:aa:bb"])
def test_malformed_fails(token: str) -> None:
    with pytest.raises(CryptoError):
        decrypt_secret(token, "ctx", KEY_A)


def test_tampered_ciphertext_fails() -> None:
    token = encrypt_secret("secret", "ctx", KEY_A)
    head, last = token.rsplit(":", 1)
    flipped = last[:-2] + ("A" if last[-2] != "A" else "B") + last[-1]
    with pytest.raises(CryptoError):
        decrypt_secret(f"{head}:{flipped}", "ctx", KEY_A)


def test_short_local_key_rejected() -> None:
    with pytest.raises(ValueError):
        LocalKeyWrapper("short")


def test_webhook_secret_hashing() -> None:
    secret = generate_webhook_secret()
    stored = hash_webhook_secret(secret)
    assert secret not in stored
    assert verify_webhook_secret(secret, stored)
    assert not verify_webhook_secret(secret + "x", stored)
