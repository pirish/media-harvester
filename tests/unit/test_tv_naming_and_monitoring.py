"""Unit tests for TV Naming Templates, Multi-Episode Styles & Monitoring Policies (`T010`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from media_harvester.media.tv.monitoring import (
    EpisodeMonitorCandidate,
    compute_initial_monitoring,
    default_monitor_new_seasons,
    should_monitor_newly_discovered_season,
)
from media_harvester.media.tv.naming import (
    TvEpisodeNamingContext,
    TvNamingOptions,
    build_naming_preview,
    format_episode_filename,
    format_multi_episode_token,
    format_season_folder,
    format_series_folder,
)
from media_harvester.media.tv.schemas import MonitoringPolicy, MultiEpisodeStyle


@pytest.mark.parametrize(
    ("style", "expected"),
    [
        ("extend", "S01E01-02-03"),
        ("duplicate", "S01E01.S01E02.S01E03"),
        ("repeat", "S01E01E02E03"),
        ("scene", "S01E01-E02-E03"),
        ("range", "S01E01-E03"),
    ],
)
def test_multi_episode_styles_match_sonarr_parity(style: MultiEpisodeStyle, expected: str) -> None:
    assert format_multi_episode_token(1, [1, 2, 3], style) == expected


def test_standard_daily_anime_and_folder_naming_templates() -> None:
    opts = TvNamingOptions(multi_episode_style="scene")
    assert (
        format_series_folder(
            series_title="Star Trek: Strange New Worlds", series_year=2022, options=opts
        )
        == "Star Trek - Strange New Worlds (2022)"
    )
    assert format_season_folder(2, options=opts) == "Season 02"
    assert format_season_folder(0, options=opts) == "Specials"

    std_multi = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="The Expanse",
            series_year=2015,
            series_type="standard",
            season_number=1,
            episode_numbers=[1, 2],
            episode_title="Dulcinea",
            quality_full="WEBDL-1080p",
            extension=".mkv",
        ),
        options=opts,
    )
    assert std_multi == "The Expanse - S01E01-E02 - Dulcinea [WEBDL-1080p].mkv"

    daily = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="The Late Show",
            series_year=2015,
            series_type="daily",
            season_number=9,
            episode_numbers=[12],
            episode_title="Special Guest",
            air_date="2026-11-15",
            quality_full="HDTV-720p",
            extension=".mkv",
        ),
        options=opts,
    )
    assert daily == "The Late Show - 2026-11-15 - Special Guest [HDTV-720p].mkv"

    anime = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="Frieren",
            series_year=2023,
            series_type="anime",
            season_number=2,
            episode_numbers=[14],
            absolute_episode_numbers=[42],
            episode_title="The Northern Plateau",
            quality_full="Bluray-1080p",
            extension=".mkv",
        ),
        options=opts,
    )
    assert anime == "Frieren - S02E14 - 042 - The Northern Plateau [Bluray-1080p].mkv"

    preview = build_naming_preview(opts)
    assert "S01E01-E02-E03" in preview.standard_multi
    assert "2026-11-15" in preview.daily_episode
    assert "042" in preview.anime_single
    assert preview.specials_folder == "Specials"


def test_all_eight_monitoring_policies_and_specials_guard() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    past = now - timedelta(days=30)
    future = now + timedelta(days=14)
    candidates = [
        EpisodeMonitorCandidate(0, 1, past, False),  # Season 0 Special
        EpisodeMonitorCandidate(1, 1, past, True),  # Pilot (has file)
        EpisodeMonitorCandidate(1, 2, past, False),  # S01E02 (missing)
        EpisodeMonitorCandidate(2, 1, past, False),  # S02E01 (missing)
        EpisodeMonitorCandidate(2, 2, future, False),  # S02E02 (future)
    ]

    expected: dict[MonitoringPolicy, set[tuple[int, int]]] = {
        "all": {(1, 1), (1, 2), (2, 1), (2, 2)},
        "future": {(2, 2)},
        "missing": {(1, 2), (2, 1), (2, 2)},
        "existing": {(1, 1)},
        "first_season": {(1, 1), (1, 2)},
        "latest_season": {(2, 1), (2, 2)},
        "pilot_only": {(1, 1)},
        "none": set(),
    }

    for policy, want in expected.items():
        s_map, ep_map = compute_initial_monitoring(candidates, policy=policy, now_utc=now)
        # Season 0 Specials ALWAYS start unmonitored
        assert s_map[0] is False
        assert ep_map[(0, 1)] is False
        monitored_keys = {k for k, v in ep_map.items() if v}
        assert monitored_keys == want, f"Policy {policy} mismatch: {monitored_keys} != {want}"


def test_monitor_new_seasons_defaults_and_specials_invariant() -> None:
    all_policies: tuple[MonitoringPolicy, ...] = ("all", "future", "missing", "latest_season")
    none_policies: tuple[MonitoringPolicy, ...] = ("existing", "first_season", "pilot_only", "none")
    for policy in all_policies:
        assert default_monitor_new_seasons(policy) == "all"
    for policy in none_policies:
        assert default_monitor_new_seasons(policy) == "none"

    assert (
        should_monitor_newly_discovered_season(3, series_monitored=True, monitor_new_seasons="all")
        is True
    )
    assert (
        should_monitor_newly_discovered_season(3, series_monitored=True, monitor_new_seasons="none")
        is False
    )
    assert (
        should_monitor_newly_discovered_season(3, series_monitored=False, monitor_new_seasons="all")
        is False
    )
    # Newly discovered Season 0 Specials ALWAYS start unmonitored
    assert (
        should_monitor_newly_discovered_season(0, series_monitored=True, monitor_new_seasons="all")
        is False
    )
