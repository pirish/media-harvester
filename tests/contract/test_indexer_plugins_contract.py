"""Contract compliance tests for Torznab, Newznab, CustomSiteIndexer & OpenAPI 3.1 parity."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from tests.fixtures.indexers.samples import (
    load_fixture_bytes,
    load_fixture_text,
    make_valid_torrent_v1,
)

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.indexers import (
    NewznabConfig,
    NewznabIndexerPlugin,
    TorznabConfig,
    TorznabIndexerPlugin,
)
from media_harvester.core.plugins import PluginContext, SearchQuery
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_torznab_transport() -> httpx.MockTransport:
    v1_bytes, _ = make_valid_torrent_v1()
    domain_by_cat = {
        "2000": "torznab_movies.xml",
        "2040": "torznab_movies.xml",
        "3030": "torznab_audiobooks.xml",
        "5000": "torznab_tv.xml",
        "3000": "torznab_music.xml",
        "7000": "torznab_books.xml",
        "7020": "torznab_books.xml",
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".torrent"):
            return httpx.Response(200, content=v1_bytes)
        t = request.url.params.get("t", "")
        if t == "caps":
            return httpx.Response(200, text=load_fixture_text("torznab_caps.xml"))
        cats = (request.url.params.get("cat") or "2000").split(",")
        fixture = domain_by_cat.get(cats[0], "torznab_movies.xml")
        return httpx.Response(200, text=load_fixture_text(fixture))

    return httpx.MockTransport(_handler)


def _make_newznab_transport() -> httpx.MockTransport:
    nzb_bytes = load_fixture_bytes("sample_valid.nzb")
    domain_by_cat = {
        "2000": "newznab_movies.xml",
        "3030": "newznab_audiobooks.xml",
        "5000": "newznab_tv.xml",
        "3000": "newznab_music.xml",
        "7000": "newznab_books.xml",
        "7020": "newznab_books.xml",
    }

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".nzb"):
            return httpx.Response(200, content=nzb_bytes)
        t = request.url.params.get("t", "")
        if t == "caps":
            return httpx.Response(200, text=load_fixture_text("newznab_caps.xml"))
        cats = (request.url.params.get("cat") or "2000").split(",")
        fixture = domain_by_cat.get(cats[0], "newznab_movies.xml")
        return httpx.Response(200, text=load_fixture_text(fixture))

    return httpx.MockTransport(_handler)


def _make_custom_site_transport() -> httpx.MockTransport:
    v1_bytes, v1_hash = make_valid_torrent_v1()

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("X-Site-Session") != "session-secret-token":
            return httpx.Response(401, json={"error": "unauthorized"})
        if request.url.path == "/api/account":
            return httpx.Response(200, json={"username": "curator"})
        if request.url.path in ("/api/search", "/api/latest"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": "custom-1",
                            "title": "The.Matrix.1999.2160p.CustomSite",
                            "size_bytes": 12_345_678_901,
                            "published_at": "2026-11-30T20:00:00Z",
                            "info_hash": v1_hash,
                            "categories": ["2000"],
                            "seeders": 32,
                            "leechers": 2,
                            "grabs": 150,
                            "freeleech": True,
                        }
                    ]
                },
            )
        if request.url.path == "/download/custom-1.torrent":
            return httpx.Response(
                200,
                content=v1_bytes,
                headers={"Content-Type": "application/x-bittorrent"},
            )
        return httpx.Response(404)

    return httpx.MockTransport(_handler)


@pytest.mark.contract
async def test_torznab_plugin_compliance_and_five_media_domains(tmp_path: Path) -> None:
    transport = _make_torznab_transport()
    valid_settings: dict[str, Any] = {
        "base_url": "https://prowlarr.example.test/1",
        "api_path": "/api",
        "api_key": "torznab-secret-key",
    }
    await assert_plugin_contract_compliance(
        TorznabIndexerPlugin,
        valid_settings=valid_settings,
        invalid_settings={"base_url": "not-a-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_indexer_payload=True,
    )

    plugin = TorznabIndexerPlugin()
    cfg = TorznabConfig.model_validate(valid_settings)
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="tor-5m",
            plugin_id="torznab",
            http_client=client,
            logger=None,
        )
        caps = await plugin.get_capabilities(cfg, ctx)
        domains: tuple[MediaType, ...] = ("movies", "audiobooks", "tv", "music", "books")
        for domain in domains:
            results = await plugin.search(
                cfg, ctx, SearchQuery(media_type=domain, query_text="test"), capabilities=caps
            )
            assert len(results) >= 1
            assert all(r.protocol == "torrent" for r in results)


@pytest.mark.contract
async def test_newznab_plugin_compliance_and_five_media_domains(tmp_path: Path) -> None:
    transport = _make_newznab_transport()
    valid_settings: dict[str, Any] = {
        "base_url": "https://nzb.example.test",
        "api_path": "/api",
        "api_key": "newznab-secret-key",
    }
    await assert_plugin_contract_compliance(
        NewznabIndexerPlugin,
        valid_settings=valid_settings,
        invalid_settings={"base_url": "not-a-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_indexer_payload=True,
    )

    plugin = NewznabIndexerPlugin()
    cfg = NewznabConfig.model_validate(valid_settings)
    async with httpx.AsyncClient(transport=transport) as client:
        ctx = PluginContext(
            instance_id="nzb-5m",
            plugin_id="newznab",
            http_client=client,
            logger=None,
        )
        caps = await plugin.get_capabilities(cfg, ctx)
        domains: tuple[MediaType, ...] = ("movies", "audiobooks", "tv", "music", "books")
        for domain in domains:
            results = await plugin.search(
                cfg, ctx, SearchQuery(media_type=domain, query_text="test"), capabilities=caps
            )
            assert len(results) >= 1
            assert all(r.protocol == "usenet" for r in results)


@pytest.mark.contract
async def test_custom_site_reference_plugin_compliance(tmp_path: Path) -> None:
    registry = PluginRegistry.from_discovery(
        plugins_dir=REPO_ROOT / "examples" / "plugins",
        plugins_local_enabled=True,
        entry_points_fn=lambda **_kw: (),
    )
    custom_cls = registry.get_plugin_class("custom-site-indexer")
    assert custom_cls is not None
    transport = _make_custom_site_transport()
    await assert_plugin_contract_compliance(
        custom_cls,
        valid_settings={
            "base_url": "https://private-site.example",
            "session_cookie": "session-secret-token",
            "freeleech_only": True,
        },
        invalid_settings={"base_url": "bad-url"},
        tmp_path=tmp_path,
        mock_transport=transport,
        verify_indexer_payload=True,
    )


@pytest.mark.contract
def test_openapi_live_schema_matches_indexer_contract(tmp_path: Path) -> None:
    contract_path = (
        REPO_ROOT / "specs" / "003-indexer-framework" / "contracts" / "openapi-indexers.yaml"
    )
    contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    cfg = InstanceConfig(
        instance_id="openapi-003",
        enabled_media_types=("movies", "audiobooks"),
        data_dir=tmp_path,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'openapi.db'}",
        auth_mode="none",
        plugins_local_enabled=False,
    )
    app = create_app(cfg)
    live = app.openapi()
    live_paths = live["paths"]

    # Core indexer endpoints must match contract paths and HTTP methods
    for path in (
        "/api/v1/indexers",
        "/api/v1/indexers/{instance_id}",
        "/api/v1/indexers/{instance_id}/test",
        "/api/v1/indexers/{instance_id}/refresh-capabilities",
    ):
        assert path in live_paths, f"Missing live OpenAPI path: {path}"
        for method in contract["paths"][path]:
            assert method in live_paths[path], f"Missing method {method} on {path}"

    # Per-enabled-media search route mounted ONLY for enabled media types
    assert "/api/v1/movies/search" in live_paths
    assert "post" in live_paths["/api/v1/movies/search"]
    assert "/api/v1/audiobooks/search" in live_paths
    assert "/api/v1/tv/search" not in live_paths
    assert "/api/v1/music/search" not in live_paths
    assert "/api/v1/books/search" not in live_paths
