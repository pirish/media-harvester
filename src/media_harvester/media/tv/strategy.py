"""TV Series Import Strategy (`TvImportStrategy`) enforcing Constitution Principle II (`FR-008`).

Classifies episode video files strictly read-only, excludes samples, featurettes, extras,
`.nfo` metadata files, and artwork clutter, and discovers matching companion external
subtitles (`.srt`, `.ass`, `.sub`, `.idx`) preserving language & modifier tags.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.importing.models import FileClassification
from media_harvester.core.importing.strategy import (
    ARCHIVE_EXTENSIONS,
    JUNK_EXTENSIONS,
    SUSPICIOUS_EXTENSIONS,
)

TV_VIDEO_EXTENSIONS: frozenset[str] = frozenset(
    {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".m2ts", ".webm"}
)
DEFAULT_SUBTITLE_EXTENSIONS: frozenset[str] = frozenset({".srt", ".ass", ".sub", ".idx"})

_SAMPLE_RE = re.compile(r"(?:^|[\s._\-/])sample(?:$|[\s._\-/])", re.IGNORECASE)
_EXTRAS_DIR_NAMES: frozenset[str] = frozenset(
    {
        "sample",
        "samples",
        "extras",
        "extra",
        "featurettes",
        "bonus",
        "behind the scenes",
        "deleted scenes",
        "interviews",
        "trailers",
        "subs",
        "subtitles",
    }
)
_EXTRAS_NAME_RE = re.compile(
    r"(?:^|[\s._\-])(?:featurette|trailer|behind[\s._-]*the[\s._-]*scenes|"
    r"deleted[\s._-]*scene|interview|ncop|nced|pv\d*)(?:$|[\s._\-])",
    re.IGNORECASE,
)


def is_sample_or_extra(path: Path, *, size_bytes: int = 0) -> bool:
    """Return True if a path looks like a sample clip, trailer, or bonus extra."""
    lower_parts = [p.lower() for p in path.parts[:-1]]
    for part in lower_parts:
        if part in _EXTRAS_DIR_NAMES and part not in {"subs", "subtitles"}:
            return True
    stem = path.stem
    if _SAMPLE_RE.search(stem):
        return True
    return bool(
        _EXTRAS_NAME_RE.search(stem) and (size_bytes == 0 or size_bytes < 150 * 1024 * 1024)
    )


def find_companion_subtitles(
    video_path: Path,
    *,
    allowed_extensions: Sequence[str] = (".srt", ".ass", ".sub", ".idx"),
) -> list[tuple[Path, str]]:
    """Discover companion subtitle files matching `video_path.stem` in the same folder or `Subs/`.

    Returns list of `(subtitle_path, suffix_preserving_tags)` e.g. `(".en.forced.srt")`.
    """
    exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed_extensions}
    stem_lower = video_path.stem.lower()
    parent = video_path.parent
    candidates: list[tuple[Path, str]] = []

    search_dirs = [parent]
    for sub_dir_name in ("Subs", "Subtitles", "subs", "subtitles"):
        sub_dir = parent / sub_dir_name
        if sub_dir.is_dir():
            search_dirs.append(sub_dir)

    seen: set[Path] = set()
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for entry in sorted(directory.iterdir()):
            if not entry.is_file() or entry in seen:
                continue
            ext = entry.suffix.lower()
            if ext not in exts:
                continue
            name_lower = entry.name.lower()
            if name_lower == f"{stem_lower}{ext}":
                seen.add(entry)
                candidates.append((entry, ext))
            elif name_lower.startswith(f"{stem_lower}."):
                suffix_with_tags = entry.name[len(video_path.stem) :]
                seen.add(entry)
                candidates.append((entry, suffix_with_tags))
    return candidates


class TvImportStrategy:
    """Read-only TV Series file classifier & naming token builder (`ImportStrategy`)."""

    media_type: MediaType = "tv"

    def classify_file(
        self,
        path: Path,
        *,
        size_bytes: int,
        allowed_extensions: Sequence[str],
        ignore_samples: bool = True,
    ) -> FileClassification:
        ext = path.suffix.lower()
        allowed = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed_extensions}

        if ext in SUSPICIOUS_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="suspicious",
                reason=f"Suspicious executable extension '{ext}' rejected",
                size_bytes=size_bytes,
            )
        if ext in ARCHIVE_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="archive",
                reason=f"Unpacked archive '{ext}' requires extraction before import",
                size_bytes=size_bytes,
            )
        if ext in JUNK_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason=f"Non-media metadata/sidecar/clutter '{ext}' ignored (Principle II)",
                size_bytes=size_bytes,
            )
        if ext in DEFAULT_SUBTITLE_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason="Companion subtitle handled alongside episode video import",
                size_bytes=size_bytes,
            )
        if ext not in allowed:
            return FileClassification(
                source_path=str(path),
                kind="unsupported",
                reason=f"Extension '{ext}' not in allowed TV video extensions",
                size_bytes=size_bytes,
            )
        if ignore_samples and is_sample_or_extra(path, size_bytes=size_bytes):
            return FileClassification(
                source_path=str(path),
                kind="sample",
                reason="Sample or bonus extra video excluded",
                size_bytes=size_bytes,
            )
        return FileClassification(
            source_path=str(path),
            kind="media",
            reason="Valid TV episode video file",
            size_bytes=size_bytes,
        )

    def build_naming_tokens(
        self,
        *,
        parsed: ParsedReleaseInfo,
        title: str,
        year: int | None = None,
        custom_formats: Sequence[str] = (),
        extra_tokens: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        tokens: dict[str, Any] = {
            "Series Title": title,
            "Series Year": year if year is not None else "",
            "Quality Title": parsed.quality_title,
            "Quality Full": parsed.quality_title,
            "Release Group": parsed.release_group or "",
            "Custom Formats": " ".join(custom_formats),
        }
        if extra_tokens:
            tokens.update(extra_tokens)
        return tokens
