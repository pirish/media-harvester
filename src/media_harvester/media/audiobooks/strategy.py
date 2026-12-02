"""Audiobooks-specific read-only ImportStrategy (`FR-006`, `FR-007`, `FR-009`).

Classifies strictly valid audio extensions (`.m4b`, `.m4a`, `.mp3`, `.flac`, `.opus`,
`.aac`, `.ogg`) as `"media"`, ignoring all non-audio clutter (`.jpg`, `.nfo`, `.txt`,
`.cue`, `.opf`, `.json`, `.epub`, `.pdf`) so zero sidecars ever reach user library folders.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.importing.models import FileClassification
from media_harvester.core.importing.strategy import BaselineImportStrategy
from media_harvester.media.audiobooks.audioinfo import AUDIO_EXTENSIONS

NON_AUDIO_CLUTTER_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".nfo",
        ".txt",
        ".cue",
        ".log",
        ".m3u",
        ".m3u8",
        ".pls",
        ".sfv",
        ".md5",
        ".opf",
        ".json",
        ".xml",
        ".epub",
        ".pdf",
        ".mobi",
        ".azw3",
        ".cbz",
        ".cbr",
        ".html",
        ".htm",
    }
)


class AudiobooksImportStrategy(BaselineImportStrategy):
    """Read-only Audiobooks file classifier and FR-009 naming token builder."""

    def __init__(self) -> None:
        super().__init__(media_type="audiobooks")

    def classify_file(
        self,
        path: Path,
        *,
        size_bytes: int,
        allowed_extensions: Sequence[str],
        ignore_samples: bool = True,
    ) -> FileClassification:
        ext = path.suffix.lower()
        if ext in NON_AUDIO_CLUTTER_EXTENSIONS:
            return FileClassification(
                source_path=path,
                kind="junk",
                reason=f"Ignored non-audio sidecar/clutter file '{path.name}' (Principle II).",
                size_bytes=size_bytes,
            )
        effective_allowed = [
            e.lower() if e.startswith(".") else f".{e.lower()}"
            for e in (allowed_extensions or AUDIO_EXTENSIONS)
        ]
        # Never treat small chapters/intros in an audiobook as video "samples"
        return super().classify_file(
            path,
            size_bytes=size_bytes,
            allowed_extensions=effective_allowed,
            ignore_samples=False,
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
        tokens = super().build_naming_tokens(
            parsed=parsed,
            title=title,
            year=year,
            custom_formats=custom_formats,
            extra_tokens=extra_tokens,
        )
        eff_year = year if year is not None else parsed.year
        extra = dict(parsed.extra_tokens)
        if extra_tokens:
            extra.update(extra_tokens)

        author_name = str(
            extra.get("Author Name") or extra.get("Author") or extra.get("author_name") or ""
        ).strip()
        series_name = str(extra.get("Series") or extra.get("series_name") or "").strip()
        series_pos = str(
            extra.get("Series Position")
            or extra.get("SeriesPosition")
            or extra.get("series_position")
            or ""
        ).strip()
        narrator = str(extra.get("Narrator") or extra.get("narrator") or "").strip()
        asin = str(extra.get("ASIN") or extra.get("asin") or "").strip()
        fmt = str(extra.get("Format") or parsed.codec or "M4B").strip().upper()
        part_num = extra.get("PartNumber")

        tokens.update(
            {
                "Author Name": author_name,
                "Author": author_name,
                "Book Title": title.strip(),
                "Title": title.strip(),
                "Series": series_name,
                "Series Position": series_pos,
                "SeriesPosition": series_pos,
                "Release Year": eff_year if eff_year is not None else "",
                "Year": eff_year if eff_year is not None else "",
                "Narrator": narrator,
                "ASIN": asin,
                "Format": fmt,
                "PartNumber": part_num if part_num is not None else "",
            }
        )
        return tokens
