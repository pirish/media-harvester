"""Music Import Strategy (`FR-007`, Constitution Principle II).

Classifies audio files strictly read-only, rejects samples/junk/archives/executables,
and discovers pre-existing administrator-allowlisted companion release files
(`.lrc`, `.cue`, `.log`) while NEVER allowing `.nfo` or cover artwork sidecars.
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
from media_harvester.media.music.naming import (
    DEFAULT_COMPANION_EXTENSIONS,
    FORBIDDEN_COMPANION_EXTENSIONS,
)

MUSIC_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".wav", ".alac", ".ape", ".aiff"}
)

_SAMPLE_AUDIO_RE = re.compile(r"(?:^|[\s._\-/])sample(?:$|[\s._\-/])", re.IGNORECASE)


def find_allowlisted_companion_files(
    source_root: Path,
    *,
    allowed_extensions: Sequence[str] = DEFAULT_COMPANION_EXTENSIONS,
) -> list[Path]:
    """Return pre-existing allowlisted companion files (`.lrc`, `.cue`, `.log`) under `source_root`.

    Strictly filters out any forbidden sidecar metadata or image extensions (`.nfo`, `.jpg`, etc.).
    """
    exts = {
        (e.lower() if e.startswith(".") else f".{e.lower()}")
        for e in allowed_extensions
        if (e.lower() if e.startswith(".") else f".{e.lower()}")
        not in FORBIDDEN_COMPANION_EXTENSIONS
    }
    if not exts or not source_root.exists():
        return []

    found: list[Path] = []
    if source_root.is_file():
        return []
    for entry in sorted(source_root.rglob("*")):
        if not entry.is_file():
            continue
        if entry.suffix.lower() in exts:
            found.append(entry)
    return found


class MusicImportStrategy:
    """Read-only Music audio file classifier & naming token builder (`ImportStrategy`)."""

    media_type: MediaType = "music"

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
        if ext in JUNK_EXTENSIONS or ext in FORBIDDEN_COMPANION_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason=f"Non-audio sidecar/metadata/artwork '{ext}' excluded (Principle II)",
                size_bytes=size_bytes,
            )
        if ext in DEFAULT_COMPANION_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason="Optional companion release file handled separately if allowlisted",
                size_bytes=size_bytes,
            )
        if ext not in allowed:
            return FileClassification(
                source_path=str(path),
                kind="unsupported",
                reason=f"Extension '{ext}' not in allowed Music audio extensions",
                size_bytes=size_bytes,
            )
        if ignore_samples and _SAMPLE_AUDIO_RE.search(path.stem):
            return FileClassification(
                source_path=str(path),
                kind="sample",
                reason="Sample audio clip excluded",
                size_bytes=size_bytes,
            )
        return FileClassification(
            source_path=str(path),
            kind="media",
            reason="Valid Music audio track file",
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
            "Album Title": title,
            "Release Year": year if year is not None else "",
            "Quality Title": parsed.quality_title,
            "Quality Full": parsed.quality_title,
            "Release Group": parsed.release_group or "",
            "Custom Formats": " ".join(custom_formats),
        }
        if extra_tokens:
            tokens.update(extra_tokens)
        return tokens
