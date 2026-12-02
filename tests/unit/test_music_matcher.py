"""Unit tests for weighted Album Release edition matching and Q1/Q2 validation (`FR-007`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from media_harvester.media.music.audio_probe import ProbedAudioTrack
from media_harvester.media.music.matcher import (
    CandidateReleaseEdition,
    CandidateTrackSlot,
    select_best_edition,
    verify_probed_album_quality,
)

RANKS = {
    "mp3_192": 10,
    "ogg_vorbis": 15,
    "mp3_v2": 20,
    "aac_256": 25,
    "mp3_v0": 30,
    "mp3_320": 40,
    "flac_16bit": 50,
    "alac": 55,
    "ape": 60,
    "wav": 65,
    "flac_24bit": 70,
}


def _fake_probed(
    idx: int,
    *,
    title: str,
    quality_id: str = "flac_16bit",
    codec: str = "flac",
    is_lossless: bool = True,
    duration_ms: int = 200_000,
    disc: int = 1,
    rel_mbid: str | None = None,
) -> ProbedAudioTrack:
    return ProbedAudioTrack(
        path=Path(f"/tmp/{idx:02d} - {title}.{codec}"),
        size_bytes=20_000_000,
        file_sha256=f"{idx:064x}",
        codec=codec,
        is_lossless=is_lossless,
        quality_id=quality_id,
        quality_title=quality_id.upper(),
        bitrate_kbps=None if is_lossless else 128,
        bitrate_mode="LOSSLESS" if is_lossless else "CBR",
        sample_rate_hz=44100,
        bit_depth=16 if is_lossless else None,
        channels=2,
        duration_ms=duration_ms,
        artist="Artist",
        album_artist="Artist",
        album="Album",
        title=title,
        track_number=idx,
        disc_number=disc,
        musicbrainz_release_id=rel_mbid,
    )


def _edition(eid: str, title: str, count: int, mbid: str | None = None) -> CandidateReleaseEdition:
    slots = tuple(
        CandidateTrackSlot(
            track_id=f"{eid}-t{i}",
            medium_number=1,
            track_number=i,
            title=f"Song {i}",
            track_artist="Artist",
            duration_ms=200_000,
        )
        for i in range(1, count + 1)
    )
    return CandidateReleaseEdition(
        album_release_id=eid,
        musicbrainz_release_id=mbid,
        title=title,
        medium_count=1,
        track_count=count,
        tracks=slots,
    )


@pytest.mark.unit
def test_weighted_edition_matcher_selects_deluxe_12_over_standard_10() -> None:
    std10 = _edition("ed-std", "Standard Edition", 10)
    dlx12 = _edition("ed-dlx", "Deluxe Edition", 12)
    probed12 = [_fake_probed(i, title=f"Song {i}") for i in range(1, 13)]

    best = select_best_edition(probed12, [std10, dlx12])
    assert best is not None
    assert best.edition.album_release_id == "ed-dlx"
    assert best.is_complete is True
    assert len(best.matched_pairs) == 12


@pytest.mark.unit
def test_incomplete_album_detected_cleanly() -> None:
    dlx12 = _edition("ed-dlx", "Deluxe Edition", 12)
    probed10 = [_fake_probed(i, title=f"Song {i}") for i in range(1, 11)]

    best = select_best_edition(probed10, [dlx12])
    assert best is not None
    assert best.is_complete is False
    assert len(best.matched_pairs) == 10
    assert len(best.unmatched_slots) == 2


@pytest.mark.unit
def test_q1_quality_verification_blocks_fake_lossy_and_allows_profile_valid_16bit() -> None:
    lossless_allowed = {"flac_16bit", "flac_24bit", "alac", "ape", "wav"}

    # Case 1: Advertised FLAC 24bit, actually probes as lossy MP3-192 -> BLOCK (fake/transcode)
    fake_tracks = [
        _fake_probed(1, title="Song 1", quality_id="mp3_192", codec="mp3", is_lossless=False)
    ]
    res_fake = verify_probed_album_quality(
        probed_tracks=fake_tracks,
        advertised_quality_id="flac_24bit",
        allowed_quality_ids={"mp3_192", "flac_16bit", "flac_24bit"},
        quality_ranks=RANKS,
    )
    assert res_fake.ok is False
    assert res_fake.block_code == "QUALITY_MISMATCH"
    assert "lossy" in res_fake.reason.lower()

    # Case 2: Advertised FLAC 24bit probes as 16-bit FLAC (allowed by Lossless) -> PASS!
    flac16_tracks = [_fake_probed(1, title="Song 1", quality_id="flac_16bit", codec="flac")]
    res_16 = verify_probed_album_quality(
        probed_tracks=flac16_tracks,
        advertised_quality_id="flac_24bit",
        allowed_quality_ids=lossless_allowed,
        quality_ranks=RANKS,
    )
    assert res_16.ok is True
    assert res_16.effective_quality_id == "flac_16bit"
    assert len(res_16.warnings) == 1

    # Case 3: Downgrade check (existing FLAC 24bit -> incoming FLAC 16bit) -> BLOCK
    res_down = verify_probed_album_quality(
        probed_tracks=flac16_tracks,
        advertised_quality_id="flac_16bit",
        allowed_quality_ids=lossless_allowed,
        quality_ranks=RANKS,
        existing_quality_id="flac_24bit",
    )
    assert res_down.ok is False
    assert res_down.block_code == "QUALITY_MISMATCH"
    assert "downgrade" in res_down.reason.lower()
