"""Unit tests for natural disc+track ordering, part auto-widening & scanner grouping."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_harvester.core.importing.models import NamingConfigDTO
from media_harvester.core.importing.naming import NamingTemplateEngine
from media_harvester.media.audiobooks.ordering import (
    natural_sort_audio_paths,
    widen_part_number_template,
)
from media_harvester.media.audiobooks.scanner import discover_audiobook_groups_sync


@pytest.mark.unit
def test_natural_numeric_and_disc_track_sorting(tmp_path: Path) -> None:
    # Flat chaotic numbering: 1.mp3, 2.mp3, ..., 10.mp3
    flat = [tmp_path / f"{i}.mp3" for i in (10, 2, 1, 11, 3)]
    sorted_flat = natural_sort_audio_paths(flat, root=tmp_path)
    assert [p.name for p in sorted_flat] == ["1.mp3", "2.mp3", "3.mp3", "10.mp3", "11.mp3"]

    # Nested CD01 / CD02 / CD10 disc directories
    nested = [
        tmp_path / "CD10" / "Track 1.mp3",
        tmp_path / "CD02" / "Track 10.mp3",
        tmp_path / "CD02" / "Track 2.mp3",
        tmp_path / "CD01" / "Track 10.mp3",
        tmp_path / "CD01" / "Track 2.mp3",
        tmp_path / "CD01" / "Track 1.mp3",
    ]
    sorted_nested = natural_sort_audio_paths(nested, root=tmp_path)
    assert [f"{p.parent.name}/{p.name}" for p in sorted_nested] == [
        "CD01/Track 1.mp3",
        "CD01/Track 2.mp3",
        "CD01/Track 10.mp3",
        "CD02/Track 2.mp3",
        "CD02/Track 10.mp3",
        "CD10/Track 1.mp3",
    ]


@pytest.mark.unit
def test_part_number_zero_padding_and_100_plus_auto_widening() -> None:
    tpl = "{Book Title} - Part {PartNumber:00}"
    cfg_24 = NamingConfigDTO(
        media_type="audiobooks",
        folder_format="{Author Name}/{Series}/{Series Position - }{Book Title} ({Release Year})",
        file_format=widen_part_number_template(tpl, 24),
    )
    res_24 = NamingTemplateEngine.format_relative_path(
        cfg_24,
        {
            "Author Name": "Brandon Sanderson",
            "Series": "The Stormlight Archive",
            "Series Position": "1",
            "Book Title": "The Way of Kings",
            "Release Year": 2010,
            "PartNumber": 2,
        },
        extension=".mp3",
    )
    assert res_24.relative_path == (
        "Brandon Sanderson/The Stormlight Archive/"
        "1 - The Way of Kings (2010)/The Way of Kings - Part 02.mp3"
    )

    # 120 parts auto-widens `00` -> `000` (Clarification Q2)
    cfg_120 = NamingConfigDTO(
        media_type="audiobooks",
        folder_format="{Author Name}/{Series}/{Book Title} ({Release Year})",
        file_format=widen_part_number_template(tpl, 120),
    )
    res_120 = NamingTemplateEngine.format_relative_path(
        cfg_120,
        {
            "Author Name": "Andy Weir",
            "Series": "",  # Standalone book collapses optional Series folder cleanly
            "Book Title": "Project Hail Mary",
            "Release Year": 2021,
            "PartNumber": 7,
        },
        extension=".mp3",
    )
    assert res_120.relative_path == (
        "Andy Weir/Project Hail Mary (2021)/Project Hail Mary - Part 007.mp3"
    )


@pytest.mark.unit
def test_scanner_book_boundary_grouping_q3(tmp_path: Path) -> None:
    # 1. Single M4B in its own folder
    b1 = tmp_path / "Andy Weir" / "Project Hail Mary (2021)" / "Project Hail Mary.m4b"
    b1.parent.mkdir(parents=True)
    b1.write_bytes(b"stub")

    # 2. 15-file MP3 book folder -> MUST group as ONE audiobook
    mp3_dir = tmp_path / "Frank Herbert" / "Dune" / "1 - Dune (1965)"
    mp3_dir.mkdir(parents=True)
    for i in range(1, 16):
        (mp3_dir / f"Track {i}.mp3").write_bytes(b"stub")

    # 3. Nested CD01/CD02 multi-disc book -> MUST collapse up into parent book folder as ONE book
    disc1 = tmp_path / "J.R.R. Tolkien" / "The Hobbit" / "CD01"
    disc2 = tmp_path / "J.R.R. Tolkien" / "The Hobbit" / "CD02"
    disc1.mkdir(parents=True)
    disc2.mkdir(parents=True)
    (disc1 / "01.mp3").write_bytes(b"stub")
    (disc1 / "02.mp3").write_bytes(b"stub")
    (disc2 / "01.mp3").write_bytes(b"stub")

    # 4. Side-by-side distinct standalone M4B files in one author folder -> TWO separate books
    flat_author = tmp_path / "Blake Crouch"
    flat_author.mkdir(parents=True)
    (flat_author / "Dark Matter (2016).m4b").write_bytes(b"stub")
    (flat_author / "Recursion (2019).m4b").write_bytes(b"stub")

    groups = discover_audiobook_groups_sync(tmp_path)
    assert len(groups) == 5

    by_title = {g.inferred_title: g for g in groups}
    assert len(by_title["Project Hail Mary"].ordered_files) == 1
    assert len(by_title["Dune"].ordered_files) == 15
    assert by_title["Dune"].inferred_series == "Dune"
    assert by_title["Dune"].inferred_series_position == "1"
    assert len(by_title["The Hobbit"].ordered_files) == 3
    assert len(by_title["Dark Matter"].ordered_files) == 1
    assert len(by_title["Recursion"].ordered_files) == 1
