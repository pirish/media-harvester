from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import yaml


def _load_contract_yaml(relative_path: str) -> dict[str, Any]:
    contract_path = Path(relative_path)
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

    core_doc = await asyncio.to_thread(
        _load_contract_yaml, "specs/001-core-platform-runtime/contracts/openapi-core-v1.yaml"
    )
    plugins_doc = await asyncio.to_thread(
        _load_contract_yaml,
        "specs/002-plugin-architecture-registry/contracts/openapi-plugins-v1.yaml",
    )
    expected_paths = [
        f"/api/v1{p}"
        for doc in (core_doc, plugins_doc)
        for p in doc["paths"]
        if "{media_type}" not in p
    ]
    generated_paths = set(generated["paths"].keys())
    for path in expected_paths:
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


@pytest.mark.contract
async def test_plugin_secrets_never_leak_in_readbacks_failed_tests_or_logs(
    tmp_path: Path,
) -> None:
    """SC-004: Zero plaintext plugin secrets across readbacks, test failures, health, and logs."""
    import shutil

    import httpx
    from tests.conftest import make_config

    from media_harvester.core.app import create_app

    data_dir = tmp_path / "plugin-redact"
    plugins_dir = data_dir / "plugins"
    plugins_dir.mkdir(parents=True)
    shutil.copy("examples/plugins/sample_indexer.py", plugins_dir / "sample_indexer.py")

    secret_val = "ultra-secret-tracker-key-98765"

    def failing_remote(_req: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Upstream rejected key={secret_val}")

    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        instance_id="plugin-redact",
        data_dir=data_dir,
        secret_key="master-redact-key",
        auth_mode="none",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(failing_remote)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        created = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "sample-indexer",
                "display_name": "Secret Tracker",
                "settings": {"base_url": "https://secret.tracker.test", "api_key": secret_val},
            },
        )
        assert created.status_code == 201
        assert secret_val not in created.text
        inst_id = created.json()["instance_id"]

        failed_test = await client.post(f"/api/v1/plugins/instances/{inst_id}/test")
        assert failed_test.status_code == 200
        assert failed_test.json()["ok"] is False
        assert secret_val not in failed_test.text

        logs_dl = await client.get("/api/v1/system/logs/download")
        assert logs_dl.status_code == 200
        assert secret_val not in logs_dl.text
