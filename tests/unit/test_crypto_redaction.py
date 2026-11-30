from __future__ import annotations

import pytest

from media_harvester.core.crypto import (
    ENCRYPTED_PREFIX,
    PLAINTEXT_PREFIX,
    EncryptionKeyError,
    SecretCipher,
    generate_api_key,
    hash_token,
)
from media_harvester.core.logging import (
    REDACTED,
    SecretRegistry,
    redact_string,
    redact_value,
)


@pytest.mark.unit
def test_secret_cipher_roundtrip_and_missing_key_fail_fast() -> None:
    cipher = SecretCipher("super-secret-master-key")
    protected = cipher.protect("my-tmdb-api-key")
    assert protected.startswith(ENCRYPTED_PREFIX)
    assert "my-tmdb-api-key" not in protected
    assert cipher.unprotect(protected) == "my-tmdb-api-key"

    no_key_cipher = SecretCipher(None)
    with pytest.raises(EncryptionKeyError):
        no_key_cipher.unprotect(protected)

    wrong_key_cipher = SecretCipher("different-master-key")
    with pytest.raises(EncryptionKeyError):
        wrong_key_cipher.unprotect(protected)

    plain_protected = no_key_cipher.protect("plain-value")
    assert plain_protected.startswith(PLAINTEXT_PREFIX)
    assert no_key_cipher.unprotect(plain_protected) == "plain-value"


@pytest.mark.unit
def test_api_key_generation_and_hashing() -> None:
    raw, prefix, digest = generate_api_key()
    assert raw.startswith("mh_")
    assert raw.startswith(prefix)
    assert hash_token(raw) == digest
    assert raw != digest


@pytest.mark.unit
def test_redaction_scrubs_keys_urls_and_registered_secrets() -> None:
    reg = SecretRegistry()
    reg.register("live_secret_987654")

    text = (
        "Failed connecting to postgresql+asyncpg://admin:dbpass123@db.local:5432/mh "
        "with live_secret_987654"
    )
    scrubbed = redact_string(text, reg)
    assert "dbpass123" not in scrubbed
    assert "live_secret_987654" not in scrubbed
    assert REDACTED in scrubbed

    payload = {
        "username": "admin",
        "password": "my-password",
        "nested": {"oidc_client_secret": "oidc-xyz", "note": "uses live_secret_987654"},
    }
    clean_payload = redact_value(payload, reg)
    assert clean_payload["password"] == REDACTED
    assert clean_payload["nested"]["oidc_client_secret"] == REDACTED
    assert "live_secret_987654" not in clean_payload["nested"]["note"]
    assert clean_payload["username"] == "admin"
