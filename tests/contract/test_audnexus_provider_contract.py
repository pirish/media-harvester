"""Mocked-HTTP contract tests for AudnexusMetadataProviderPlugin (`007-media-audiobooks`, T010)."""

from __future__ import annotations

import httpx
import pytest
import structlog

from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.media.audiobooks.metadata_provider import (
    AudnexusConfig,
    AudnexusMetadataProviderPlugin,
)

logger = structlog.get_logger(__name__)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_audnexus_asin_direct_lookup_and_region_param() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.url.path == "/books/B08G9PRS1K":
            assert request.url.params.get("region") == "uk"
            return httpx.Response(
                200,
                json={
                    "asin": "B08G9PRS1K",
                    "title": "Project Hail Mary",
                    "authors": [{"name": "Andy Weir", "asin": "B00G0WYW92"}],
                    "narrators": [{"name": "Ray Porter"}],
                    "runtimeLengthMin": 970,
                    "formatType": "unabridged",
                    "language": "english",
                    "publisherName": "Audible Studios",
                    "releaseDate": "2021-05-04T00:00:00.000Z",
                    "image": "https://img.example/phm.jpg",
                },
            )
        return httpx.Response(404)

    plugin = AudnexusMetadataProviderPlugin()
    cfg = AudnexusConfig(audible_region="uk")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="test-audnexus",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=logger,
        )
        results = await plugin.search(cfg, ctx, "B08G9PRS1K", "audiobooks")

    assert len(results) == 1
    assert results[0].title == "Project Hail Mary"
    assert results[0].extra["narrators"] == ["Ray Porter"]
    assert results[0].extra["duration_minutes"] == 970
    assert results[0].extra["is_abridged"] is False
    assert any("/books/B08G9PRS1K" in u for u in seen_urls)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_audible_catalog_search_enriched_by_audnexus() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.audible.com" in str(request.url) and request.url.path == "/1.0/catalog/products":
            return httpx.Response(
                200,
                json={
                    "products": [
                        {
                            "asin": "B003ZWFO7E",
                            "title": "The Way of Kings",
                            "authors": [{"name": "Brandon Sanderson"}],
                            "narrators": [{"name": "Michael Kramer"}],
                            "runtime_length_min": 2730,
                            "format_type": "unabridged",
                        }
                    ]
                },
            )
        if "api.audnex.us" in str(request.url) and request.url.path == "/books/B003ZWFO7E":
            return httpx.Response(
                200,
                json={
                    "asin": "B003ZWFO7E",
                    "title": "The Way of Kings",
                    "authors": [{"name": "Brandon Sanderson", "asin": "B001IGFHW6"}],
                    "narrators": [{"name": "Michael Kramer"}, {"name": "Kate Reading"}],
                    "seriesPrimary": {"name": "The Stormlight Archive", "position": "1"},
                    "runtimeLengthMin": 2734,
                    "formatType": "unabridged",
                    "publisherName": "Macmillan Audio",
                    "releaseDate": "2010-08-31",
                },
            )
        return httpx.Response(404)

    plugin = AudnexusMetadataProviderPlugin()
    cfg = AudnexusConfig(audible_region="us")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="test-audnexus",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=logger,
        )
        results = await plugin.search(cfg, ctx, "Way of Kings", "audiobooks")

    assert len(results) == 1
    item = results[0]
    assert item.extra["source"] == "audnexus"
    assert item.extra["narrators"] == ["Michael Kramer", "Kate Reading"]
    assert item.extra["series_name"] == "The Stormlight Archive"
    assert item.extra["series_position"] == "1"
    assert item.extra["duration_minutes"] == 2734


@pytest.mark.contract
@pytest.mark.asyncio
async def test_openlibrary_automatic_fallback_on_audible_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "api.audible.com" in str(request.url):
            return httpx.Response(503, text="Service Unavailable")
        if "openlibrary.org" in str(request.url) and request.url.path == "/search.json":
            return httpx.Response(
                200,
                json={
                    "docs": [
                        {
                            "key": "/works/OL82563W",
                            "title": "Dune",
                            "author_name": ["Frank Herbert"],
                            "first_publish_year": 1965,
                            "isbn": ["9780441172719"],
                            "cover_i": 12345,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    plugin = AudnexusMetadataProviderPlugin()
    cfg = AudnexusConfig(enable_openlibrary_fallback=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="test-audnexus",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=logger,
        )
        results = await plugin.search(cfg, ctx, "Dune", "audiobooks")

    assert len(results) == 1
    assert results[0].extra["source"] == "openlibrary"
    assert results[0].extra["fallback_used"] is True
    assert results[0].title == "Dune"
    assert results[0].extra["authors"] == ["Frank Herbert"]
