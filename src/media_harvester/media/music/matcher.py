"""Weighted Album Release Edition Matcher & Q1/Q2 Import Validation (`FR-007`).

Implements:
1. Weighted Album Release edition scoring (MBID bonus, track count, disc count, normalized
   track title similarity via stdlib `difflib.SequenceMatcher`, and duration similarity).
2. Clarification Q1 (`Quality Mismatch`): blocks automatic import when an advertised lossless
   release probes as lossy (fake/transcoded) OR when the real probed quality is disallowed by
   (or a downgrade under) the Artist's Quality Profile; otherwise passes with real probed quality.
3. Clarification Q2 (`Incomplete Album` & Manual Partial Override): blocks automatic import
   whenever tracks are missing; permits edition switch or audited `allow_partial_import`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from media_harvester.media.music.audio_probe import ProbedAudioTrack
from media_harvester.media.music.parser import (
    LOSSLESS_QUALITY_IDS,
    LOSSY_QUALITY_IDS,
    QUALITY_TITLES,
)

_NORM_RE = re.compile(r"[^\w\s]", re.UNICODE)
_MULTI_WS_RE = re.compile(r"\s+")
_FILENAME_TRACK_RE = re.compile(
    r"^(?:(?P<disc>\d{1,2})[\-\.])?(?P<track>\d{1,3})\s*[\-._\s]\s*(?P<title>.+)$"
)


@dataclass(frozen=True, slots=True)
class CandidateTrackSlot:
    track_id: str
    medium_number: int
    track_number: int
    title: str
    track_artist: str
    duration_ms: int
    musicbrainz_recording_id: str | None = None


@dataclass(frozen=True, slots=True)
class CandidateReleaseEdition:
    album_release_id: str
    musicbrainz_release_id: str | None
    title: str
    medium_count: int
    track_count: int
    tracks: tuple[CandidateTrackSlot, ...]


@dataclass(frozen=True, slots=True)
class TrackMatchPair:
    probed: ProbedAudioTrack
    slot: CandidateTrackSlot
    title_similarity: float
    duration_delta_ms: int


@dataclass(frozen=True, slots=True)
class EditionMatchResult:
    edition: CandidateReleaseEdition
    score: float
    matched_pairs: tuple[TrackMatchPair, ...]
    unmatched_slots: tuple[CandidateTrackSlot, ...]
    unmatched_files: tuple[ProbedAudioTrack, ...]
    is_complete: bool


@dataclass(frozen=True, slots=True)
class QualityVerificationResult:
    ok: bool
    effective_quality_id: str
    effective_quality_title: str
    is_lossless: bool
    block_code: str | None = None
    reason: str = ""
    warnings: tuple[str, ...] = field(default_factory=tuple)


def _normalize_title(text: str) -> str:
    cleaned = _NORM_RE.sub(" ", (text or "").lower())
    return _MULTI_WS_RE.sub(" ", cleaned).strip()


def _infer_track_meta(probed: ProbedAudioTrack) -> tuple[int, int | None, str]:
    disc = probed.disc_number or 1
    track_no = probed.track_number
    title = probed.title.strip()
    if track_no is None or not title:
        m = _FILENAME_TRACK_RE.match(probed.path.stem.strip())
        if m:
            if m.group("disc") and disc == 1:
                disc = int(m.group("disc"))
            if track_no is None:
                track_no = int(m.group("track"))
            if not title:
                title = m.group("title").strip()
    if not title:
        title = probed.path.stem.strip()
    return (disc, track_no, title)


def _title_similarity(a: str, b: str) -> float:
    na = _normalize_title(a)
    nb = _normalize_title(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def score_edition_match(
    probed_tracks: Sequence[ProbedAudioTrack],
    edition: CandidateReleaseEdition,
) -> EditionMatchResult:
    """Align probed audio files to a candidate `AlbumRelease` edition and compute weighted score."""
    if not probed_tracks or not edition.tracks:
        return EditionMatchResult(
            edition=edition,
            score=0.0,
            matched_pairs=(),
            unmatched_slots=edition.tracks,
            unmatched_files=tuple(probed_tracks),
            is_complete=False,
        )

    score = 0.0

    # 1. Embedded MusicBrainz Release ID exact bonus (+50)
    mb_rel_ids = {
        p.musicbrainz_release_id.lower() for p in probed_tracks if p.musicbrainz_release_id
    }
    if edition.musicbrainz_release_id and edition.musicbrainz_release_id.lower() in mb_rel_ids:
        score += 50.0

    # 2. Track count match (+30 exact, -5 per diff)
    expected_count = edition.track_count or len(edition.tracks)
    track_diff = abs(len(probed_tracks) - expected_count)
    score += max(0.0, 30.0 - (track_diff * 5.0))

    # 3. Disc/medium count match (+15 exact)
    probed_discs = {max(1, _infer_track_meta(p)[0]) for p in probed_tracks}
    if len(probed_discs) == max(1, edition.medium_count):
        score += 15.0

    # Align probed files to track slots:
    # Pass A: Exact recording MBID
    # Pass B: Exact (disc_number, track_number)
    # Pass C: Best title similarity among remaining slots
    remaining_slots: list[CandidateTrackSlot] = list(edition.tracks)
    remaining_files: list[ProbedAudioTrack] = list(probed_tracks)
    matched: list[TrackMatchPair] = []

    def _pair(p: ProbedAudioTrack, s: CandidateTrackSlot, inferred_title: str) -> None:
        sim = _title_similarity(inferred_title, s.title)
        dur_delta = abs(p.duration_ms - s.duration_ms) if s.duration_ms > 0 else 0
        matched.append(
            TrackMatchPair(probed=p, slot=s, title_similarity=sim, duration_delta_ms=dur_delta)
        )

    # Pass A: recording MBID
    for p in list(remaining_files):
        if not p.musicbrainz_recording_id:
            continue
        hit = next(
            (
                s
                for s in remaining_slots
                if s.musicbrainz_recording_id
                and s.musicbrainz_recording_id.lower() == p.musicbrainz_recording_id.lower()
            ),
            None,
        )
        if hit is not None:
            _, _, inf_title = _infer_track_meta(p)
            _pair(p, hit, inf_title)
            remaining_files.remove(p)
            remaining_slots.remove(hit)

    # Pass B: (disc, track) exact match
    for p in list(remaining_files):
        disc, trk_no, inf_title = _infer_track_meta(p)
        if trk_no is None:
            continue
        hit = next(
            (s for s in remaining_slots if s.medium_number == disc and s.track_number == trk_no),
            None,
        )
        if hit is not None:
            _pair(p, hit, inf_title)
            remaining_files.remove(p)
            remaining_slots.remove(hit)

    # Pass C: Title similarity fallback (>= 0.45)
    for p in list(remaining_files):
        _, _, inf_title = _infer_track_meta(p)
        best_slot: CandidateTrackSlot | None = None
        best_sim = 0.0
        for s in remaining_slots:
            sim = _title_similarity(inf_title, s.title)
            if sim > best_sim:
                best_sim = sim
                best_slot = s
        if best_slot is not None and best_sim >= 0.45:
            _pair(p, best_slot, inf_title)
            remaining_files.remove(p)
            remaining_slots.remove(best_slot)

    # 4. Track title similarity (up to +30) & 5. Duration similarity (up to +15)
    if matched:
        avg_title_sim = sum(m.title_similarity for m in matched) / len(edition.tracks)
        score += 30.0 * avg_title_sim

        dur_scores: list[float] = []
        for m in matched:
            if m.slot.duration_ms <= 0:
                dur_scores.append(0.75)
            elif m.duration_delta_ms <= 3000:
                dur_scores.append(1.0)
            elif m.duration_delta_ms >= 15000:
                dur_scores.append(0.0)
            else:
                dur_scores.append(1.0 - ((m.duration_delta_ms - 3000) / 12000.0))
        avg_dur = sum(dur_scores) / len(edition.tracks)
        score += 15.0 * avg_dur

    matched.sort(key=lambda m: (m.slot.medium_number, m.slot.track_number))
    is_complete = len(remaining_slots) == 0 and len(matched) == len(edition.tracks)
    return EditionMatchResult(
        edition=edition,
        score=round(score, 2),
        matched_pairs=tuple(matched),
        unmatched_slots=tuple(remaining_slots),
        unmatched_files=tuple(remaining_files),
        is_complete=is_complete,
    )


def select_best_edition(
    probed_tracks: Sequence[ProbedAudioTrack],
    editions: Sequence[CandidateReleaseEdition],
    *,
    preferred_release_id: str | None = None,
) -> EditionMatchResult | None:
    """Score all candidate editions and pick the closest match."""
    if not editions:
        return None
    if preferred_release_id:
        explicit = next((e for e in editions if e.album_release_id == preferred_release_id), None)
        if explicit is not None:
            return score_edition_match(probed_tracks, explicit)

    scored = [score_edition_match(probed_tracks, ed) for ed in editions]
    scored.sort(key=lambda res: (res.is_complete, res.score, len(res.matched_pairs)), reverse=True)
    return scored[0]


def verify_probed_album_quality(
    *,
    probed_tracks: Sequence[ProbedAudioTrack],
    advertised_quality_id: str | None,
    allowed_quality_ids: set[str],
    quality_ranks: dict[str, int],
    existing_quality_id: str | None = None,
    allow_quality_override: bool = False,
) -> QualityVerificationResult:
    """Enforce Clarification Q1 real probed quality verification.

    - Effective album quality = minimum-rank probed track across the album (catches mixed fakes).
    - Blocks automatically with `Quality Mismatch` if:
      1. Advertised quality is lossless AND real probed quality is lossy (fake/transcoded), OR
      2. Real probed quality is disallowed by the Artist's Quality Profile, OR
      3. Real probed quality is a strict rank downgrade below `existing_quality_id`.
    - Otherwise imports automatically and records the true probed quality (e.g. 16-bit FLAC
      advertised as 24-bit FLAC when 16-bit FLAC satisfies the profile).
    """
    if not probed_tracks:
        return QualityVerificationResult(
            ok=False,
            effective_quality_id="unknown",
            effective_quality_title="Unknown",
            is_lossless=False,
            block_code="NO_AUDIO_TRACKS",
            reason="No valid audio tracks found in download",
        )

    weakest = min(
        probed_tracks,
        key=lambda t: quality_ranks.get(t.quality_id, 0),
    )
    effective_id = weakest.quality_id
    effective_title = QUALITY_TITLES.get(effective_id, weakest.quality_title)
    effective_lossless = effective_id in LOSSLESS_QUALITY_IDS
    warnings: list[str] = []

    # 1. Fake / transcoded check (advertised lossless vs probed lossy)
    if advertised_quality_id in LOSSLESS_QUALITY_IDS and effective_id in LOSSY_QUALITY_IDS:
        adv_label = QUALITY_TITLES.get(advertised_quality_id, advertised_quality_id)
        msg = (
            f"Quality Mismatch: advertised lossless ({adv_label}) "
            f"but probed audio is lossy ({effective_title}, "
            f"{weakest.codec} {weakest.bitrate_kbps or '?'}kbps)"
        )
        if not allow_quality_override:
            return QualityVerificationResult(
                ok=False,
                effective_quality_id=effective_id,
                effective_quality_title=effective_title,
                is_lossless=effective_lossless,
                block_code="QUALITY_MISMATCH",
                reason=msg,
                warnings=(msg,),
            )
        warnings.append(f"Manual quality override accepted: {msg}")

    # 2. Artist Quality Profile membership check
    if allowed_quality_ids and effective_id not in allowed_quality_ids:
        msg = (
            f"Quality Mismatch: real probed quality '{effective_title}' is not allowed "
            "by the artist's Music Quality Profile"
        )
        if not allow_quality_override:
            return QualityVerificationResult(
                ok=False,
                effective_quality_id=effective_id,
                effective_quality_title=effective_title,
                is_lossless=effective_lossless,
                block_code="QUALITY_MISMATCH",
                reason=msg,
                warnings=(msg,),
            )
        warnings.append(f"Manual quality override accepted: {msg}")

    # 3. Downgrade check against existing owned files
    if existing_quality_id:
        existing_rank = quality_ranks.get(existing_quality_id, 0)
        new_rank = quality_ranks.get(effective_id, 0)
        if new_rank < existing_rank:
            msg = (
                f"Quality Mismatch: real probed quality '{effective_title}' would downgrade "
                f"existing '{QUALITY_TITLES.get(existing_quality_id, existing_quality_id)}'"
            )
            if not allow_quality_override:
                return QualityVerificationResult(
                    ok=False,
                    effective_quality_id=effective_id,
                    effective_quality_title=effective_title,
                    is_lossless=effective_lossless,
                    block_code="QUALITY_MISMATCH",
                    reason=msg,
                    warnings=(msg,),
                )
            warnings.append(f"Manual quality override accepted: {msg}")

    # Legitimate lossless variance note (e.g., 16-bit FLAC advertised as 24-bit FLAC)
    if (
        advertised_quality_id
        and advertised_quality_id != effective_id
        and advertised_quality_id in LOSSLESS_QUALITY_IDS
        and effective_lossless
    ):
        adv_label = QUALITY_TITLES.get(advertised_quality_id, advertised_quality_id)
        warnings.append(
            f"Advertised {adv_label} probed as {effective_title}; "
            "allowed by Quality Profile and recorded with true probed quality."
        )

    return QualityVerificationResult(
        ok=True,
        effective_quality_id=effective_id,
        effective_quality_title=effective_title,
        is_lossless=effective_lossless,
        warnings=tuple(warnings),
    )
