"""Two-step strictly read-only TV Library Import Scanner (`FR-010`, `US4`).

Walks top-level series directories under a TV Root Folder without mutating disk or database,
excludes samples/extras/`.nfo`/artwork, discovers episode video files across Standard, Daily,
Anime (absolute numbering), and `Season 00`/`Specials` subdirectories, infers series title,
year, and series type, and probes video metadata read-only via `TvVideoMediaInfoProber`.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path

from media_harvester.media.tv.mediainfo import TvVideoMediaInfoProber
from media_harvester.media.tv.parser import TvMediaParser
from media_harvester.media.tv.schemas import SeriesType, TvScannedEpisodePreview
from media_harvester.media.tv.strategy import TV_VIDEO_EXTENSIONS, is_sample_or_extra

_FOLDER_YEAR_RE = re.compile(r"^(?P<title>.+?)\s*[\(\[](?P<year>(?:19|20)\d{2})[\)\]]\s*$")
_SEASON_DIR_RE = re.compile(r"^(?:season[\s._-]*(\d{1,2})|s(\d{1,2}))$", re.IGNORECASE)
_SPECIALS_DIR_RE = re.compile(r"^(?:specials?|season[\s._-]*0+|s00)$", re.IGNORECASE)


@dataclass(slots=True)
class RawScannedSeriesFolder:
    folder_path: str
    inferred_title: str
    inferred_year: int | None
    inferred_series_type: SeriesType
    season_numbers_found: list[int]
    episodes: list[TvScannedEpisodePreview]
    warnings: list[str]


def _infer_title_and_year(folder_name: str) -> tuple[str, int | None]:
    m = _FOLDER_YEAR_RE.match(folder_name.strip())
    if m:
        return m.group("title").strip(), int(m.group("year"))
    return folder_name.strip(), None


def _season_from_dir_name(name: str) -> int | None:
    if _SPECIALS_DIR_RE.match(name.strip()):
        return 0
    m = _SEASON_DIR_RE.match(name.strip())
    if m:
        num = m.group(1) or m.group(2)
        if num is not None:
            return int(num)
    return None


def _walk_series_video_files(series_dir: Path) -> list[tuple[Path, int | None]]:
    """Return `(video_file_path, parent_dir_season_hint)` for all non-sample video files."""
    found: list[tuple[Path, int | None]] = []
    for path in sorted(series_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in TV_VIDEO_EXTENSIONS:
            continue
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = 0
        if is_sample_or_extra(path, size_bytes=size_bytes):
            continue

        rel_parents = path.relative_to(series_dir).parts[:-1]
        season_hint: int | None = None
        for part in rel_parents:
            hint = _season_from_dir_name(part)
            if hint is not None:
                season_hint = hint
                break
        found.append((path, season_hint))
    return found


class TvLibraryScanner:
    """Strictly read-only scanner for discovering existing TV & Anime series folders."""

    def __init__(
        self,
        *,
        parser: TvMediaParser | None = None,
        prober: TvVideoMediaInfoProber | None = None,
    ) -> None:
        self._parser = parser or TvMediaParser()
        self._prober = prober or TvVideoMediaInfoProber()

    async def scan_root_folder(self, root_path: Path) -> list[RawScannedSeriesFolder]:
        if not await asyncio.to_thread(root_path.is_dir):
            return []

        top_dirs = await asyncio.to_thread(
            lambda: sorted(
                d for d in root_path.iterdir() if d.is_dir() and not d.name.startswith(".")
            )
        )

        scanned: list[RawScannedSeriesFolder] = []
        for series_dir in top_dirs:
            video_entries = await asyncio.to_thread(_walk_series_video_files, series_dir)
            if not video_entries:
                continue

            inferred_title, inferred_year = _infer_title_and_year(series_dir.name)
            episodes: list[TvScannedEpisodePreview] = []
            seasons_found: set[int] = set()
            kind_counts: dict[str, int] = {"standard": 0, "daily": 0, "anime": 0}
            warnings: list[str] = []

            for video_path, season_hint in video_entries:
                parsed = self._parser.parse_release(video_path.name)
                extra = parsed.extra_tokens
                n_kind = str(extra.get("numbering_kind") or "unknown")
                if n_kind in kind_counts:
                    kind_counts[n_kind] += 1

                s_num = extra.get("season_number")
                if s_num is None and season_hint is not None:
                    s_num = season_hint
                ep_nums = [
                    int(x) for x in (extra.get("episode_numbers") or []) if isinstance(x, int)
                ]
                abs_nums = [
                    int(x)
                    for x in (extra.get("absolute_episode_numbers") or [])
                    if isinstance(x, int)
                ]
                air_date = str(extra.get("air_date")) if extra.get("air_date") else None

                if isinstance(s_num, int):
                    seasons_found.add(s_num)

                try:
                    size_bytes = (await asyncio.to_thread(video_path.stat)).st_size
                except OSError:
                    size_bytes = 0
                media_info = await self._prober.probe(video_path)
                episodes.append(
                    TvScannedEpisodePreview(
                        file_path=str(video_path),
                        season_number=int(s_num) if isinstance(s_num, int) else None,
                        episode_numbers=ep_nums,
                        absolute_episode_numbers=abs_nums,
                        air_date=air_date,
                        quality_id=parsed.quality_id,
                        quality_title=parsed.quality_title,
                        size_bytes=size_bytes,
                        media_info=media_info,
                    )
                )

            inferred_type: SeriesType = "standard"
            if (
                kind_counts["daily"] > kind_counts["standard"]
                and kind_counts["daily"] >= kind_counts["anime"]
            ):
                inferred_type = "daily"
            elif kind_counts["anime"] > 0 and kind_counts["anime"] >= kind_counts["standard"]:
                inferred_type = "anime"

            unparsed_count = sum(
                1
                for ep in episodes
                if not ep.episode_numbers and not ep.absolute_episode_numbers and not ep.air_date
            )
            if unparsed_count:
                warnings.append(f"{unparsed_count} video file(s) could not be mapped automatically")

            scanned.append(
                RawScannedSeriesFolder(
                    folder_path=str(series_dir),
                    inferred_title=inferred_title,
                    inferred_year=inferred_year,
                    inferred_series_type=inferred_type,
                    season_numbers_found=sorted(seasons_found),
                    episodes=episodes,
                    warnings=warnings,
                )
            )

        return scanned
