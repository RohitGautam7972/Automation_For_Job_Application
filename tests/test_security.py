from __future__ import annotations

from cryptography.fernet import Fernet
import pytest

from modules.security import CredentialCipher


def test_credentials_encrypt_and_decrypt():
    cipher = CredentialCipher(Fernet.generate_key().decode())
    encrypted = cipher.encrypt("access-token")
    assert encrypted != "access-token"
    assert cipher.decrypt(encrypted) == "access-token"


def test_invalid_encryption_key_fails_clearly():
    with pytest.raises(ValueError, match="valid Fernet key"):
        CredentialCipher("not-a-key")


def test_missing_encryption_key_fails_closed():
    with pytest.raises(ValueError, match="required"):
        CredentialCipher("")
