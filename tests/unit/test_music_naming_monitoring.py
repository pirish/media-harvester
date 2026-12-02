"""Unit tests for Q3 Metadata Profile retroactivity, Q4 Naming precedence & companion allowlist."""

from __future__ import annotations

import json

import pytest

from media_harvester.media.music.db_models import MusicAlbum, MusicMetadataProfile
from media_harvester.media.music.monitoring import (
    album_matches_metadata_profile,
    reevaluate_unowned_albums,
)
from media_harvester.media.music.naming import (
    MusicNamingConfig,
    MusicTrackNamingContext,
    build_music_naming_preview,
    render_music_track_relative_path,
    validate_companion_extensions,
)


@pytest.mark.unit
def test_q3_metadata_profile_retroactivity_preserves_owned_albums() -> None:
    studio_only = MusicMetadataProfile(
        id="mp-studio",
        name="Studio Albums Only",
        primary_types_json=json.dumps(["Album"]),
        allowed_secondary_types_json=json.dumps(["Studio"]),
        excluded_secondary_types_json=json.dumps(["Live", "Compilation", "Soundtrack", "Remix"]),
        is_default=False,
    )
    a_studio = MusicAlbum(
        id="alb-1",
        artist_id="art-1",
        title="Studio LP",
        sort_title="Studio LP",
        primary_type="Album",
        secondary_types_json="[]",
        monitored=False,
    )
    a_ep_unowned = MusicAlbum(
        id="alb-2",
        artist_id="art-1",
        title="Unowned EP",
        sort_title="Unowned EP",
        primary_type="EP",
        secondary_types_json="[]",
        monitored=True,
    )
    a_ep_owned = MusicAlbum(
        id="alb-3",
        artist_id="art-1",
        title="Owned EP",
        sort_title="Owned EP",
        primary_type="EP",
        secondary_types_json="[]",
        monitored=True,
    )
    a_live = MusicAlbum(
        id="alb-4",
        artist_id="art-1",
        title="Live Album",
        sort_title="Live Album",
        primary_type="Album",
        secondary_types_json=json.dumps(["Live"]),
        monitored=True,
    )

    changed = reevaluate_unowned_albums(
        albums=[a_studio, a_ep_unowned, a_ep_owned, a_live],
        profile=studio_only,
        owned_album_ids={"alb-3"},
    )
    assert changed == 3
    assert a_studio.monitored is True
    assert a_ep_unowned.monitored is False
    assert a_live.monitored is False
    # Owned album MUST stay untouched (Clarification Q3)
    assert a_ep_owned.monitored is True


@pytest.mark.unit
def test_metadata_profile_matching_rules() -> None:
    assert album_matches_metadata_profile(
        primary_type="Album",
        secondary_types=[],
        allowed_primary_types=["Album", "EP"],
        allowed_secondary_types=["Studio"],
        excluded_secondary_types=["Live", "Compilation"],
    )
    assert not album_matches_metadata_profile(
        primary_type="Album",
        secondary_types=["Live"],
        allowed_primary_types=["Album", "EP"],
        allowed_secondary_types=["Studio"],
        excluded_secondary_types=["Live", "Compilation"],
    )
    assert not album_matches_metadata_profile(
        primary_type="Single",
        secondary_types=[],
        allowed_primary_types=["Album", "EP"],
        allowed_secondary_types=["Studio"],
        excluded_secondary_types=["Live"],
    )


@pytest.mark.unit
def test_q4_naming_precedence_single_multi_and_various_artists() -> None:
    cfg = MusicNamingConfig()

    # 1. Single-disc non-VA -> standard_track_format (no Disc 01/)
    tpl1, path1 = render_music_track_relative_path(
        MusicTrackNamingContext(
            artist_name="Daft Punk",
            album_title="Discovery",
            release_year=2001,
            album_type="Album",
            medium_number=1,
            medium_count=1,
            medium_format="CD",
            track_number=1,
            track_title="One More Time",
            track_artist="Daft Punk",
            is_various_artists=False,
            extension=".flac",
        ),
        cfg,
    )
    assert tpl1 == "standard_track_format"
    assert path1 == "Daft Punk/Discovery (2001)/01 - One More Time.flac"

    # 2. Multi-disc non-VA -> multi_disc_track_format
    tpl2, path2 = render_music_track_relative_path(
        MusicTrackNamingContext(
            artist_name="Pink Floyd",
            album_title="The Wall",
            release_year=1979,
            album_type="Album",
            medium_number=2,
            medium_count=2,
            medium_format="CD",
            track_number=1,
            track_title="Hey You",
            track_artist="Pink Floyd",
            is_various_artists=False,
            extension=".flac",
        ),
        cfg,
    )
    assert tpl2 == "multi_disc_track_format"
    assert path2 == "Pink Floyd/The Wall (1979)/Disc 02/01 - Hey You.flac"

    # 3. Single-disc Various Artists -> various_artists_track_format
    tpl3, path3 = render_music_track_relative_path(
        MusicTrackNamingContext(
            artist_name="Various Artists",
            album_title="Drive",
            release_year=2011,
            album_type="Album",
            medium_number=1,
            medium_count=1,
            medium_format="Digital Media",
            track_number=1,
            track_title="Nightcall",
            track_artist="Kavinsky",
            is_various_artists=True,
            extension=".flac",
        ),
        cfg,
    )
    assert tpl3 == "various_artists_track_format"
    assert path3 == "Various Artists/Drive (2011)/01 - Kavinsky - Nightcall.flac"

    # 4. Multi-disc Various Artists -> disc separation + Track Artist (zero cross-disc collisions)
    tpl4, path4 = render_music_track_relative_path(
        MusicTrackNamingContext(
            artist_name="Various Artists",
            album_title="Awesome Mix",
            release_year=2017,
            album_type="Album",
            medium_number=2,
            medium_count=2,
            medium_format="CD",
            track_number=1,
            track_title="Mr. Blue Sky",
            track_artist="Electric Light Orchestra",
            is_various_artists=True,
            extension=".mp3",
        ),
        cfg,
    )
    assert tpl4 == "multi_disc_various_artists"
    assert path4 == (
        "Various Artists/Awesome Mix (2017)/Disc 02/"
        "01 - Electric Light Orchestra - Mr. Blue Sky.mp3"
    )

    preview = build_music_naming_preview(cfg)
    assert len(preview) == 4


@pytest.mark.unit
def test_companion_allowlist_rejects_sidecars_artwork_and_executables() -> None:
    assert validate_companion_extensions([".lrc", "cue", ".LOG"]) == [".lrc", ".cue", ".log"]
    for forbidden in (".nfo", ".jpg", ".png", ".json", ".opf", ".exe", ".sh"):
        with pytest.raises(ValueError, match="forbidden"):
            validate_companion_extensions([forbidden])
