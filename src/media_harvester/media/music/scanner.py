"""Two-Step Strictly Read-Only Music Library Import Scanner (`FR-009`, Clarification Q5).

Inspects existing Music Root Folders via read-only `AudioProbe` and folder structure:
- Collapses multi-disc subdirectories (`Disc 01`/`Disc 02`, `CD1`/`CD2`) under their parent
  album folder so 2-disc box sets group cleanly as a single album.
- Detects `Various Artists` compilations via embedded `album_artist`, `compilation` tag,
  or multi-artist track consensus.
- Never modifies disk files, embedded tags, or database records during Step 1 scan.
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from media_harvester.media.music.audio_probe import (
    ProbedAudioTrack,
    UnreadableAudioError,
    probe_audio_file,
)
from media_harvester.media.music.strategy import MUSIC_AUDIO_EXTENSIONS

_DISC_DIR_RE = re.compile(r"^(?:disc|disk|cd|side)\s*0*(\d{1,2})\b", re.IGNORECASE)
_ALBUM_YEAR_DIR_RE = re.compile(r"^(?P<title>.+?)\s*[\(\[](?P<year>(?:19|20)\d{2})[\)\]]\s*$")
_VA_NAMES: frozenset[str] = frozenset(
    {"various artists", "various", "va", "v.a.", "soundtrack", "ost"}
)


@dataclass(slots=True)
class ScannedAlbumGroup:
    folder_path: Path
    inferred_artist: str
    inferred_album: str
    inferred_year: int | None
    is_various_artists: bool
    disc_count: int
    probed_tracks: list[ProbedAudioTrack] = field(default_factory=list)
    unreadable_files: list[str] = field(default_factory=list)
    embedded_artist_mbid: str | None = None
    embedded_release_group_mbid: str | None = None
    embedded_release_id: str | None = None


def _album_root_for_file(file_path: Path, scan_root: Path) -> tuple[Path, int | None]:
    """Return `(album_folder_path, inferred_disc_from_subdir)`."""
    parent = file_path.parent
    m = _DISC_DIR_RE.match(parent.name.strip())
    if m and parent != scan_root and parent.parent != scan_root.parent:
        return (parent.parent, int(m.group(1)))
    return (parent, None)


def _infer_names_from_folder(album_dir: Path, scan_root: Path) -> tuple[str, str, int | None]:
    dir_name = album_dir.name.strip()
    year: int | None = None
    m = _ALBUM_YEAR_DIR_RE.match(dir_name)
    album_title = m.group("title").strip() if m else dir_name
    if m:
        year = int(m.group("year"))

    artist_name = ""
    if album_dir.parent != scan_root and album_dir.parent != album_dir:
        artist_name = album_dir.parent.name.strip()
    elif " - " in album_title:
        left, right = album_title.split(" - ", 1)
        artist_name = left.strip()
        album_title = right.strip()
    return (artist_name, album_title, year)


def _collect_grouped_audio_files_sync(
    scan_root: Path,
) -> dict[Path, list[tuple[Path, int | None]]]:
    if not scan_root.exists() or not scan_root.is_dir():
        return {}
    grouped_files: dict[Path, list[tuple[Path, int | None]]] = {}
    for entry in sorted(scan_root.rglob("*")):
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in MUSIC_AUDIO_EXTENSIONS:
            continue
        album_dir, disc_hint = _album_root_for_file(entry, scan_root)
        grouped_files.setdefault(album_dir, []).append((entry, disc_hint))
    return grouped_files


async def scan_music_directory_readonly(scan_root: Path) -> list[ScannedAlbumGroup]:
    """Walk `scan_root` strictly read-only, grouping single-disc, multi-disc, and VA albums."""
    grouped_files = await asyncio.to_thread(_collect_grouped_audio_files_sync, scan_root)
    if not grouped_files:
        return []

    groups: list[ScannedAlbumGroup] = []
    for album_dir, file_entries in sorted(grouped_files.items()):
        probed: list[ProbedAudioTrack] = []
        unreadable: list[str] = []
        disc_numbers: set[int] = set()

        for file_path, disc_hint in file_entries:
            try:
                info = await probe_audio_file(file_path)
                # Preserve disc hint from `Disc 02/` subdirectory if embedded tag defaulted to 1
                if disc_hint is not None and disc_hint > 1 and info.disc_number == 1:
                    info = ProbedAudioTrack(
                        path=info.path,
                        size_bytes=info.size_bytes,
                        file_sha256=info.file_sha256,
                        codec=info.codec,
                        is_lossless=info.is_lossless,
                        quality_id=info.quality_id,
                        quality_title=info.quality_title,
                        bitrate_kbps=info.bitrate_kbps,
                        bitrate_mode=info.bitrate_mode,
                        sample_rate_hz=info.sample_rate_hz,
                        bit_depth=info.bit_depth,
                        channels=info.channels,
                        duration_ms=info.duration_ms,
                        artist=info.artist,
                        album_artist=info.album_artist,
                        album=info.album,
                        title=info.title,
                        track_number=info.track_number,
                        track_total=info.track_total,
                        disc_number=disc_hint,
                        disc_total=info.disc_total,
                        year=info.year,
                        is_compilation=info.is_compilation,
                        musicbrainz_artist_id=info.musicbrainz_artist_id,
                        musicbrainz_album_artist_id=info.musicbrainz_album_artist_id,
                        musicbrainz_release_group_id=info.musicbrainz_release_group_id,
                        musicbrainz_release_id=info.musicbrainz_release_id,
                        musicbrainz_recording_id=info.musicbrainz_recording_id,
                        musicbrainz_track_id=info.musicbrainz_track_id,
                        raw_tags=info.raw_tags,
                    )
                probed.append(info)
                disc_numbers.add(max(1, info.disc_number))
            except UnreadableAudioError as exc:
                unreadable.append(str(exc))

        folder_artist, folder_album, folder_year = _infer_names_from_folder(album_dir, scan_root)

        album_artists = [t.album_artist.strip() for t in probed if t.album_artist.strip()]
        track_artists = [t.artist.strip() for t in probed if t.artist.strip()]
        albums_tagged = [t.album.strip() for t in probed if t.album.strip()]
        years_tagged = [t.year for t in probed if t.year is not None]

        any_comp_flag = any(t.is_compilation for t in probed)
        dominant_aa = Counter(album_artists).most_common(1)[0][0] if album_artists else ""
        dominant_ta = Counter(track_artists).most_common(1)[0][0] if track_artists else ""
        distinct_track_artists = {a.lower() for a in track_artists}

        is_va = (
            any_comp_flag
            or dominant_aa.lower() in _VA_NAMES
            or folder_artist.lower() in _VA_NAMES
            or (not dominant_aa and len(distinct_track_artists) >= 3)
        )

        if is_va:
            inferred_artist = "Various Artists"
        else:
            inferred_artist = dominant_aa or dominant_ta or folder_artist or "Unknown Artist"

        inferred_album = (
            Counter(albums_tagged).most_common(1)[0][0]
            if albums_tagged
            else (folder_album or album_dir.name)
        )
        inferred_year = Counter(years_tagged).most_common(1)[0][0] if years_tagged else folder_year

        emb_artist_mbid = next(
            (
                t.musicbrainz_album_artist_id or t.musicbrainz_artist_id
                for t in probed
                if t.musicbrainz_album_artist_id or t.musicbrainz_artist_id
            ),
            None,
        )
        emb_rg_mbid = next(
            (t.musicbrainz_release_group_id for t in probed if t.musicbrainz_release_group_id),
            None,
        )
        emb_rel_mbid = next(
            (t.musicbrainz_release_id for t in probed if t.musicbrainz_release_id),
            None,
        )

        groups.append(
            ScannedAlbumGroup(
                folder_path=album_dir,
                inferred_artist=inferred_artist,
                inferred_album=inferred_album,
                inferred_year=inferred_year,
                is_various_artists=is_va,
                disc_count=max(1, len(disc_numbers)),
                probed_tracks=probed,
                unreadable_files=unreadable,
                embedded_artist_mbid=emb_artist_mbid,
                embedded_release_group_mbid=emb_rg_mbid,
                embedded_release_id=emb_rel_mbid,
            )
        )

    return groups
