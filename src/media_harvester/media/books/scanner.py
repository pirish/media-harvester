"""Two-Step Strictly Read-Only Books Library Import Scanner (`FR-010`, `SC-006`).

Step 1 (`discover_book_files_readonly`):
- Recursively discovers `.epub`, `.kepub`, `.azw3`, `.mobi`, `.pdf`, `.cbz`, `.cbr`, `.djvu`, `.fb2`
  files (intentionally skipping `.txt`/`.rtf` to prevent stray README/license false positives).
- Probes every file strictly read-only in `asyncio.to_thread()`.
- Extracts fallback Author / Series / Title / Year hints from folder & filename structure when
  embedded metadata is absent.
- NEVER writes or modifies any file on disk and NEVER writes to the database.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path

from media_harvester.media.books.ebook_probe import EbookProbeResult, probe_ebook_file_sync

SCAN_BOOK_EXTENSIONS: frozenset[str] = frozenset(
    {".epub", ".kepub", ".azw3", ".mobi", ".pdf", ".cbz", ".cbr", ".djvu", ".fb2"}
)

_YEAR_PAREN_RE = re.compile(r"\((\d{4})\)")
_SERIES_PREFIX_RE = re.compile(r"^(?:#?\s*)?(\d+(?:\.\d+)?)\s*[-._]\s*(.+)$")


@dataclass(slots=True)
class DiscoveredBookFile:
    source_path: Path
    relative_path: str
    probe: EbookProbeResult
    inferred_author: str | None
    inferred_title: str | None
    inferred_series: str | None
    inferred_series_position: str | None
    inferred_year: int | None


def _infer_hints_from_path(
    root: Path, file_path: Path
) -> tuple[str | None, str | None, str | None, str | None, int | None]:
    rel = file_path.relative_to(root)
    parts = list(rel.parts)
    stem = file_path.stem
    if file_path.name.lower().endswith(".kepub.epub"):
        stem = file_path.name[: -len(".kepub.epub")]

    year: int | None = None
    ym = _YEAR_PAREN_RE.search(stem)
    if ym:
        yr = int(ym.group(1))
        if 1850 <= yr <= 2100:
            year = yr
    clean_stem = _YEAR_PAREN_RE.sub("", stem).strip(" -._")

    inferred_author: str | None = None
    inferred_title: str | None = None
    inferred_series: str | None = None
    inferred_pos: str | None = None

    # Pattern: "Book Title - Author Name" or "Author Name - Book Title"
    if " - " in clean_stem:
        left, right = [p.strip() for p in clean_stem.split(" - ", 1)]
        m_pos = _SERIES_PREFIX_RE.match(left)
        if m_pos:
            inferred_pos = m_pos.group(1)
            inferred_title = m_pos.group(2).strip()
            inferred_author = right
        else:
            # If parent directory matches left, left is author; otherwise left is title
            parent_name = parts[0] if len(parts) >= 2 else ""
            if parent_name and parent_name.lower() == left.lower():
                inferred_author = left
                inferred_title = right
            else:
                inferred_title = left
                inferred_author = right
    else:
        m_pos = _SERIES_PREFIX_RE.match(clean_stem)
        if m_pos:
            inferred_pos = m_pos.group(1)
            inferred_title = m_pos.group(2).strip()
        else:
            inferred_title = clean_stem

    if len(parts) >= 2 and not inferred_author:
        inferred_author = parts[0].strip()
    if len(parts) >= 4:
        # Author / Series / Book Folder / file.epub
        inferred_series = parts[1].strip()
        folder_match = _SERIES_PREFIX_RE.match(parts[2].strip())
        if folder_match and not inferred_pos:
            inferred_pos = folder_match.group(1)
        if year is None:
            ym2 = _YEAR_PAREN_RE.search(parts[2])
            if ym2:
                year = int(ym2.group(1))
    elif len(parts) == 3 and year is None:
        # Author / Book Folder / file.epub
        ym2 = _YEAR_PAREN_RE.search(parts[1])
        if ym2:
            year = int(ym2.group(1))

    return (inferred_author, inferred_title, inferred_series, inferred_pos, year)


def _discover_sync(root: Path) -> list[DiscoveredBookFile]:
    if not root.exists() or not root.is_dir():
        return []
    found: list[DiscoveredBookFile] = []
    for entry in sorted(root.rglob("*")):
        if not entry.is_file():
            continue
        lower_name = entry.name.lower()
        ext = entry.suffix.lower()
        if not (ext in SCAN_BOOK_EXTENSIONS or lower_name.endswith(".kepub.epub")):
            continue
        probe = probe_ebook_file_sync(entry)
        rel_str = entry.relative_to(root).as_posix()
        inf_author, inf_title, inf_series, inf_pos, inf_year = _infer_hints_from_path(root, entry)
        found.append(
            DiscoveredBookFile(
                source_path=entry,
                relative_path=rel_str,
                probe=probe,
                inferred_author=probe.author or inf_author,
                inferred_title=probe.title or inf_title,
                inferred_series=probe.series_title or inf_series,
                inferred_series_position=probe.series_position or inf_pos,
                inferred_year=inf_year,
            )
        )
    return found


async def discover_book_files_readonly(root: Path) -> list[DiscoveredBookFile]:
    """Run Step 1 strictly read-only filesystem discovery inside `asyncio.to_thread()`."""
    return await asyncio.to_thread(_discover_sync, root)
