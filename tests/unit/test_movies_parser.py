"""Unit tests for MoviesMediaParser & SC-001 >= 98% golden corpus accuracy."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_harvester.media.movies.parser import MoviesMediaParser

GOLDEN_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "movies_parser_golden.json"


@pytest.mark.unit
def test_movies_parser_golden_corpus_accuracy() -> None:
    """SC-001: Movies Release Parser achieves >= 98% accuracy across 150+ real-world titles."""
    corpus = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert len(corpus) >= 150, f"Expected >= 150 golden cases, got {len(corpus)}"

    parser = MoviesMediaParser()
    passed = 0
    failures: list[str] = []

    for case in corpus:
        parsed = parser.parse_release(case["release"])
        errs: list[str] = []
        if "title" in case and parsed.normalized_title.lower() != case["title"].lower():
            errs.append(f"title={parsed.normalized_title!r} != {case['title']!r}")
        if "year" in case and parsed.year != case["year"]:
            errs.append(f"year={parsed.year!r} != {case['year']!r}")
        if "quality_id" in case and parsed.quality_id != case["quality_id"]:
            errs.append(f"quality_id={parsed.quality_id!r} != {case['quality_id']!r}")
        if "codec" in case and parsed.codec != case["codec"]:
            errs.append(f"codec={parsed.codec!r} != {case['codec']!r}")
        if "edition" in case and parsed.edition != case["edition"]:
            errs.append(f"edition={parsed.edition!r} != {case['edition']!r}")
        if "release_group" in case and parsed.release_group != case["release_group"]:
            errs.append(f"group={parsed.release_group!r} != {case['release_group']!r}")
        if (
            "dynamic_range" in case
            and parsed.extra_tokens.get("dynamic_range") != case["dynamic_range"]
        ):
            errs.append(
                f"dr={parsed.extra_tokens.get('dynamic_range')!r} != {case['dynamic_range']!r}"
            )
        if "audio_codec" in case and parsed.extra_tokens.get("audio_codec") != case["audio_codec"]:
            errs.append(
                f"audio={parsed.extra_tokens.get('audio_codec')!r} != {case['audio_codec']!r}"
            )
        if "imdb_id" in case and parsed.extra_tokens.get("imdb_id") != case["imdb_id"]:
            errs.append(f"imdb={parsed.extra_tokens.get('imdb_id')!r} != {case['imdb_id']!r}")
        if "tmdb_id" in case and parsed.extra_tokens.get("tmdb_id") != case["tmdb_id"]:
            errs.append(f"tmdb={parsed.extra_tokens.get('tmdb_id')!r} != {case['tmdb_id']!r}")
        if "is_proper" in case and parsed.is_proper != case["is_proper"]:
            errs.append(f"is_proper={parsed.is_proper!r} != {case['is_proper']!r}")
        if "is_repack" in case and parsed.is_repack != case["is_repack"]:
            errs.append(f"is_repack={parsed.is_repack!r} != {case['is_repack']!r}")
        if "is_3d" in case and parsed.extra_tokens.get("is_3d") != case["is_3d"]:
            errs.append(f"is_3d={parsed.extra_tokens.get('is_3d')!r} != {case['is_3d']!r}")
        if (
            "is_hardcoded_subs" in case
            and parsed.extra_tokens.get("is_hardcoded_subs") != case["is_hardcoded_subs"]
        ):
            got_hc = parsed.extra_tokens.get("is_hardcoded_subs")
            errs.append(f"hc={got_hc!r} != {case['is_hardcoded_subs']!r}")
        if "multi_part" in case and parsed.extra_tokens.get("multi_part") != case["multi_part"]:
            errs.append(f"part={parsed.extra_tokens.get('multi_part')!r} != {case['multi_part']!r}")

        if errs:
            failures.append(f"{case['release']}: {'; '.join(errs)}")
        else:
            passed += 1

    accuracy = passed / len(corpus)
    assert accuracy >= 0.98, (
        f"Movies parser accuracy {accuracy:.2%} ({passed}/{len(corpus)}) < 98%. "
        f"Failures: {failures[:10]}"
    )


@pytest.mark.unit
def test_movies_parser_matches_target_id_and_year_tolerance() -> None:
    parser = MoviesMediaParser()
    p_with_id = parser.parse_release("The.Matrix.1999.{imdb-tt0133093}.1080p.BluRay.x264-GRP")
    ok, _ = parser.matches_target(
        p_with_id,
        expected_title="The Matrix",
        expected_year=1999,
        expected_external_ids={"imdb_id": "tt0133093"},
    )
    assert ok

    bad, reason = parser.matches_target(
        p_with_id,
        expected_title="The Matrix",
        expected_year=1999,
        expected_external_ids={"imdb_id": "tt9999999"},
    )
    assert not bad and reason is not None

    # ±1 year tolerance for festival vs theatrical dates
    p_fest = parser.parse_release("Parasite.2019.1080p.BluRay.x264-VETO")
    ok_tol, _ = parser.matches_target(p_fest, expected_title="Parasite", expected_year=2020)
    assert ok_tol
    bad_yr, _ = parser.matches_target(p_fest, expected_title="Parasite", expected_year=2022)
    assert not bad_yr
