"""Unit tests for MusicMediaParser against >= 120 golden regression corpus (`SC-001`)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from media_harvester.media.music.parser import MusicMediaParser

CORPUS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "music_parser_corpus.json"


@pytest.mark.unit
def test_music_parser_golden_corpus_accuracy() -> None:
    corpus: list[dict[str, Any]] = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    assert len(corpus) >= 120, f"Expected >= 120 music corpus entries, got {len(corpus)}"

    parser = MusicMediaParser()
    passed = 0
    failures: list[str] = []

    for idx, case in enumerate(corpus):
        parsed = parser.parse_release(case["title"])
        extra = parsed.extra_tokens
        mismatches: list[str] = []

        if parsed.quality_id != case["quality_id"]:
            mismatches.append(f"quality={parsed.quality_id} != {case['quality_id']}")
        if "source" in case and extra.get("source_type") != case["source"]:
            mismatches.append(f"source={extra.get('source_type')} != {case['source']}")
        if "year" in case and parsed.year != case["year"]:
            mismatches.append(f"year={parsed.year} != {case['year']}")
        if "is_lossless" in case and extra.get("is_lossless") != case["is_lossless"]:
            mismatches.append(f"lossless={extra.get('is_lossless')} != {case['is_lossless']}")
        if "disc_count" in case and extra.get("disc_count") != case["disc_count"]:
            mismatches.append(f"disc_count={extra.get('disc_count')} != {case['disc_count']}")
        if (
            "is_various_artists" in case
            and extra.get("is_various_artists") != case["is_various_artists"]
        ):
            mismatches.append(
                f"va={extra.get('is_various_artists')} != {case['is_various_artists']}"
            )
        if "release_group" in case and parsed.release_group != case["release_group"]:
            mismatches.append(f"group={parsed.release_group} != {case['release_group']}")

        if not mismatches:
            passed += 1
        else:
            failures.append(f"[{idx}] {case['title']}: {', '.join(mismatches)}")

    accuracy = passed / len(corpus)
    assert accuracy >= 0.96, (
        f"Music parser accuracy {accuracy:.1%} ({passed}/{len(corpus)}) < 96% target.\n"
        + "\n".join(failures[:15])
    )


@pytest.mark.unit
def test_music_parser_target_matching_and_editions() -> None:
    parser = MusicMediaParser()
    parsed = parser.parse_release(
        "Daft Punk - Discovery (2001) [Deluxe Remastered] [FLAC 24bit-96kHz WEB]"
    )
    assert parsed.quality_id == "flac_24bit"
    assert parsed.extra_tokens["bit_depth"] == 24
    assert parsed.extra_tokens["sample_rate_hz"] == 96000
    assert "Deluxe" in parsed.extra_tokens["edition_tags"]
    assert "Remaster" in parsed.extra_tokens["edition_tags"]

    ok, reason = parser.matches_target(
        parsed, expected_title="Daft Punk Discovery", expected_year=2001
    )
    assert ok is True
    assert reason is None

    bad_ok, bad_reason = parser.matches_target(
        parsed, expected_title="Pink Floyd Animals", expected_year=1977
    )
    assert bad_ok is False
    assert bad_reason is not None
