from __future__ import annotations

import base64
import hashlib
import secrets

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

ENCRYPTED_PREFIX = "enc:v1:"
PLAINTEXT_PREFIX = "plain:"


class EncryptionKeyError(RuntimeError):
    """Raised when encrypted secrets exist but secret_key is missing or invalid."""


def _derive_fernet_key(secret_key: str) -> bytes:
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"media-harvester-secret-settings-v1",
        info=b"fernet-key",
    )
    derived = hkdf.derive(secret_key.encode("utf-8"))
    return base64.urlsafe_b64encode(derived)


class SecretCipher:
    """Optional authenticated Fernet encryption-at-rest for secret settings."""

    def __init__(self, secret_key: str | None) -> None:
        self._fernet: Fernet | None = Fernet(_derive_fernet_key(secret_key)) if secret_key else None

    @property
    def is_enabled(self) -> bool:
        return self._fernet is not None

    def protect(self, plaintext: str) -> str:
        if self._fernet is None:
            return f"{PLAINTEXT_PREFIX}{plaintext}"
        token = self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")
        return f"{ENCRYPTED_PREFIX}{token}"

    def unprotect(self, stored: str) -> str:
        if stored.startswith(ENCRYPTED_PREFIX):
            if self._fernet is None:
                raise EncryptionKeyError(
                    "Encrypted secret settings exist in storage, "
                    "but HARVESTER_SECRET_KEY is not configured."
                )
            token = stored[len(ENCRYPTED_PREFIX) :].encode("ascii")
            try:
                return self._fernet.decrypt(token).decode("utf-8")
            except InvalidToken as exc:
                raise EncryptionKeyError(
                    "Failed to decrypt secret setting: "
                    "HARVESTER_SECRET_KEY does not match stored ciphertext."
                ) from exc
        if stored.startswith(PLAINTEXT_PREFIX):
            return stored[len(PLAINTEXT_PREFIX) :]
        return stored


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Generate (raw_key, key_prefix, key_hash) for rotatable X-Api-Key credentials."""
    token_body = secrets.token_urlsafe(32)
    raw_key = f"mh_{token_body}"
    return raw_key, raw_key[:11], hash_token(raw_key)


def generate_session_token() -> tuple[str, str]:
    """Generate (raw_session_token, token_hash) for DB-backed session cookies."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)
