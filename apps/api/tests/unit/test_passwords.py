"""Argon2id password hashing."""

import pytest
from argon2 import PasswordHasher

from app.core.passwords import hash_password, validate_new, verify_password


def test_hash_and_verify() -> None:
    stored = hash_password("correct horse battery")
    assert stored.startswith("$argon2id$")
    assert verify_password("correct horse battery", stored) == (True, False)
    assert verify_password("wrong password!!", stored) == (False, False)


def test_missing_or_garbage_hash_never_matches() -> None:
    assert verify_password("anything at all", None) == (False, False)
    assert verify_password("anything at all", "not-a-hash") == (False, False)


@pytest.mark.parametrize("bad", ["short", " leading-space-pass", "x" * 201])
def test_weak_passwords_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        validate_new(bad)


def test_old_parameters_flag_rehash() -> None:
    weak = PasswordHasher(time_cost=1, memory_cost=8192).hash("correct horse battery")
    assert verify_password("correct horse battery", weak) == (True, True)
