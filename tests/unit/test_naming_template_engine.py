"""Unit tests for the safe zero-eval Naming Template Engine (FR-006, SC-003, T026)."""

from __future__ import annotations

from media_harvester.core.importing.models import NamingConfigDTO
from media_harvester.core.importing.naming import NamingTemplateEngine, sanitize_segment


def test_illegal_character_sanitization_and_colon_replacement_modes() -> None:
    raw = "Mission: Impossible / Part 1?"
    assert sanitize_segment(raw, colon_replacement="delete") == "Mission Impossible Part 1"
    assert sanitize_segment(raw, colon_replacement="dash") == "Mission- Impossible Part 1"
    assert sanitize_segment(raw, colon_replacement="space_dash") == "Mission - Impossible Part 1"
    assert sanitize_segment(raw, colon_replacement="smart") == "Mission - Impossible Part 1"


def test_optional_collapsing_blocks_and_format_modifiers() -> None:
    cfg = NamingConfigDTO(
        media_type="movies",
        rename_enabled=True,
        replace_illegal_characters=True,
        colon_replacement="space_dash",
        folder_format="{Title} ({Year})",
        file_format="{Title} ({Year}) {[Edition Tags]} [{Quality Title}]{ - Release Group}",
    )

    # Empty optional blocks {[Edition Tags]} and { - Release Group} collapse cleanly
    res_empty = NamingTemplateEngine.format_relative_path(
        cfg,
        {
            "Title": "Mission: Impossible / Part 1?",
            "Year": 2023,
            "Edition Tags": "",
            "Quality Title": "Bluray-1080p",
            "Release Group": "",
        },
        extension=".mkv",
    )
    assert res_empty.folder_name == "Mission - Impossible Part 1 (2023)"
    assert res_empty.file_name == "Mission - Impossible Part 1 (2023) [Bluray-1080p].mkv"
    expected_rel = (
        "Mission - Impossible Part 1 (2023)/"
        "Mission - Impossible Part 1 (2023) [Bluray-1080p].mkv"
    )
    assert res_empty.relative_path == expected_rel

    # Populated optional blocks render cleanly with their wrapper delimiters
    res_full = NamingTemplateEngine.format_relative_path(
        cfg,
        {
            "Title": "Blade Runner",
            "Year": 1982,
            "Edition Tags": "Director's Cut",
            "Quality Title": "Remux-2160p",
            "Release Group": "FraMeSToR",
        },
        extension="mkv",
    )
    assert res_full.file_name == (
        "Blade Runner (1982) [Director's Cut] [Remux-2160p] - FraMeSToR.mkv"
    )


def test_tv_zero_padding_and_long_filename_truncation_preserves_extension() -> None:
    tv_cfg = NamingConfigDTO(
        media_type="tv",
        folder_format="{Series Title}/Season {Season:02d}",
        file_format="{Series Title} - S{Season:02d}E{Episode:02d} - {Title:clean}",
    )
    res = NamingTemplateEngine.format_relative_path(
        tv_cfg,
        {"Series Title": "Andor", "Season": 1, "Episode": 6, "Title": "The Eye!"},
        extension=".mkv",
    )
    assert res.relative_path == "Andor/Season 01/Andor - S01E06 - The Eye.mkv"

    long_title = "A" * 400
    long_res = NamingTemplateEngine.format_relative_path(
        NamingConfigDTO(media_type="movies", folder_format="{Title}", file_format="{Title}"),
        {"Title": long_title},
        extension=".mkv",
    )
    assert long_res.file_name.endswith(".mkv")
    assert len(long_res.file_name.encode("utf-8")) <= 240
