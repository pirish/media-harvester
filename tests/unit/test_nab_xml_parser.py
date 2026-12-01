"""Unit tests for Torznab/Newznab defusedxml parser, query-mode selection & error mapping."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from tests.fixtures.indexers.samples import load_fixture_text

from media_harvester.core.indexers.models import NabProtocolError
from media_harvester.core.indexers.nab import (
    NabQuotaExceededError,
    parse_caps_xml,
    parse_feed_xml,
    select_nab_query_params,
)
from media_harvester.core.plugins.contracts import IndexerCapabilities, SearchQuery


@pytest.mark.unit
def test_parse_torznab_caps_modes_params_and_category_tree() -> None:
    caps = parse_caps_xml(load_fixture_text("torznab_caps.xml"))
    assert caps.default_limit == 100
    assert caps.max_limit == 200
    assert caps.supports_search is True
    assert caps.supports_movie_search is True
    assert caps.supports_tv_search is True
    assert caps.supports_music_search is True
    assert caps.supports_book_search is True
    assert caps.supports_audio_search is True
    assert "imdbid" in caps.supported_params["movie"]
    assert "tvdbid" in caps.supported_params["tvsearch"]
    assert "isbn" in caps.supported_params["book"]
    assert len(caps.categories) == 4
    audio = next(c for c in caps.categories if c.id == "3000")
    assert any(sub.id == "3030" and sub.parent_id == "3000" for sub in audio.subcategories)


@pytest.mark.unit
def test_parse_torznab_movies_prowlarr_jackett_attributes() -> None:
    now = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    items = parse_feed_xml(
        load_fixture_text("torznab_movies.xml"),
        protocol="torrent",
        indexer_id="idx-1",
        indexer_name="Prowlarr",
        indexer_priority=10,
        now=now,
    )
    assert len(items) == 2

    first = items[0]
    assert first.protocol == "torrent"
    assert first.seeders == 48
    # peers=53 minus seeders=48 => leechers=5
    assert first.leechers == 5
    assert first.grabs == 412
    assert first.download_volume_factor == 0.0
    assert first.upload_volume_factor == 2.0
    assert first.info_hash == "0123456789abcdef0123456789abcdef01234567"
    assert first.magnet_uri is not None and first.magnet_uri.startswith("magnet:?")
    assert "freeleech" in first.flags
    assert "internal" in first.flags
    assert first.categories == ["2000", "2045"]
    assert first.age_hours == 4.0

    second = items[1]
    assert second.seeders == 1
    assert second.leechers == 3
    assert "freeleech" not in second.flags


@pytest.mark.unit
def test_parse_newznab_movies_grabs_password_and_age() -> None:
    now = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    items = parse_feed_xml(
        load_fixture_text("newznab_movies.xml"),
        protocol="usenet",
        indexer_id="idx-nzb",
        indexer_name="NZBGeek",
        now=now,
    )
    assert len(items) == 2
    first, second = items
    assert first.protocol == "usenet"
    assert first.grabs == 128
    assert first.seeders is None
    assert "password_protected" not in first.flags
    assert first.raw_attributes["group"] == "alt.binaries.moovee"
    assert first.age_hours == 3.0

    assert "password_protected" in second.flags
    assert second.age_hours is not None and second.age_hours > 24 * 1500


@pytest.mark.unit
def test_nab_error_codes_and_xxe_rejection() -> None:
    with pytest.raises(NabProtocolError) as auth_err:
        parse_feed_xml(load_fixture_text("error_invalid_key.xml"), protocol="usenet")
    assert auth_err.value.error_code == 100
    assert auth_err.value.is_auth_error is True

    with pytest.raises(NabQuotaExceededError) as quota_err:
        parse_feed_xml(load_fixture_text("error_quota_exceeded.xml"), protocol="usenet")
    assert quota_err.value.error_code == 500

    with pytest.raises(NabProtocolError) as xxe_err:
        parse_feed_xml(load_fixture_text("xxe_attack.xml"), protocol="torrent")
    assert xxe_err.value.error_code == 502


@pytest.mark.unit
def test_best_query_mode_selection_and_text_fallback_across_five_domains() -> None:
    caps = parse_caps_xml(load_fixture_text("torznab_caps.xml"))

    movie_params = select_nab_query_params(
        media_type="movies",
        query=SearchQuery(
            media_type="movies",
            query_text="The Matrix",
            external_ids={"imdb": "tt0133093"},
            year=1999,
        ),
        categories=["2000", "2040"],
        capabilities=caps,
    )
    assert movie_params["t"] == "movie"
    assert movie_params["imdbid"] == "0133093"
    assert movie_params["cat"] == "2000,2040"

    tv_params = select_nab_query_params(
        media_type="tv",
        query=SearchQuery(
            media_type="tv",
            external_ids={"tvdb": "393199"},
            season=1,
            episode=1,
        ),
        categories=["5000"],
        capabilities=caps,
    )
    assert tv_params["t"] == "tvsearch"
    assert tv_params["tvdbid"] == "393199"
    assert tv_params["season"] == "1"
    assert tv_params["ep"] == "1"

    music_params = select_nab_query_params(
        media_type="music",
        query=SearchQuery(media_type="music", artist="Daft Punk", album="Discovery", year=2001),
        categories=["3000"],
        capabilities=caps,
    )
    assert music_params["t"] == "music"
    assert music_params["artist"] == "Daft Punk"
    assert music_params["album"] == "Discovery"

    book_params = select_nab_query_params(
        media_type="books",
        query=SearchQuery(
            media_type="books",
            author="Frank Herbert",
            external_ids={"isbn": "9780441172719"},
        ),
        categories=["7020"],
        capabilities=caps,
    )
    assert book_params["t"] == "book"
    assert book_params["isbn"] == "9780441172719"

    audiobook_params = select_nab_query_params(
        media_type="audiobooks",
        query=SearchQuery(media_type="audiobooks", author="Andy Weir", title="Project Hail Mary"),
        categories=["3030"],
        capabilities=caps,
    )
    assert audiobook_params["t"] == "audio"
    assert audiobook_params["author"] == "Andy Weir"
    assert audiobook_params["title"] == "Project Hail Mary"

    # Fallback to text search when capabilities do not advertise movie search
    minimal_caps = IndexerCapabilities(supports_search=True, supported_params={"search": ["q"]})
    fallback = select_nab_query_params(
        media_type="movies",
        query=SearchQuery(
            media_type="movies",
            query_text="The Matrix",
            external_ids={"imdb": "tt0133093"},
            year=1999,
        ),
        categories=["2000"],
        capabilities=minimal_caps,
    )
    assert fallback["t"] == "search"
    assert fallback["q"] == "The Matrix 1999"
