from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

from media_harvester.core.plugins.testing import assert_plugin_contract_compliance


def _load_example_plugin(path: Path, class_name: str) -> tuple[int, type[Any]]:
    line_count = len(path.read_text(encoding="utf-8").splitlines())
    mod_name = f"example_{path.stem}"
    spec = importlib.util.spec_from_file_location(mod_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return line_count, getattr(module, class_name)


@pytest.mark.contract
async def test_sample_indexer_plugin_under_100_lines_and_passes_compliance(
    tmp_path: Path,
) -> None:
    import asyncio

    path = Path("examples/plugins/sample_indexer.py")
    line_count, plugin_cls = await asyncio.to_thread(
        _load_example_plugin, path, "SampleIndexerPlugin"
    )
    assert line_count <= 100

    transport = httpx.MockTransport(lambda _req: httpx.Response(200, json={"pong": True}))
    await assert_plugin_contract_compliance(
        plugin_cls,
        valid_settings={
            "base_url": "https://indexer.example.test",
            "api_key": "super-secret-indexer-key",
            "protocol": "torrent",
        },
        invalid_settings={"base_url": "not-a-url", "timeout_seconds": -5},
        tmp_path=tmp_path,
        mock_transport=transport,
    )


@pytest.mark.contract
async def test_sample_download_client_under_100_lines_and_passes_compliance(
    tmp_path: Path,
) -> None:
    import asyncio

    path = Path("examples/plugins/sample_download_client.py")
    line_count, plugin_cls = await asyncio.to_thread(
        _load_example_plugin, path, "SampleDownloadClientPlugin"
    )
    assert line_count <= 100

    transport = httpx.MockTransport(lambda _req: httpx.Response(200, text="v5.0.0"))
    await assert_plugin_contract_compliance(
        plugin_cls,
        valid_settings={
            "host_url": "http://qbittorrent.local:8080",
            "username": "admin",
            "password": "super-secret-client-password",
            "default_category": "movies",
        },
        invalid_settings={"host_url": "bad-url", "username": ""},
        tmp_path=tmp_path,
        mock_transport=transport,
    )
