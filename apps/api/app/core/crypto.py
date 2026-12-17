"""Envelope encryption of client API keys (SEC-02, ARCHITECTURE.md §11).

Each secret gets a fresh random data key (DEK). The secret is sealed with the
DEK using AES-256-GCM, and the DEK is wrapped by a key-encryption key (KEK).
Only the wrapped DEK is stored, alongside the ciphertext:

    v1:<kek_id>:<b64 wrapped_dek>:<b64 nonce+ciphertext>

``context`` (e.g. ``"<client_id>:<provider>"``) is bound as associated data, so a
ciphertext copied to another row fails to decrypt.

KEK sources: ``ENCRYPTION_KEY`` for local dev; a cloud KMS (``KMS_KEY_ID``) in
production, plugged in as another ``KeyWrapper``. Decrypt only inside
``providers/factory.py``; never log plaintext.
"""

import base64
import hashlib
import hmac
import os
import secrets
from functools import lru_cache
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import get_settings

_VERSION = "v1"
_NONCE_BYTES = 12
_MIN_LOCAL_KEY_CHARS = 32


class CryptoError(Exception):
    """Ciphertext is malformed, tampered with, or sealed under another key/context."""


class KeyWrapper(Protocol):
    key_id: str

    def wrap(self, dek: bytes) -> bytes: ...

    def unwrap(self, wrapped: bytes) -> bytes: ...


class LocalKeyWrapper:
    """KEK derived from a local secret. Development and tests only."""

    def __init__(self, secret: str) -> None:
        if len(secret) < _MIN_LOCAL_KEY_CHARS:
            raise ValueError(f"ENCRYPTION_KEY must be at least {_MIN_LOCAL_KEY_CHARS} characters")
        self._kek = HKDF(
            algorithm=hashes.SHA256(), length=32, salt=None, info=b"leadpilot-kek-v1"
        ).derive(secret.encode())
        self.key_id = "local"

    def wrap(self, dek: bytes) -> bytes:
        nonce = os.urandom(_NONCE_BYTES)
        return nonce + AESGCM(self._kek).encrypt(nonce, dek, b"dek")

    def unwrap(self, wrapped: bytes) -> bytes:
        return AESGCM(self._kek).decrypt(wrapped[:_NONCE_BYTES], wrapped[_NONCE_BYTES:], b"dek")


@lru_cache
def get_key_wrapper() -> KeyWrapper:
    settings = get_settings()
    if settings.kms_key_id:
        raise NotImplementedError("KMS key wrapper not implemented yet; cloud provider TBD")
    if settings.encryption_key:
        return LocalKeyWrapper(settings.encryption_key)
    raise RuntimeError("No key-encryption key configured: set KMS_KEY_ID or ENCRYPTION_KEY")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode()


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data.encode())


def encrypt_secret(plaintext: str, context: str, wrapper: KeyWrapper | None = None) -> str:
    wrapper = wrapper or get_key_wrapper()
    dek = AESGCM.generate_key(bit_length=256)
    nonce = os.urandom(_NONCE_BYTES)
    sealed = AESGCM(dek).encrypt(nonce, plaintext.encode(), context.encode())
    return ":".join([_VERSION, wrapper.key_id, _b64(wrapper.wrap(dek)), _b64(nonce + sealed)])


def decrypt_secret(token: str, context: str, wrapper: KeyWrapper | None = None) -> str:
    wrapper = wrapper or get_key_wrapper()
    try:
        version, key_id, wrapped_b64, sealed_b64 = token.split(":")
        if version != _VERSION or key_id != wrapper.key_id:
            raise CryptoError("Unsupported ciphertext version or key id")
        dek = wrapper.unwrap(_unb64(wrapped_b64))
        sealed = _unb64(sealed_b64)
        plaintext = AESGCM(dek).decrypt(
            sealed[:_NONCE_BYTES], sealed[_NONCE_BYTES:], context.encode()
        )
    except (ValueError, InvalidTag) as exc:
        raise CryptoError("Could not decrypt secret") from exc
    return plaintext.decode()


# ---- Webhook secrets: high-entropy random tokens, stored only as SHA-256 hashes (§11).


def generate_webhook_secret() -> str:
    return secrets.token_urlsafe(32)


def hash_webhook_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def verify_webhook_secret(presented: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_webhook_secret(presented), stored_hash)
