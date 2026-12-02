"""Unit tests for AudiobooksMediaParser (SC-001 golden corpus) & mb_per_hour sizing (T020)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from media_harvester.core.decisions.engine import DecisionEngine
from media_harvester.core.decisions.models import (
    CustomFormatConditionDTO,
    CustomFormatDTO,
    DecisionContext,
    QualityDefinitionDTO,
    QualityProfileDTO,
    QualityProfileItemDTO,
)
from media_harvester.core.decisions.specifications import BlocklistSnapshot, EvaluationSnapshot
from media_harvester.core.plugins.contracts import ReleaseCandidate
from media_harvester.media.audiobooks.parser import AudiobooksMediaParser

CORPUS_PATH = Path(__file__).resolve().parent.parent / "fixtures" / "audiobooks_parser_corpus.json"


@pytest.mark.unit
def test_audiobooks_golden_parser_corpus_accuracy_and_ebook_rejection() -> None:
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    audiobook_cases = [c for c in corpus if c["kind"] == "audiobook"]
    ebook_cases = [c for c in corpus if c["kind"] == "ebook"]
    music_cases = [c for c in corpus if c["kind"] == "music"]

    assert len(audiobook_cases) >= 130, (
        f"Expected >=130 audiobook cases, got {len(audiobook_cases)}"
    )
    assert len(ebook_cases) >= 18
    assert len(music_cases) >= 7

    parser = AudiobooksMediaParser()

    # 1. 100% rejection of eBook-only releases (SC-001)
    ebook_failures: list[str] = []
    for case in ebook_cases:
        parsed = parser.parse_release(case["release"], categories=case.get("categories", []))
        if parsed.quality_id != "rejected_ebook":
            ebook_failures.append(f"{case['release']} -> {parsed.quality_id}")
    assert not ebook_failures, f"eBook releases were NOT 100% rejected: {ebook_failures}"

    # 2. Pure music rejection
    music_failures: list[str] = []
    for case in music_cases:
        parsed = parser.parse_release(case["release"], categories=case.get("categories", []))
        if parsed.quality_id != "rejected_music":
            music_failures.append(f"{case['release']} -> {parsed.quality_id}")
    assert not music_failures, f"Music releases not rejected: {music_failures}"

    # 3. >= 96% accuracy on real-world audiobook releases (SC-001)
    passed = 0
    mismatches: list[str] = []
    for case in audiobook_cases:
        parsed = parser.parse_release(case["release"], categories=case.get("categories", ["3030"]))
        ok = parsed.quality_id == case["expected_quality_id"]
        if ok and "expected_abridged" in case:
            ok = bool(parsed.extra_tokens.get("Abridged")) is case["expected_abridged"]
        if ok and "expected_chaptered" in case:
            ok = bool(parsed.extra_tokens.get("Chaptered")) is case["expected_chaptered"]
        if ok and "expected_narrator" in case:
            narr = str(parsed.extra_tokens.get("Narrator") or "")
            ok = case["expected_narrator"].lower() in narr.lower()
        if ok and "expected_asin" in case:
            ok = parsed.extra_tokens.get("ASIN") == case["expected_asin"]
        if ok:
            passed += 1
        else:
            mismatches.append(
                f"{case['release']} -> got q={parsed.quality_id}, "
                f"extra={parsed.extra_tokens} (expected {case})"
            )

    accuracy = passed / len(audiobook_cases)
    assert accuracy >= 0.96, (
        f"Audiobooks parser accuracy {accuracy:.2%} < 96% "
        f"({passed}/{len(audiobook_cases)}). Sample mismatches: {mismatches[:8]}"
    )


@pytest.mark.unit
def test_mb_per_hour_sizing_and_narrator_chaptered_custom_formats() -> None:
    parser = AudiobooksMediaParser()
    qdefs = [
        QualityDefinitionDTO(
            definition_id="qd-m4b-chap",
            media_type="audiobooks",
            quality_id="m4b_chaptered",
            title="M4B-Chaptered",
            rank=60,
            sizing_mode="mb_per_hour",
            fallback_runtime_minutes=600.0,
            min_size=20.0,
            preferred_size=65.0,
            max_size=250.0,
        ),
        QualityDefinitionDTO(
            definition_id="qd-m4b",
            media_type="audiobooks",
            quality_id="m4b_hq",
            title="M4B",
            rank=50,
            sizing_mode="mb_per_hour",
            fallback_runtime_minutes=600.0,
            min_size=20.0,
            preferred_size=64.0,
            max_size=250.0,
        ),
    ]
    cf_narrator = CustomFormatDTO(
        format_id="cf-narr",
        media_type="audiobooks",
        name="Preferred Narrator (Ray Porter)",
        conditions=[
            CustomFormatConditionDTO(
                name="Narrator Ray Porter",
                condition_type="release_title",
                pattern=r"Ray\s+Porter",
                required=True,
            )
        ],
    )
    cf_unabridged = CustomFormatDTO(
        format_id="cf-unab",
        media_type="audiobooks",
        name="Unabridged Chaptered",
        conditions=[
            CustomFormatConditionDTO(
                name="Unabridged edition trait",
                condition_type="edition",
                pattern=r"Unabridged",
                required=True,
            ),
            CustomFormatConditionDTO(
                name="Chaptered trait",
                condition_type="edition",
                pattern=r"Chaptered",
                required=True,
            ),
        ],
    )
    profile = QualityProfileDTO(
        profile_id="prof-ab",
        media_type="audiobooks",
        name="M4B Preferred",
        cutoff_quality_id="m4b_chaptered",
        items=[
            QualityProfileItemDTO(id="m4b_hq", name="M4B", allowed=True, quality_ids=["m4b_hq"]),
            QualityProfileItemDTO(
                id="m4b_chaptered",
                name="M4B-Chaptered",
                allowed=True,
                quality_ids=["m4b_chaptered"],
            ),
        ],
        format_scores={"cf-narr": 50, "cf-unab": 25},
    )
    snapshot = EvaluationSnapshot.build(
        quality_profile=profile,
        quality_defs=qdefs,
        custom_formats=[cf_narrator, cf_unabridged],
        release_profiles=[],
        blocklist_entries=[],
        available_protocols={"torrent", "usenet"},
        parser=parser,
    )
    # 16-hour book (960 min) -> min_size = 20*16 = 320 MB, max_size = 250*16 = 4000 MB
    ctx = DecisionContext(
        media_type="audiobooks",
        expected_title="Project Hail Mary",
        duration_minutes=960.0,
    )
    good = ReleaseCandidate(
        guid="g1",
        title=(
            "Andy Weir - Project Hail Mary (2021) Read by Ray Porter [M4B] [Chaptered] [Unabridged]"
        ),
        protocol="torrent",
        size_bytes=900 * 1_048_576,  # 900 MB fits 16h * [20..250] MB/hr cleanly
        categories=["3030"],
    )
    too_small = ReleaseCandidate(
        guid="g2",
        title="Andy Weir - Project Hail Mary (2021) [M4B] [Chaptered] [Unabridged]",
        protocol="torrent",
        size_bytes=100 * 1_048_576,  # 100 MB < 320 MB min for 16h
        categories=["3030"],
    )
    ebook = ReleaseCandidate(
        guid="g3",
        title="Andy Weir - Project Hail Mary (2021) [EPUB]",
        protocol="torrent",
        size_bytes=5 * 1_048_576,
        categories=["3030"],
    )
    engine = DecisionEngine()
    evaluated = engine.evaluate_many([too_small, ebook, good], snapshot, ctx)
    assert evaluated[0].candidate.guid == "g1"
    assert evaluated[0].decision.approved is True
    assert evaluated[0].decision.custom_format_score == 75
    assert "Preferred Narrator (Ray Porter)" in evaluated[0].decision.matched_custom_formats
    assert "Unabridged Chaptered" in evaluated[0].decision.matched_custom_formats

    by_guid = {e.candidate.guid: e for e in evaluated}
    assert by_guid["g2"].decision.approved is False
    assert any(r.code == "SIZE_BELOW_MIN" for r in by_guid["g2"].decision.rejections)
    assert by_guid["g3"].decision.approved is False
    assert BlocklistSnapshot is not None
