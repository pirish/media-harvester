"""Unit tests & 500-candidate benchmark for the Decision Engine (FR-004, FR-005, SC-001, Q1, Q2)."""

from __future__ import annotations

import random
import time
from datetime import UTC, datetime

from media_harvester.core.decisions.defaults import (
    STARTER_QUALITY_DEFINITIONS,
    build_default_profile_items,
)
from media_harvester.core.decisions.engine import DecisionEngine
from media_harvester.core.decisions.models import (
    CustomFormatConditionDTO,
    CustomFormatDTO,
    DecisionContext,
    PreferredTermDTO,
    QualityDefinitionDTO,
    QualityProfileDTO,
    ReleaseProfileDTO,
)
from media_harvester.core.decisions.parser import BaselineMediaParser
from media_harvester.core.decisions.specifications import EvaluationSnapshot
from media_harvester.core.downloads.models import BlocklistEntryDTO
from media_harvester.core.plugins.contracts import ReleaseCandidate


def _movie_defs() -> list[QualityDefinitionDTO]:
    return [
        QualityDefinitionDTO(
            definition_id=f"def-{s.quality_id}",
            media_type="movies",
            quality_id=s.quality_id,
            title=s.title,
            rank=s.rank,
            sizing_mode=s.sizing_mode,
            fallback_runtime_minutes=s.fallback_runtime_minutes,
            min_size=s.min_size,
            preferred_size=s.preferred_size,
            max_size=s.max_size,
        )
        for s in STARTER_QUALITY_DEFINITIONS["movies"]
    ]


def _movie_profile(
    *,
    format_scores: dict[str, int] | None = None,
    upgrade_allowed: bool = True,
    cutoff: str = "bluray_1080p",
    upgrade_until_cf: int = 0,
    min_cf: int = 0,
) -> QualityProfileDTO:
    return QualityProfileDTO(
        profile_id="qp-movies",
        media_type="movies",
        name="HD-1080p",
        is_default=True,
        upgrade_allowed=upgrade_allowed,
        cutoff_quality_id=cutoff,
        min_custom_format_score=min_cf,
        upgrade_until_custom_format_score=upgrade_until_cf,
        min_upgrade_format_score=1,
        preferred_protocol="usenet",
        items=build_default_profile_items("movies"),
        format_scores=format_scores or {},
    )


def test_all_nine_specifications_q1_sizing_and_q2_custom_formats() -> None:
    # Q2 Custom Format: required(not CAM) AND optional(HDR10 OR DV)
    hdr_cf = CustomFormatDTO(
        format_id="cf-hdr",
        media_type="movies",
        name="HDR",
        conditions=[
            CustomFormatConditionDTO(
                name="Not CAM",
                condition_type="quality_modifier",
                pattern="cam",
                negate=True,
                required=True,
            ),
            CustomFormatConditionDTO(
                name="HDR10",
                condition_type="release_title",
                pattern=r"\bHDR10\b",
                negate=False,
                required=False,
            ),
            CustomFormatConditionDTO(
                name="Dolby Vision",
                condition_type="release_title",
                pattern=r"\b(?:DV|DoVi)\b",
                negate=False,
                required=False,
            ),
        ],
    )
    rp = ReleaseProfileDTO(
        profile_id="rp-1",
        media_type="movies",
        name="No Hardcoded",
        enabled=True,
        must_contain=[],
        must_not_contain=["KORSUB", "HARDCODED"],
        preferred=[PreferredTermDTO(term="NTb", score=25)],
        tags=[],
    )
    bl = [
        BlocklistEntryDTO(
            entry_id="bl-1",
            media_type="movies",
            indexer_id="idx-1",
            release_guid="guid-blocked",
            info_hash=None,
            release_title="The.Matrix.1999.1080p.BluRay-BAD",
            size_bytes=8_000_000_000,
            protocol="torrent",
            reason="CRC failure",
            source="automatic",
            created_at=datetime.now(UTC),
        )
    ]

    snapshot = EvaluationSnapshot.build(
        quality_profile=_movie_profile(format_scores={"cf-hdr": 100}),
        quality_defs=_movie_defs(),
        custom_formats=[hdr_cf],
        release_profiles=[rp],
        blocklist_entries=bl,
        available_protocols={"usenet", "torrent"},
        parser=BaselineMediaParser("movies"),
    )
    engine = DecisionEngine()
    ctx = DecisionContext(
        media_type="movies",
        expected_title="The Matrix",
        expected_year=1999,
        duration_minutes=136.0,
        enforce_client_availability=True,
    )

    candidates = [
        # 1. Wrong title -> ENTITY_MISMATCH
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-wrong",
            title="Inception.2010.1080p.BluRay-GRP",
            protocol="usenet",
            size_bytes=10_000_000_000,
        ),
        # 2. Disallowed quality (CAM) -> QUALITY_NOT_ALLOWED
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-cam",
            title="The.Matrix.1999.HDCAM-BAD",
            protocol="torrent",
            size_bytes=1_000_000_000,
            seeders=10,
        ),
        # 3. Blocklisted -> BLOCKLISTED
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="guid-blocked",
            title="The.Matrix.1999.1080p.BluRay-BAD",
            protocol="torrent",
            size_bytes=8_000_000_000,
            seeders=10,
        ),
        # 4. Exceeds Q1 mb_per_minute max size (Bluray-1080p max 250*136 = 34000 MB)
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-huge",
            title="The.Matrix.1999.1080p.BluRay-HUGE",
            protocol="usenet",
            size_bytes=50_000_000_000,
        ),
        # 5. Rejected term in Release Profile -> RELEASE_PROFILE_MUST_NOT_CONTAIN
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-korsub",
            title="The.Matrix.1999.1080p.WEBDL.KORSUB-GRP",
            protocol="usenet",
            size_bytes=6_000_000_000,
        ),
        # 6. Below min seeders -> INSUFFICIENT_SEEDERS
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-lowseed",
            title="The.Matrix.1999.1080p.BluRay-SEED",
            protocol="torrent",
            size_bytes=10_000_000_000,
            seeders=1,
            minimum_seeders=5,
        ),
        # 7. Valid Bluray-1080p with HDR10 (+100) + preferred NTb (+25) = 125 (WINNER!)
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-best",
            title="The.Matrix.1999.1080p.BluRay.HDR10-NTb",
            protocol="usenet",
            size_bytes=14_000_000_000,
        ),
        # 8. Valid WEBDL-1080p without HDR
        ReleaseCandidate(
            indexer_id="idx-1",
            guid="g-web",
            title="The.Matrix.1999.1080p.WEB-DL-GRP",
            protocol="usenet",
            size_bytes=8_000_000_000,
        ),
    ]

    ranked = engine.evaluate_many(candidates, snapshot, ctx)
    assert ranked[0].candidate.guid == "g-best"
    assert ranked[0].decision.approved is True
    assert ranked[0].decision.matched_custom_formats == ["HDR"]
    assert ranked[0].decision.custom_format_score == 100
    assert ranked[0].decision.release_profile_score == 25
    assert ranked[0].decision.total_score == 125

    assert ranked[1].candidate.guid == "g-web"
    assert ranked[1].decision.approved is True

    by_guid = {r.candidate.guid: r.decision for r in ranked}
    assert any(r.code == "ENTITY_MISMATCH" for r in by_guid["g-wrong"].rejections)
    assert any(r.code == "QUALITY_NOT_ALLOWED" for r in by_guid["g-cam"].rejections)
    assert any(r.code == "BLOCKLISTED" for r in by_guid["guid-blocked"].rejections)
    assert any(r.code == "SIZE_EXCEEDS_MAX" for r in by_guid["g-huge"].rejections)
    assert any(
        r.code == "RELEASE_PROFILE_MUST_NOT_CONTAIN" for r in by_guid["g-korsub"].rejections
    )
    assert any(r.code == "INSUFFICIENT_SEEDERS" for r in by_guid["g-lowseed"].rejections)


def test_books_total_mb_sizing_and_cutoff_custom_format_upgrade() -> None:
    book_defs = [
        QualityDefinitionDTO(
            definition_id=f"def-{s.quality_id}",
            media_type="books",
            quality_id=s.quality_id,
            title=s.title,
            rank=s.rank,
            sizing_mode=s.sizing_mode,
            fallback_runtime_minutes=s.fallback_runtime_minutes,
            min_size=s.min_size,
            preferred_size=s.preferred_size,
            max_size=s.max_size,
        )
        for s in STARTER_QUALITY_DEFINITIONS["books"]
    ]
    book_profile = QualityProfileDTO(
        profile_id="qp-books",
        media_type="books",
        name="Standard eBook",
        is_default=True,
        upgrade_allowed=True,
        cutoff_quality_id="epub",
        upgrade_until_custom_format_score=100,
        items=build_default_profile_items("books"),
        format_scores={"cf-retail": 80},
    )
    retail_cf = CustomFormatDTO(
        format_id="cf-retail",
        media_type="books",
        name="Retail",
        conditions=[
            CustomFormatConditionDTO(
                name="Retail",
                condition_type="release_title",
                pattern="retail",
                required=True,
            )
        ],
    )
    snap = EvaluationSnapshot.build(
        quality_profile=book_profile,
        quality_defs=book_defs,
        custom_formats=[retail_cf],
        release_profiles=[],
        blocklist_entries=[],
        available_protocols={"usenet", "torrent"},
        parser=BaselineMediaParser("books"),
    )
    engine = DecisionEngine()

    # Too large for EPUB total_mb max (150 MB)
    huge_epub = ReleaseCandidate(
        indexer_id="i1",
        guid="b-huge",
        title="Project Hail Mary Retail EPUB",
        protocol="usenet",
        size_bytes=200 * 1_048_576,
    )
    ev_huge = engine.evaluate_one(huge_epub, snap, DecisionContext(media_type="books"))
    assert ev_huge.decision.approved is False
    assert any(r.code == "SIZE_EXCEEDS_MAX" for r in ev_huge.decision.rejections)

    # Already at EPUB cutoff (CF=0), Retail EPUB (CF=80) approved as Custom Format upgrade!
    retail_epub = ReleaseCandidate(
        indexer_id="i1",
        guid="b-retail",
        title="Project Hail Mary Retail EPUB",
        protocol="usenet",
        size_bytes=5 * 1_048_576,
    )
    ev_cf_up = engine.evaluate_one(
        retail_epub,
        snap,
        DecisionContext(
            media_type="books",
            existing_quality_id="epub",
            existing_custom_format_score=0,
        ),
    )
    assert ev_cf_up.decision.approved is True

    # Already at EPUB cutoff with CF=100 -> rejected as CUTOFF_ALREADY_MET
    ev_at_cap = engine.evaluate_one(
        retail_epub,
        snap,
        DecisionContext(
            media_type="books",
            existing_quality_id="epub",
            existing_custom_format_score=100,
        ),
    )
    assert ev_at_cap.decision.approved is False
    assert any(r.code == "CUTOFF_ALREADY_MET" for r in ev_at_cap.decision.rejections)


def test_500_candidate_deterministic_benchmark_under_150ms_sc001() -> None:
    hdr_cf = CustomFormatDTO(
        format_id="cf-hdr",
        media_type="movies",
        name="HDR",
        conditions=[
            CustomFormatConditionDTO(
                name="HDR",
                condition_type="release_title",
                pattern=r"\b(?:HDR|DV)\b",
                required=False,
            )
        ],
    )
    snap = EvaluationSnapshot.build(
        quality_profile=_movie_profile(format_scores={"cf-hdr": 50}),
        quality_defs=_movie_defs(),
        custom_formats=[hdr_cf],
        release_profiles=[],
        blocklist_entries=[],
        available_protocols={"usenet", "torrent"},
        parser=BaselineMediaParser("movies"),
    )
    engine = DecisionEngine()
    ctx = DecisionContext(media_type="movies", expected_title="Dune", expected_year=2021)

    templates = [
        "Dune.2021.1080p.BluRay.HDR-GRP",
        "Dune.2021.1080p.WEB-DL-GRP",
        "Dune.2021.720p.BluRay.PROPER-GRP",
        "Dune.2021.2160p.WEB-DL.DV-GRP",
        "Dune.2021.HDCAM-BAD",
    ]
    candidates = [
        ReleaseCandidate(
            indexer_id=f"idx-{i % 4}",
            indexer_priority=(i % 4) * 10 + 10,
            guid=f"guid-{i:04d}",
            title=f"{templates[i % len(templates)]}{i}",
            protocol="usenet" if i % 2 == 0 else "torrent",
            size_bytes=(5 + (i % 10)) * 1_000_000_000,
            seeders=(i % 50) + 1 if i % 2 == 1 else None,
            age_hours=float(i % 200) if i % 2 == 0 else None,
        )
        for i in range(500)
    ]

    t0 = time.perf_counter()
    ranked1 = engine.evaluate_many(candidates, snap, ctx)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 150.0, f"500-candidate benchmark took {elapsed_ms:.2f}ms (limit 150ms)"

    # Shuffle input order -> 100% identical deterministic ordering
    shuffled = list(candidates)
    random.Random(42).shuffle(shuffled)
    ranked2 = engine.evaluate_many(shuffled, snap, ctx)
    assert [r.candidate.guid for r in ranked1] == [r.candidate.guid for r in ranked2]
