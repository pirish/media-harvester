"""Mocked-HTTP Contract Tests for OpenLibrary, Hardcover & Google Books (`T012`, `FR-002`, `Q1`)."""

from __future__ import annotations

import json

import httpx
import pytest
import structlog

from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.media.books.metadata_providers import (
    GoogleBooksConfig,
    GoogleBooksMetadataProviderPlugin,
    HardcoverConfig,
    HardcoverMetadataProviderPlugin,
    OpenLibraryConfig,
    OpenLibraryMetadataProviderPlugin,
)


@pytest.mark.contract
@pytest.mark.asyncio
async def test_openlibrary_provider_contract() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/search.json":
            return httpx.Response(
                200,
                json={
                    "docs": [
                        {
                            "key": "/works/OL893415W",
                            "title": "Dune",
                            "author_name": ["Frank Herbert"],
                            "author_key": ["OL79034A"],
                            "first_publish_year": 1965,
                            "isbn": ["9780441172719", "0441172717"],
                            "language": ["eng"],
                            "number_of_pages_median": 688,
                            "series": ["Dune Chronicles #1"],
                            "cover_i": 12345,
                        }
                    ]
                },
            )
        if request.url.path == "/works/OL893415W.json":
            return httpx.Response(
                200,
                json={
                    "key": "/works/OL893415W",
                    "title": "Dune",
                    "description": {"value": "Desert planet Arrakis."},
                    "first_publish_date": "1965-08-01",
                    "authors": [{"author": {"key": "/authors/OL79034A"}}],
                },
            )
        if request.url.path == "/works/OL893415W/editions.json":
            return httpx.Response(
                200,
                json={
                    "entries": [
                        {
                            "key": "/books/OL1M",
                            "title": "Dune",
                            "isbn_13": ["9780441172719"],
                            "languages": [{"key": "/languages/eng"}],
                            "publishers": ["Ace"],
                            "number_of_pages": 688,
                        }
                    ]
                },
            )
        return httpx.Response(404)

    plugin = OpenLibraryMetadataProviderPlugin()
    cfg = OpenLibraryConfig(rate_limit_per_second=20.0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="ol-1",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=structlog.get_logger("test"),
        )
        conn = await plugin.test_connection(cfg, ctx)
        assert conn.ok is True

        results = await plugin.search(cfg, ctx, "978-0441172719", "books")
        assert len(results) == 1
        assert results[0].title == "Dune"
        assert results[0].extra["isbn13"] == "9780441172719"
        assert results[0].extra["series_title"] == "Dune Chronicles"
        assert results[0].extra["series_position"] == "1"

        work = await plugin.get_by_id(cfg, ctx, "/works/OL893415W", "books")
        assert work is not None
        assert work["title"] == "Dune"
        assert len(work["editions"]) == 1


@pytest.mark.contract
@pytest.mark.asyncio
async def test_hardcover_provider_contract_and_secret_schema() -> None:
    schema = HardcoverConfig.model_json_schema()
    assert schema["properties"]["api_token"].get("secret") is True

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer hc-secret-token"
        body = json.loads(request.content.decode("utf-8"))
        if "me { id }" in body["query"]:
            return httpx.Response(200, json={"data": {"me": {"id": 1}}})
        return httpx.Response(
            200,
            json={
                "data": {
                    "books": [
                        {
                            "id": 42,
                            "title": "Dune Messiah",
                            "description": "Sequel to Dune",
                            "release_date": "1969-10-15",
                            "pages": 336,
                            "contributions": [{"author": {"id": 7, "name": "Frank Herbert"}}],
                            "book_series": [
                                {"position": 2, "series": {"id": 9, "name": "Dune Chronicles"}}
                            ],
                            "editions": [
                                {
                                    "id": 100,
                                    "isbn_13": "9780441172696",
                                    "title": "Dune Messiah",
                                    "pages": 336,
                                    "publisher": {"name": "Ace"},
                                    "language": {"code2": "en"},
                                }
                            ],
                        }
                    ]
                }
            },
        )

    plugin = HardcoverMetadataProviderPlugin()
    cfg = HardcoverConfig(api_token="hc-secret-token", rate_limit_per_second=10.0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="hc-1",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=structlog.get_logger("test"),
        )
        assert (await plugin.test_connection(cfg, ctx)).ok is True
        results = await plugin.search(cfg, ctx, "Dune Messiah", "books")
        assert len(results) == 1
        assert results[0].external_id == "hc:book:42"
        assert results[0].extra["series_title"] == "Dune Chronicles"
        assert results[0].extra["series_position"] == "2"


@pytest.mark.contract
@pytest.mark.asyncio
async def test_google_books_provider_contract_and_secret_schema() -> None:
    schema = GoogleBooksConfig.model_json_schema()
    assert schema["properties"]["api_key"].get("secret") is True

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params.get("key") == "gb-test-key"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": "vol123",
                        "volumeInfo": {
                            "title": "Project Hail Mary",
                            "authors": ["Andy Weir"],
                            "publishedDate": "2021-05-04",
                            "language": "en",
                            "pageCount": 496,
                            "publisher": "Ballantine Books",
                            "industryIdentifiers": [
                                {"type": "ISBN_13", "identifier": "9780593135204"}
                            ],
                        },
                    }
                ]
            },
        )

    plugin = GoogleBooksMetadataProviderPlugin()
    cfg = GoogleBooksConfig(api_key="gb-test-key", rate_limit_per_second=20.0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ctx = PluginContext(
            instance_id="gb-1",
            plugin_id=plugin.metadata.plugin_id,
            http_client=client,
            logger=structlog.get_logger("test"),
        )
        assert (await plugin.test_connection(cfg, ctx)).ok is True
        results = await plugin.search(cfg, ctx, "9780593135204", "books")
        assert len(results) == 1
        assert results[0].title == "Project Hail Mary"
        assert results[0].extra["isbn13"] == "9780593135204"
