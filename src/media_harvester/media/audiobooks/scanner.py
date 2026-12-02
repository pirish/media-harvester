"""Two-step strictly read-only Audiobooks Library Import Scanner (`FR-011`, Clarification Q3).

Book-boundary grouping rules (Audiobookshelf-compatible):
1. Walk the Audiobooks Root Folder read-only, collecting valid audio files only
   (`.m4b`, `.m4a`, `.mp3`, `.flac`, `.opus`, `.aac`, `.ogg`).
2. Collapse sibling disc/part subdirectories (`CD01`, `Disc 1`, `Part 1`, etc.) upward
   into their common parent book folder as one multi-disc audiobook candidate.
3. If a leaf directory contains multiple distinct standalone `.m4b` files (whose stems do
   not look like sequential parts of the same book), split each `.m4b` into its own
   standalone Audiobook candidate.
4. Otherwise, treat the entire leaf directory as a single Audiobook candidate with
   natural disc+track ordering, aggregated total duration, size, bitrate, chapter info,
   and read-only embedded tag hints.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from media_harvester.media.audiobooks.audioinfo import (
    AUDIO_EXTENSIONS,
    AudioInspector,
    AudioProbeError,
    AudioSetProbe,
)
from media_harvester.media.audiobooks.ordering import (
    is_disc_or_part_directory,
    natural_sort_audio_paths,
)

_PART_STEM_RE = re.compile(
    r"(?:^|[\s._\-\(\[])(?:part|pt|disc|disk|cd|chapter|ch|track|vol(?:ume)?)\s*\d+\b",
    re.IGNORECASE,
)
_LEADING_SERIES_POS_RE = re.compile(
    r"^(?:book\s*)?(\d+(?:\.\d+)?)\s*[-\u2013._]\s*(.+)$", re.IGNORECASE
)
_YEAR_PARENS_RE = re.compile(r"\s*\((19\d{2}|20\d{2})\)\s*$")


@dataclass(slots=True)
class DiscoveredAudiobookGroup:
    scan_key: str
    folder_path: Path
    relative_folder_path: str
    ordered_files: list[Path]
    inferred_author: str | None = None
    inferred_title: str | None = None
    inferred_series: str | None = None
    inferred_series_position: str | None = None
    inferred_narrator: str | None = None
    probe: AudioSetProbe | None = None
    warnings: list[str] = field(default_factory=list)


def _strip_year(text: str) -> str:
    return _YEAR_PARENS_RE.sub("", text).strip()


def _infer_hints_from_path(
    root: Path,
    folder: Path,
    *,
    standalone_file: Path | None = None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Infer (author, series, series_position, title) from relative folder structure."""
    try:
        rel_parts = list(folder.relative_to(root).parts)
    except ValueError:
        rel_parts = [folder.name]

    if standalone_file is not None:
        raw_title = _strip_year(standalone_file.stem)
        author = rel_parts[0] if len(rel_parts) >= 1 else None
        series = rel_parts[1] if len(rel_parts) >= 2 else None
        series_pos: str | None = None
        m = _LEADING_SERIES_POS_RE.match(raw_title)
        if m:
            series_pos = m.group(1)
            raw_title = m.group(2).strip()
        return author, series, series_pos, raw_title or standalone_file.stem

    if not rel_parts:
        return None, None, None, folder.name

    author = rel_parts[0] if len(rel_parts) >= 2 else None
    series = rel_parts[1] if len(rel_parts) >= 3 else None
    raw_book = _strip_year(rel_parts[-1])
    series_pos = None
    m = _LEADING_SERIES_POS_RE.match(raw_book)
    if m:
        series_pos = m.group(1)
        raw_book = m.group(2).strip()

    # Handle `Author - Book Title` single-level directory
    if author is None and " - " in raw_book:
        parts = [p.strip() for p in raw_book.split(" - ", 1)]
        if parts[0] and parts[1]:
            author, raw_book = parts[0], parts[1]

    return author, series, series_pos, raw_book or folder.name


def _are_distinct_standalone_m4bs(files: list[Path]) -> bool:
    """Return True if a directory holds >=2 distinct `.m4b` books (not multi-part splits)."""
    if len(files) < 2:
        return False
    if not all(f.suffix.lower() == ".m4b" for f in files):
        return False
    # If stems look like `Book - Part 01.m4b`, `Book - Part 02.m4b`, treat as one multi-part book
    part_like = sum(1 for f in files if _PART_STEM_RE.search(f.stem))
    if part_like >= len(files) - 1:
        return False
    # Distinct cleaned stems -> separate standalone M4B books
    stems = {_strip_year(f.stem).casefold() for f in files}
    return len(stems) == len(files)


def discover_audiobook_groups_sync(
    root_folder: Path,
    *,
    tracked_paths: set[str] | None = None,
) -> list[DiscoveredAudiobookGroup]:
    """Walk `root_folder` strictly read-only and group audio files into Audiobook units."""
    if not root_folder.exists() or not root_folder.is_dir():
        return []

    tracked_norm = {str(Path(p).resolve()) for p in (tracked_paths or set())}
    dir_to_audio: dict[Path, list[Path]] = {}

    for dirpath, dirnames, filenames in os.walk(root_folder):
        # Skip hidden/staging directories
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not d.startswith("@"))
        cur_dir = Path(dirpath)
        audio_files: list[Path] = []
        for fname in sorted(filenames):
            if fname.startswith("."):
                continue
            fpath = cur_dir / fname
            if fpath.suffix.lower() in AUDIO_EXTENSIONS and fpath.is_file():
                try:
                    resolved = str(fpath.resolve())
                except OSError:
                    resolved = str(fpath)
                if resolved not in tracked_norm:
                    audio_files.append(fpath)
        if audio_files:
            dir_to_audio[cur_dir] = audio_files

    if not dir_to_audio:
        return []

    # Step 1: Collapse `CD01`/`Disc 1`/`Part 1` sibling subdirectories into their parent folder
    collapsed: dict[Path, list[Path]] = {}
    for folder, files in sorted(dir_to_audio.items()):
        target_folder = folder
        if folder != root_folder and is_disc_or_part_directory(folder.name):
            parent = folder.parent
            if parent != root_folder:
                target_folder = parent
        collapsed.setdefault(target_folder, []).extend(files)

    # Step 2: Emit groups, splitting side-by-side distinct standalone `.m4b` files
    groups: list[DiscoveredAudiobookGroup] = []
    for folder, raw_files in sorted(collapsed.items()):
        ordered = natural_sort_audio_paths(raw_files, root=folder)
        try:
            rel_folder = str(folder.relative_to(root_folder)).replace("\\", "/")
        except ValueError:
            rel_folder = folder.name
        if rel_folder == ".":
            rel_folder = ""

        if _are_distinct_standalone_m4bs(ordered):
            for single in ordered:
                author, series, series_pos, title = _infer_hints_from_path(
                    root_folder, folder, standalone_file=single
                )
                key_src = f"{folder.resolve()}::{single.name}"
                scan_key = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16]
                groups.append(
                    DiscoveredAudiobookGroup(
                        scan_key=scan_key,
                        folder_path=folder,
                        relative_folder_path=rel_folder,
                        ordered_files=[single],
                        inferred_author=author,
                        inferred_title=title,
                        inferred_series=series,
                        inferred_series_position=series_pos,
                    )
                )
        else:
            author, series, series_pos, title = _infer_hints_from_path(root_folder, folder)
            key_src = str(folder.resolve())
            scan_key = hashlib.sha256(key_src.encode("utf-8")).hexdigest()[:16]
            groups.append(
                DiscoveredAudiobookGroup(
                    scan_key=scan_key,
                    folder_path=folder,
                    relative_folder_path=rel_folder,
                    ordered_files=ordered,
                    inferred_author=author,
                    inferred_title=title,
                    inferred_series=series,
                    inferred_series_position=series_pos,
                )
            )

    return groups


class AudiobooksLibraryScanner:
    """Async two-step read-only Library Import Scanner for Audiobooks."""

    def __init__(self, inspector: AudioInspector | None = None) -> None:
        self._inspector = inspector or AudioInspector()

    async def scan_root_folder(
        self,
        root_folder: Path,
        *,
        tracked_paths: set[str] | None = None,
    ) -> list[DiscoveredAudiobookGroup]:
        groups = await asyncio.to_thread(
            discover_audiobook_groups_sync,
            root_folder,
            tracked_paths=tracked_paths,
        )
        for group in groups:
            try:
                probe = await self._inspector.probe_set(group.ordered_files)
                group.probe = probe
                hints = probe.tag_hints
                # Enrich missing folder hints from read-only embedded tags (never mutating files)
                if not group.inferred_author and hints.get("artist"):
                    group.inferred_author = hints["artist"]
                if not group.inferred_title and (hints.get("album") or hints.get("title")):
                    group.inferred_title = hints.get("album") or hints.get("title")
                if not group.inferred_narrator and hints.get("narrator"):
                    group.inferred_narrator = hints["narrator"]
                if not group.inferred_series and hints.get("series"):
                    group.inferred_series = hints["series"]
                if not group.inferred_series_position and hints.get("series_position"):
                    group.inferred_series_position = hints["series_position"]
            except AudioProbeError as exc:
                group.warnings.append(str(exc))
        return groups
