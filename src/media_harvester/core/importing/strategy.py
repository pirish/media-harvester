"""Pluggable ImportStrategy protocol & baseline file classifier/token builder (FR-003)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.importing.models import FileClassification

SUSPICIOUS_EXTENSIONS: frozenset[str] = frozenset(
    {".exe", ".bat", ".cmd", ".sh", ".lnk", ".scr", ".msi", ".vbs", ".ps1", ".dll", ".com"}
)
ARCHIVE_EXTENSIONS: frozenset[str] = frozenset(
    {".rar", ".r00", ".r01", ".zip", ".7z", ".tar", ".gz", ".bz2", ".xz"}
)
JUNK_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".nfo",
        ".txt",
        ".sfv",
        ".srr",
        ".srs",
        ".nzb",
        ".torrent",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".url",
        ".md5",
        ".sha1",
    }
)
_SAMPLE_NAME_RE = re.compile(r"(?:^|[\s._\-/])sample(?:$|[\s._\-/])", re.IGNORECASE)
_SAMPLE_VIDEO_MAX_BYTES = 150 * 1024 * 1024  # 150 MB heuristic for video samples


@runtime_checkable
class ImportStrategy(Protocol):
    """Domain-specific read-only file classifier & naming token builder hook (006-010)."""

    media_type: MediaType

    def classify_file(
        self,
        path: Path,
        *,
        size_bytes: int,
        allowed_extensions: Sequence[str],
        ignore_samples: bool = True,
    ) -> FileClassification:
        """Classify a local file read-only without mutating bytes or writing sidecars."""
        ...

    def build_naming_tokens(
        self,
        *,
        parsed: ParsedReleaseInfo,
        title: str,
        year: int | None = None,
        custom_formats: Sequence[str] = (),
        extra_tokens: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Build the flat token dictionary consumed by NamingTemplateEngine."""
        ...


class BaselineImportStrategy:
    """Read-only baseline import strategy enforcing Constitution Principle II."""

    def __init__(self, media_type: MediaType) -> None:
        self.media_type: MediaType = media_type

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
                source_path=path,
                kind="suspicious",
                reason=f"Rejected suspicious executable/script file '{path.name}'.",
                size_bytes=size_bytes,
            )

        if ext in ARCHIVE_EXTENSIONS:
            return FileClassification(
                source_path=path,
                kind="archive",
                reason=f"Packed archive detected ('{path.name}'); unpack before importing.",
                size_bytes=size_bytes,
            )

        if ext in JUNK_EXTENSIONS:
            return FileClassification(
                source_path=path,
                kind="junk",
                reason=f"Ignored non-media extra '{path.name}'.",
                size_bytes=size_bytes,
            )

        if ext not in allowed:
            return FileClassification(
                source_path=path,
                kind="unsupported",
                reason=f"Extension '{ext or '(none)'}' is not allowed for {self.media_type}.",
                size_bytes=size_bytes,
            )

        if ignore_samples:
            parts_lower = [p.lower() for p in path.parts]
            in_sample_dir = any(p in ("sample", "samples", "extras") for p in parts_lower[:-1])
            stem_is_sample = bool(_SAMPLE_NAME_RE.search(path.stem))
            is_small_video = (
                self.media_type in ("movies", "tv") and size_bytes <= _SAMPLE_VIDEO_MAX_BYTES
            )
            if in_sample_dir or (stem_is_sample and (is_small_video or size_bytes < 20_000_000)):
                return FileClassification(
                    source_path=path,
                    kind="sample",
                    reason=f"Ignored sample clip '{path.name}'.",
                    size_bytes=size_bytes,
                )

        return FileClassification(
            source_path=path,
            kind="media",
            reason=None,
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
        eff_year = year if year is not None else parsed.year
        cf_joined = " ".join(c for c in custom_formats if c.strip())
        tokens: dict[str, Any] = {
            "Title": title.strip(),
            "Movie Title": title.strip(),
            "Series Title": title.strip(),
            "Original Title": parsed.raw_title,
            "Year": eff_year if eff_year is not None else "",
            "Quality Title": parsed.quality_title,
            "Quality Full": (
                f"{parsed.quality_title} Proper"
                if parsed.is_proper
                else (
                    f"{parsed.quality_title} Repack" if parsed.is_repack else parsed.quality_title
                )
            ),
            "Edition Tags": parsed.edition or "",
            "Release Group": parsed.release_group or "",
            "Custom Formats": cf_joined,
            "Codec": parsed.codec or "",
            "Source": parsed.source or "",
            "Resolution": parsed.resolution or "",
            "Author": "Unknown Author",
            "Artist": "Unknown Artist",
            "Album": title.strip(),
            "Season": parsed.extra_tokens.get("Season", 1),
            "Episode": parsed.extra_tokens.get("Episode", 1),
            "Track": parsed.extra_tokens.get("Track", 1),
        }
        if extra_tokens:
            for k, v in extra_tokens.items():
                if v is not None:
                    tokens[str(k)] = v
        return tokens
