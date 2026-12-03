"""Books Import Strategy (`FR-008`, Constitution Principle II).

Classifies digital book & comic files strictly read-only, rejecting Audiobook audio files,
executables, packed archives, and forbidden metadata/cover sidecar files (`.opf`, `.nfo`,
`.json`, `.jpg`, `.png`, `.db`).
"""

from __future__ import annotations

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
from media_harvester.media.books.naming import FORBIDDEN_SIDECAR_EXTENSIONS

BOOKS_EBOOK_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".epub",
        ".kepub",
        ".azw3",
        ".mobi",
        ".pdf",
        ".cbz",
        ".cbr",
        ".djvu",
        ".fb2",
        ".txt",
        ".rtf",
    }
)

AUDIOBOOK_EXCLUDED_EXTENSIONS: frozenset[str] = frozenset(
    {".m4b", ".m4a", ".mp3", ".flac", ".ogg", ".opus", ".aac", ".wav", ".wma"}
)

FORMAT_TO_QUALITY_ID: dict[str, tuple[str, str]] = {
    "epub": ("epub", "EPUB"),
    "kepub": ("kepub", "KEPUB"),
    "azw3": ("azw3", "AZW3"),
    "mobi": ("mobi", "MOBI"),
    "pdf": ("pdf", "PDF"),
    "cbz": ("cbz", "CBZ"),
    "cbr": ("cbr", "CBR"),
    "fb2": ("fb2", "FB2"),
    "djvu": ("djvu", "DJVU"),
    "txt": ("txt_rtf", "TXT/RTF"),
    "rtf": ("txt_rtf", "TXT/RTF"),
}


class BooksImportStrategy:
    """Read-only Books file classifier & naming token builder (`ImportStrategy`)."""

    media_type: MediaType = "books"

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
                reason=f"Suspicious executable extension '{ext}' rejected.",
                size_bytes=size_bytes,
            )
        if ext in AUDIOBOOK_EXCLUDED_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="unsupported",
                reason=f"Audiobook audio file '{ext}' excluded from Books domain.",
                size_bytes=size_bytes,
            )
        if ext in FORBIDDEN_SIDECAR_EXTENSIONS or ext in JUNK_EXTENSIONS:
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason=f"Sidecar metadata/artwork '{ext}' excluded (Constitution Principle II).",
                size_bytes=size_bytes,
            )
        if ext in ARCHIVE_EXTENSIONS and ext not in (".cbz", ".cbr", ".epub"):
            return FileClassification(
                source_path=str(path),
                kind="archive",
                reason=f"Unpacked archive '{ext}' requires extraction before import.",
                size_bytes=size_bytes,
            )
        if ext not in allowed:
            return FileClassification(
                source_path=str(path),
                kind="unsupported",
                reason=f"Extension '{ext}' not in allowed Books extensions.",
                size_bytes=size_bytes,
            )
        if ignore_samples and path.stem.lower() in ("readme", "license", "changelog", "sample"):
            return FileClassification(
                source_path=str(path),
                kind="junk",
                reason="Non-book text/sample file excluded.",
                size_bytes=size_bytes,
            )
        return FileClassification(
            source_path=str(path),
            kind="media",
            reason="Valid Books eBook/comic file.",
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
            "Book Title": title,
            "Release Year": year if year is not None else "",
            "Format": parsed.quality_title,
            "Quality Title": parsed.quality_title,
            "Language": parsed.language.upper(),
            "Custom Formats": " ".join(custom_formats),
        }
        if extra_tokens:
            tokens.update(extra_tokens)
        return tokens
