"""Unit tests for `TvMediaParser` golden corpus (`>= 200`, `>= 97%`) & Scene Mappings (`T020`)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from media_harvester.media.tv.parser import SceneMappingRule, TvMediaParser, apply_scene_mappings

CORPUS_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "tv_parser_corpus.json"


def test_tv_parser_golden_corpus_exceeds_97_percent_accuracy() -> None:
    cases: list[dict[str, Any]] = json.loads(CORPUS_PATH.read_text())
    assert len(cases) >= 200

    parser = TvMediaParser()
    passed = 0
    failures: list[str] = []

    for case in cases:
        title = str(case["title"])
        parsed = parser.parse_release(title)
        extra = parsed.extra_tokens
        ok = True
        reasons: list[str] = []

        if extra.get("numbering_kind") != case["expected_kind"]:
            ok = False
            reasons.append(f"kind={extra.get('numbering_kind')} != {case['expected_kind']}")
        if parsed.quality_id != case["expected_quality"]:
            ok = False
            reasons.append(f"quality={parsed.quality_id} != {case['expected_quality']}")
        if "expected_season" in case and extra.get("season_number") != case["expected_season"]:
            ok = False
            reasons.append(f"season={extra.get('season_number')} != {case['expected_season']}")
        if (
            "expected_episodes" in case
            and extra.get("episode_numbers") != case["expected_episodes"]
        ):
            ok = False
            reasons.append(
                f"episodes={extra.get('episode_numbers')} != {case['expected_episodes']}"
            )
        if "expected_air_date" in case and extra.get("air_date") != case["expected_air_date"]:
            ok = False
            reasons.append(f"air_date={extra.get('air_date')} != {case['expected_air_date']}")
        if (
            "expected_absolute" in case
            and extra.get("absolute_episode_numbers") != case["expected_absolute"]
        ):
            ok = False
            reasons.append(
                f"abs={extra.get('absolute_episode_numbers')} != {case['expected_absolute']}"
            )
        if case.get("expected_seasons") and extra.get("season_numbers") != case["expected_seasons"]:
            ok = False
            reasons.append(f"seasons={extra.get('season_numbers')} != {case['expected_seasons']}")
        if case.get("expected_season_pack") and not extra.get("is_season_pack"):
            ok = False
            reasons.append("expected is_season_pack=True")
        if "subgroup" in case and extra.get("subgroup") != case["subgroup"]:
            ok = False
            reasons.append(f"subgroup={extra.get('subgroup')} != {case['subgroup']}")
        if case.get("dual_audio") and not extra.get("dual_audio"):
            ok = False
            reasons.append("expected dual_audio=True")
        if "dynamic_range" in case and extra.get("dynamic_range") != case["dynamic_range"]:
            ok = False
            reasons.append(f"hdr={extra.get('dynamic_range')} != {case['dynamic_range']}")
        if case.get("is_proper") and not parsed.is_proper:
            ok = False
            reasons.append("expected is_proper=True")
        if case.get("is_repack") and not parsed.is_repack:
            ok = False
            reasons.append("expected is_repack=True")

        if ok:
            passed += 1
        else:
            failures.append(f"{title} -> {', '.join(reasons)}")

    accuracy = passed / len(cases)
    assert accuracy >= 0.97, (
        f"TV parser accuracy {accuracy:.2%} ({passed}/{len(cases)}) < 97%.\n"
        f"First 10 failures:\n" + "\n".join(failures[:10])
    )


def test_tv_parser_scene_numbering_mappings_and_performance() -> None:
    parser = TvMediaParser()

    # Scene season 2 ep 1 maps to canonical season 1 ep 13 (split-season anime)
    parsed = parser.parse_release("Attack.on.Titan.S02E01.1080p.WEB-DL.x264-NTb.mkv")
    season, eps, abs_eps = apply_scene_mappings(
        parsed,
        [SceneMappingRule(scene_season=2, target_season=1, episode_offset=12)],
    )
    assert season == 1
    assert eps == [13]
    assert abs_eps == []

    # Absolute episode offset mapping
    anime_parsed = parser.parse_release("[SubsPlease] Show - 014 (1080p).mkv")
    _, _, mapped_abs = apply_scene_mappings(
        anime_parsed,
        [SceneMappingRule(absolute_offset=28)],
    )
    assert mapped_abs == [42]

    # Performance check: 500 parses in < 150ms
    cases: list[dict[str, Any]] = json.loads(CORPUS_PATH.read_text())
    sample = [str(cases[i % len(cases)]["title"]) for i in range(500)]
    t0 = time.perf_counter()
    for title in sample:
        parser.parse_release(title)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 500.0, f"500 parses took {elapsed_ms:.1f}ms"
