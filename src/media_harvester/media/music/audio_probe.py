"""Strictly Read-Only Audio Tag & Technical Stream Prober (`FR-007`, Constitution Principle II).

Uses `mutagen` (pure Python, already installed in `pyproject.toml`) strictly read-only
inside `asyncio.to_thread()` behind a bounded concurrency semaphore.
NEVER calls `.save()` or modifies a single byte of any user audio file.
Zero imports from `media.audiobooks` (strict Principle III isolation).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.monkeysaudio import MonkeysAudio
from mutagen.mp3 import MP3, BitrateMode
from mutagen.mp4 import MP4
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from media_harvester.media.music.parser import LOSSLESS_QUALITY_IDS, QUALITY_TITLES

_PROBE_SEMAPHORE = asyncio.Semaphore(4)
_YEAR_RE = re.compile(r"\b((?:19|20)\d{2})\b")


class UnreadableAudioError(ValueError):
    """Raised when an audio file is corrupt, empty, or has unreadable headers."""


@dataclass(frozen=True, slots=True)
class ProbedAudioTrack:
    path: Path
    size_bytes: int
    file_sha256: str
    codec: str
    is_lossless: bool
    quality_id: str
    quality_title: str
    bitrate_kbps: int | None
    bitrate_mode: str | None
    sample_rate_hz: int | None
    bit_depth: int | None
    channels: int | None
    duration_ms: int
    artist: str = ""
    album_artist: str = ""
    album: str = ""
    title: str = ""
    track_number: int | None = None
    track_total: int | None = None
    disc_number: int = 1
    disc_total: int | None = None
    year: int | None = None
    is_compilation: bool = False
    musicbrainz_artist_id: str | None = None
    musicbrainz_album_artist_id: str | None = None
    musicbrainz_release_group_id: str | None = None
    musicbrainz_release_id: str | None = None
    musicbrainz_recording_id: str | None = None
    musicbrainz_track_id: str | None = None
    raw_tags: dict[str, Any] = field(default_factory=dict)


def compute_sha256_sync(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _parse_int_pair(raw: Any) -> tuple[int | None, int | None]:
    if raw is None:
        return (None, None)
    if isinstance(raw, tuple) and len(raw) >= 1:
        first = int(raw[0]) if raw[0] else None
        second = int(raw[1]) if len(raw) > 1 and raw[1] else None
        return (first, second)
    text = str(raw).strip()
    if not text:
        return (None, None)
    if "/" in text:
        left, right = text.split("/", 1)
        a = int(left.strip()) if left.strip().isdigit() else None
        b = int(right.strip()) if right.strip().isdigit() else None
        return (a, b)
    return (int(text) if text.isdigit() else None, None)


def _first_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="ignore").strip()
    if isinstance(value, (list, tuple)):
        for item in value:
            s = _first_str(item)
            if s:
                return s
        return ""
    # Mutagen ID3 Frame objects expose `.text`
    text_attr = getattr(value, "text", None)
    if text_attr is not None:
        return _first_str(text_attr)
    return str(value).strip()


def _parse_year(raw: str) -> int | None:
    if not raw:
        return None
    m = _YEAR_RE.search(raw)
    return int(m.group(1)) if m else None


def _extract_tags(audio: Any) -> dict[str, Any]:
    tags = getattr(audio, "tags", None)
    if tags is None:
        return {}

    out: dict[str, Any] = {}

    if isinstance(audio, MP4):
        out["artist"] = _first_str(tags.get("\xa9ART"))
        out["album_artist"] = _first_str(tags.get("aART"))
        out["album"] = _first_str(tags.get("\xa9alb"))
        out["title"] = _first_str(tags.get("\xa9nam"))
        out["year"] = _parse_year(_first_str(tags.get("\xa9day")))
        trkn = tags.get("trkn")
        if isinstance(trkn, list) and trkn:
            out["track_number"], out["track_total"] = _parse_int_pair(trkn[0])
        disk = tags.get("disk")
        if isinstance(disk, list) and disk:
            out["disc_number"], out["disc_total"] = _parse_int_pair(disk[0])
        cpil = tags.get("cpil")
        out["is_compilation"] = bool(
            cpil and (cpil is True or (isinstance(cpil, list) and bool(cpil[0])))
        )
        mb_map = {
            "----:com.apple.iTunes:MusicBrainz Artist Id": "musicbrainz_artist_id",
            "----:com.apple.iTunes:MusicBrainz Album Artist Id": "musicbrainz_album_artist_id",
            "----:com.apple.iTunes:MusicBrainz Release Group Id": "musicbrainz_release_group_id",
            "----:com.apple.iTunes:MusicBrainz Album Id": "musicbrainz_release_id",
            "----:com.apple.iTunes:MusicBrainz Release Track Id": "musicbrainz_track_id",
            "----:com.apple.iTunes:MusicBrainz Track Id": "musicbrainz_recording_id",
        }
        for key, dest in mb_map.items():
            val = _first_str(tags.get(key))
            if val:
                out[dest] = val
        return out

    if isinstance(audio, (MP3, WAVE, AIFF)):
        out["artist"] = _first_str(tags.get("TPE1"))
        out["album_artist"] = _first_str(tags.get("TPE2"))
        out["album"] = _first_str(tags.get("TALB"))
        out["title"] = _first_str(tags.get("TIT2"))
        out["year"] = _parse_year(_first_str(tags.get("TDRC") or tags.get("TYER")))
        out["track_number"], out["track_total"] = _parse_int_pair(_first_str(tags.get("TRCK")))
        out["disc_number"], out["disc_total"] = _parse_int_pair(_first_str(tags.get("TPOS")))
        tcmp = _first_str(tags.get("TCMP"))
        out["is_compilation"] = tcmp in {"1", "true", "True"}
        for frame_key, frame in tags.items():
            key_lower = str(frame_key).lower()
            if key_lower.startswith("txxx:"):
                desc = key_lower[5:].strip()
                val = _first_str(frame)
                if not val:
                    continue
                if desc == "musicbrainz artist id":
                    out["musicbrainz_artist_id"] = val
                elif desc == "musicbrainz album artist id":
                    out["musicbrainz_album_artist_id"] = val
                elif desc == "musicbrainz release group id":
                    out["musicbrainz_release_group_id"] = val
                elif desc == "musicbrainz album id":
                    out["musicbrainz_release_id"] = val
                elif desc == "musicbrainz release track id":
                    out["musicbrainz_track_id"] = val
                elif desc == "musicbrainz track id":
                    out["musicbrainz_recording_id"] = val
            elif key_lower.startswith("ufid:http://musicbrainz.org"):
                data = getattr(frame, "data", b"")
                if isinstance(data, bytes) and data:
                    out["musicbrainz_recording_id"] = data.decode("utf-8", errors="ignore").strip()
        return out

    # Vorbis Comments (FLAC, OggVorbis, OggOpus) & APEv2 (MonkeysAudio)
    lowered: dict[str, Any] = {str(k).lower(): v for k, v in tags.items()}
    out["artist"] = _first_str(lowered.get("artist"))
    out["album_artist"] = _first_str(lowered.get("albumartist") or lowered.get("album artist"))
    out["album"] = _first_str(lowered.get("album"))
    out["title"] = _first_str(lowered.get("title"))
    out["year"] = _parse_year(
        _first_str(lowered.get("date") or lowered.get("year") or lowered.get("originaldate"))
    )
    tn, tt = _parse_int_pair(_first_str(lowered.get("tracknumber")))
    out["track_number"] = tn
    out["track_total"] = tt or _parse_int_pair(_first_str(lowered.get("tracktotal")))[0]
    dn, dt = _parse_int_pair(_first_str(lowered.get("discnumber")))
    out["disc_number"] = dn
    out["disc_total"] = dt or _parse_int_pair(_first_str(lowered.get("disctotal")))[0]
    comp = _first_str(lowered.get("compilation")).lower()
    out["is_compilation"] = comp in {"1", "true", "yes"}
    mb_vorbis = {
        "musicbrainz_artistid": "musicbrainz_artist_id",
        "musicbrainz_albumartistid": "musicbrainz_album_artist_id",
        "musicbrainz_releasegroupid": "musicbrainz_release_group_id",
        "musicbrainz_albumid": "musicbrainz_release_id",
        "musicbrainz_releasetrackid": "musicbrainz_track_id",
        "musicbrainz_trackid": "musicbrainz_recording_id",
    }
    for key, dest in mb_vorbis.items():
        val = _first_str(lowered.get(key))
        if val:
            out[dest] = val
    return out


def _map_quality(
    *,
    codec: str,
    bitrate_kbps: int | None,
    bitrate_mode: str | None,
    bit_depth: int | None,
    sample_rate_hz: int | None,
) -> str:
    if codec == "flac":
        if (bit_depth is not None and bit_depth >= 24) or (
            sample_rate_hz is not None
            and sample_rate_hz > 48000
            and (bit_depth is None or bit_depth >= 24)
        ):
            return "flac_24bit"
        return "flac_16bit"
    if codec == "alac":
        return "alac"
    if codec == "ape":
        return "ape"
    if codec in {"wav", "aiff"}:
        return "wav"
    if codec in {"ogg_vorbis", "opus"}:
        return "ogg_vorbis"
    if codec == "aac":
        return "aac_256"
    if codec == "mp3":
        br = bitrate_kbps or 0
        if bitrate_mode == "VBR":
            if br >= 220:
                return "mp3_v0"
            if br >= 165:
                return "mp3_v2"
            return "mp3_192"
        if br >= 280:
            return "mp3_320"
        return "mp3_192"
    return "mp3_192"


def probe_audio_file_sync(path: Path) -> ProbedAudioTrack:
    """Inspect a single audio file strictly read-only via `mutagen`."""
    if not path.exists() or not path.is_file():
        raise UnreadableAudioError(f"Audio file does not exist: {path}")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        raise UnreadableAudioError(f"Audio file is empty (0 bytes): {path.name}")

    try:
        audio = mutagen.File(str(path), easy=False)
    except Exception as exc:
        raise UnreadableAudioError(
            f"Corrupt or unreadable audio headers in '{path.name}': {exc}"
        ) from exc

    if audio is None or getattr(audio, "info", None) is None:
        raise UnreadableAudioError(f"Unsupported or unreadable audio container: '{path.name}'")

    info = audio.info
    length_sec = float(getattr(info, "length", 0.0) or 0.0)
    duration_ms = round(length_sec * 1000)
    if duration_ms <= 0:
        raise UnreadableAudioError(f"Audio file '{path.name}' reported non-positive duration")

    bitrate_raw = getattr(info, "bitrate", None)
    bitrate_kbps = (
        round(bitrate_raw / 1000)
        if isinstance(bitrate_raw, (int, float)) and bitrate_raw > 0
        else None
    )
    sample_rate_raw = getattr(info, "sample_rate", None)
    sample_rate_hz = (
        int(sample_rate_raw)
        if isinstance(sample_rate_raw, (int, float)) and sample_rate_raw > 0
        else None
    )
    bits_raw = getattr(info, "bits_per_sample", None)
    bit_depth = int(bits_raw) if isinstance(bits_raw, int) and bits_raw > 0 else None
    channels_raw = getattr(info, "channels", None)
    channels = int(channels_raw) if isinstance(channels_raw, int) and channels_raw > 0 else None

    bitrate_mode: str | None = None
    codec = "unknown"
    if isinstance(audio, FLAC):
        codec = "flac"
        bitrate_mode = "LOSSLESS"
    elif isinstance(audio, MP3):
        codec = "mp3"
        bm = getattr(info, "bitrate_mode", BitrateMode.UNKNOWN)
        bitrate_mode = "VBR" if bm in {BitrateMode.VBR, BitrateMode.ABR} else "CBR"
    elif isinstance(audio, MP4):
        codec_str = str(getattr(info, "codec", "") or "").lower()
        if "alac" in codec_str:
            codec = "alac"
            bitrate_mode = "LOSSLESS"
        else:
            codec = "aac"
            bitrate_mode = "CBR"
    elif isinstance(audio, OggVorbis):
        codec = "ogg_vorbis"
        bitrate_mode = "VBR"
    elif isinstance(audio, OggOpus):
        codec = "opus"
        bitrate_mode = "VBR"
    elif isinstance(audio, MonkeysAudio):
        codec = "ape"
        bitrate_mode = "LOSSLESS"
    elif isinstance(audio, WAVE):
        codec = "wav"
        bitrate_mode = "LOSSLESS"
    elif isinstance(audio, AIFF):
        codec = "aiff"
        bitrate_mode = "LOSSLESS"
    else:
        ext = path.suffix.lower().lstrip(".")
        codec = ext or "unknown"

    quality_id = _map_quality(
        codec=codec,
        bitrate_kbps=bitrate_kbps,
        bitrate_mode=bitrate_mode,
        bit_depth=bit_depth,
        sample_rate_hz=sample_rate_hz,
    )
    quality_title = QUALITY_TITLES.get(quality_id, quality_id)
    is_lossless = quality_id in LOSSLESS_QUALITY_IDS
    tags = _extract_tags(audio)
    sha256 = compute_sha256_sync(path)

    return ProbedAudioTrack(
        path=path,
        size_bytes=size_bytes,
        file_sha256=sha256,
        codec=codec,
        is_lossless=is_lossless,
        quality_id=quality_id,
        quality_title=quality_title,
        bitrate_kbps=bitrate_kbps,
        bitrate_mode=bitrate_mode,
        sample_rate_hz=sample_rate_hz,
        bit_depth=bit_depth,
        channels=channels,
        duration_ms=duration_ms,
        artist=str(tags.get("artist") or ""),
        album_artist=str(tags.get("album_artist") or ""),
        album=str(tags.get("album") or ""),
        title=str(tags.get("title") or ""),
        track_number=tags.get("track_number"),
        track_total=tags.get("track_total"),
        disc_number=int(tags.get("disc_number") or 1),
        disc_total=tags.get("disc_total"),
        year=tags.get("year"),
        is_compilation=bool(tags.get("is_compilation")),
        musicbrainz_artist_id=tags.get("musicbrainz_artist_id"),
        musicbrainz_album_artist_id=tags.get("musicbrainz_album_artist_id"),
        musicbrainz_release_group_id=tags.get("musicbrainz_release_group_id"),
        musicbrainz_release_id=tags.get("musicbrainz_release_id"),
        musicbrainz_recording_id=tags.get("musicbrainz_recording_id"),
        musicbrainz_track_id=tags.get("musicbrainz_track_id"),
        raw_tags={
            "artist": tags.get("artist") or "",
            "album_artist": tags.get("album_artist") or "",
            "album": tags.get("album") or "",
            "title": tags.get("title") or "",
            "track_number": tags.get("track_number"),
            "disc_number": int(tags.get("disc_number") or 1),
            "year": tags.get("year"),
            "is_compilation": bool(tags.get("is_compilation")),
            "musicbrainz_release_id": tags.get("musicbrainz_release_id"),
            "musicbrainz_release_group_id": tags.get("musicbrainz_release_group_id"),
        },
    )


async def probe_audio_file(path: Path) -> ProbedAudioTrack:
    """Async strictly read-only audio prober executed in a bounded worker thread."""
    async with _PROBE_SEMAPHORE:
        return await asyncio.to_thread(probe_audio_file_sync, path)
