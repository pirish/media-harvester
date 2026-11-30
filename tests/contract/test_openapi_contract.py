from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml


def _load_contract_yaml() -> dict[str, Any]:
    contract_path = Path("specs/001-core-platform-runtime/contracts/openapi-core-v1.yaml")
    return dict(yaml.safe_load(contract_path.read_text(encoding="utf-8")))


@pytest.mark.contract
async def test_generated_openapi_31_covers_core_contract_paths(app_factory: Any) -> None:
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="openapi-check",
        auth_mode="none",
        secret_key="contract-master-secret",
    )
    resp = await client.get("/api/v1/openapi.json")
    assert resp.status_code == 200
    generated = resp.json()
    assert generated["openapi"].startswith("3.1")

    spec_doc = await asyncio.to_thread(_load_contract_yaml)
    expected_core_paths = [f"/api/v1{p}" for p in spec_doc["paths"] if "{media_type}" not in p]
    generated_paths = set(generated["paths"].keys())
    for path in expected_core_paths:
        assert path in generated_paths, f"Missing expected OpenAPI path: {path}"

    # Enabled media routes exist; disabled media routes do NOT appear in OpenAPI schema
    assert "/api/v1/movies/status" in generated_paths
    assert "/api/v1/audiobooks/status" in generated_paths
    assert "/api/v1/tv/status" not in generated_paths
    assert "/api/v1/music/status" not in generated_paths
    assert "/api/v1/books/status" not in generated_paths
    assert app.state.config.instance_mode == "multi"


@pytest.mark.contract
async def test_system_status_and_settings_never_leak_plaintext_secrets(app_factory: Any) -> None:
    _app, client = await app_factory(
        enabled_media_types=("movies",),
        instance_id="redact-contract",
        auth_mode="none",
        secret_key="top-secret-encryption-key-xyz",
    )
    put_resp = await client.put(
        "/api/v1/settings/media:movies",
        json=[{"key": "tmdb_api_key", "value": "tmdb_secret_value_12345", "is_secret": True}],
    )
    assert put_resp.status_code == 200
    assert "tmdb_secret_value_12345" not in put_resp.text
    assert put_resp.json()[0]["value"] is None
    assert put_resp.json()[0]["has_value"] is True

    status_resp = await client.get("/api/v1/system/status")
    assert status_resp.status_code == 200
    assert "top-secret-encryption-key-xyz" not in status_resp.text
    assert "tmdb_secret_value_12345" not in status_resp.text
