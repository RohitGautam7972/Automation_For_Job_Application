from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class CredentialCipher:
    def __init__(self, key: str):
        if not key:
            raise ValueError("CREDENTIAL_ENCRYPTION_KEY is required to store OAuth credentials.")
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as error:
            raise ValueError("CREDENTIAL_ENCRYPTION_KEY must be a valid Fernet key.") from error

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError) as error:
            raise ValueError("Could not decrypt saved credentials. Check the encryption key.") from error
