"""Strictly read-only audio header, duration & chapter inspector (`007-media-audiobooks`).

Constitution Principle II & VII:
- Opens files STRICTLY read-only via `mutagen` inside `asyncio.to_thread(...)`.
- NEVER calls `.save()`, NEVER writes sidecars, NEVER mutates audio tags or transcodes.
- Optional `ffprobe` read-only fallback is invoked only when inspecting `.m4b`/`.m4a`
  files whose Nero `chpl` chapters are absent and `ffprobe` is installed on the host.
"""

from __future__ import annotations

import asyncio
import json
import shutil
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen
from mutagen.mp4 import MP4

AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".m4b", ".m4a", ".mp3", ".flac", ".opus", ".aac", ".ogg"}
)

_EXT_FORMAT_MAP: dict[str, str] = {
    ".m4b": "M4B",
    ".m4a": "M4A",
    ".mp3": "MP3",
    ".flac": "FLAC",
    ".opus": "OPUS",
    ".aac": "AAC",
    ".ogg": "OGG",
}


class AudioProbeError(RuntimeError):
    """Raised when an audio file is corrupt or unreadable during read-only inspection."""


@dataclass(slots=True)
class AudioFileProbe:
    path: Path
    format: str
    codec: str
    duration_seconds: float
    bitrate_kbps: int
    sample_rate_hz: int | None
    channels: int | None
    size_bytes: int
    has_chapters: bool = False
    chapter_count: int = 0
    tag_hints: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class AudioSetProbe:
    files: list[AudioFileProbe]
    format: str
    codec: str
    total_size_bytes: int
    total_duration_seconds: float
    avg_bitrate_kbps: int
    file_count: int
    has_chapters: bool
    chapter_count: int
    tag_hints: dict[str, str] = field(default_factory=dict)


def ffprobe_available() -> bool:
    """Return True if optional `ffprobe` binary is available on PATH."""
    return shutil.which("ffprobe") is not None


def _first_tag_str(tags: Any, keys: Sequence[str]) -> str | None:
    if tags is None:
        return None
    for key in keys:
        try:
            val = tags.get(key)
        except Exception:
            continue
        if val is None:
            continue
        if isinstance(val, (list, tuple)):
            for item in val:
                text = str(item).strip()
                if text:
                    return text
        else:
            # ID3 frames expose `.text`
            frame_text = getattr(val, "text", None)
            if isinstance(frame_text, list) and frame_text:
                text = str(frame_text[0]).strip()
                if text:
                    return text
            text = str(val).strip()
            if text:
                return text
    return None


def _extract_tag_hints(audio: Any) -> dict[str, str]:
    tags = getattr(audio, "tags", None)
    if tags is None:
        return {}
    hints: dict[str, str] = {}
    mappings: dict[str, tuple[str, ...]] = {
        "title": ("\xa9nam", "TALB", "TIT2", "album", "title"),
        "album": ("\xa9alb", "TALB", "album"),
        "artist": ("\xa9ART", "TPE1", "aART", "TPE2", "artist", "albumartist"),
        "narrator": ("\xa9wrt", "TCOM", "narrator", "composer", "----:com.apple.iTunes:NARRATOR"),
        "year": ("\xa9day", "TDRC", "TYER", "date", "year"),
        "series": ("----:com.apple.iTunes:SERIES", "MVNM", "series"),
        "series_position": ("----:com.apple.iTunes:SERIES-PART", "MVIN", "series-part"),
        "asin": ("----:com.apple.iTunes:ASIN", "TXXX:ASIN", "asin"),
    }
    for field_name, keys in mappings.items():
        val = _first_tag_str(tags, keys)
        if val:
            hints[field_name] = val
    return hints


def _detect_mp4_chapters_sync(mp4_obj: MP4) -> int:
    """Inspect Nero `chpl` chapter entries strictly read-only via Mutagen MP4."""
    chapters = getattr(mp4_obj, "chapters", None)
    if chapters is not None:
        try:
            return len(chapters)
        except TypeError:
            pass
    return 0


def _probe_single_file_sync(path: Path) -> AudioFileProbe:
    if not path.exists() or not path.is_file():
        raise AudioProbeError(f"Audio file does not exist: {path}")
    size_bytes = path.stat().st_size
    if size_bytes <= 0:
        raise AudioProbeError(f"Audio file is empty (0 bytes): {path.name}")

    ext = path.suffix.lower()
    fmt = _EXT_FORMAT_MAP.get(ext, ext.lstrip(".").upper() or "AUDIO")

    try:
        audio = mutagen.File(str(path), easy=False)
    except Exception as exc:
        raise AudioProbeError(f"Failed to read audio headers from '{path.name}': {exc}") from exc

    if audio is None or getattr(audio, "info", None) is None:
        raise AudioProbeError(
            f"Unsupported or corrupt audio file (unreadable headers): {path.name}"
        )

    info = audio.info
    duration_seconds = float(getattr(info, "length", 0.0) or 0.0)
    raw_bitrate = int(getattr(info, "bitrate", 0) or 0)
    bitrate_kbps = (
        round(raw_bitrate / 1000.0)
        if raw_bitrate > 0
        else (
            round((size_bytes * 8.0) / (duration_seconds * 1000.0)) if duration_seconds > 0.0 else 0
        )
    )
    sample_rate = getattr(info, "sample_rate", None)
    channels = getattr(info, "channels", None)

    codec_raw = getattr(info, "codec", None)
    if codec_raw:
        codec = str(codec_raw).upper()
    elif ext in (".m4b", ".m4a", ".aac"):
        codec = "AAC"
    elif ext == ".mp3":
        codec = "MP3"
    elif ext == ".flac":
        codec = "FLAC"
    elif ext == ".opus":
        codec = "OPUS"
    elif ext == ".ogg":
        codec = "VORBIS"
    else:
        codec = fmt

    chapter_count = 0
    if isinstance(audio, MP4):
        chapter_count = _detect_mp4_chapters_sync(audio)

    tag_hints = _extract_tag_hints(audio)

    return AudioFileProbe(
        path=path,
        format=fmt,
        codec=codec,
        duration_seconds=max(0.0, duration_seconds),
        bitrate_kbps=max(0, bitrate_kbps),
        sample_rate_hz=int(sample_rate) if isinstance(sample_rate, (int, float)) else None,
        channels=int(channels) if isinstance(channels, (int, float)) else None,
        size_bytes=size_bytes,
        has_chapters=chapter_count > 0,
        chapter_count=chapter_count,
        tag_hints=tag_hints,
    )


async def _probe_ffprobe_chapters(path: Path, timeout_seconds: float = 5.0) -> int:
    """Optional read-only ffprobe fallback to count QuickTime text-track chapters."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return 0
    try:
        proc = await asyncio.create_subprocess_exec(
            ffprobe_bin,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_chapters",
            "--",
            str(path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_seconds)
        if proc.returncode != 0 or not stdout:
            return 0
        data = json.loads(stdout.decode("utf-8", errors="ignore"))
        chapters = data.get("chapters") if isinstance(data, dict) else []
        return len(chapters) if isinstance(chapters, list) else 0
    except Exception:
        return 0


class AudioInspector:
    """Async strictly read-only audio file & multi-file set inspector."""

    def __init__(self, *, enable_ffprobe_fallback: bool = True) -> None:
        self._enable_ffprobe_fallback = enable_ffprobe_fallback

    async def probe_file(self, path: Path) -> AudioFileProbe:
        probe = await asyncio.to_thread(_probe_single_file_sync, path)
        if (
            self._enable_ffprobe_fallback
            and not probe.has_chapters
            and path.suffix.lower() in (".m4b", ".m4a")
        ):
            ff_chapters = await _probe_ffprobe_chapters(path)
            if ff_chapters > 0:
                probe.has_chapters = True
                probe.chapter_count = ff_chapters
        return probe

    async def probe_set(self, ordered_paths: Sequence[Path]) -> AudioSetProbe:
        if not ordered_paths:
            raise AudioProbeError("No audio files supplied for inspection.")

        probes: list[AudioFileProbe] = []
        for path in ordered_paths:
            probes.append(await self.probe_file(path))

        total_size = sum(p.size_bytes for p in probes)
        total_duration = sum(p.duration_seconds for p in probes)
        if total_duration > 0.0:
            weighted_br = sum(p.bitrate_kbps * p.duration_seconds for p in probes) / total_duration
            avg_bitrate = round(weighted_br)
        else:
            avg_bitrate = round(sum(p.bitrate_kbps for p in probes) / len(probes))

        # Primary format: pick the format of the first (or largest) file
        primary = max(probes, key=lambda p: p.size_bytes)
        total_chapters = sum(p.chapter_count for p in probes)
        has_chapters = any(p.has_chapters for p in probes)

        merged_hints: dict[str, str] = {}
        for p in probes:
            for k, v in p.tag_hints.items():
                merged_hints.setdefault(k, v)

        return AudioSetProbe(
            files=probes,
            format=primary.format,
            codec=primary.codec,
            total_size_bytes=total_size,
            total_duration_seconds=total_duration,
            avg_bitrate_kbps=avg_bitrate,
            file_count=len(probes),
            has_chapters=has_chapters,
            chapter_count=total_chapters,
            tag_hints=merged_hints,
        )
