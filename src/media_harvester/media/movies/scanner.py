"""Two-step read-only Movies Library Import Scanner (`FR-009`, Clarification Q4, `SC-004`)."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Literal

from media_harvester.core.plugins.contracts import MetadataSearchResult
from media_harvester.media.movies.mediainfo import VideoMediaInfoProber
from media_harvester.media.movies.parser import MoviesMediaParser
from media_harvester.media.movies.schemas import LibraryImportCandidate, VideoMediaInfo
from media_harvester.media.movies.strategy import MoviesImportStrategy

_NORM_RE = re.compile(r"[^a-z0-9]+")


def normalize_match_title(value: str) -> str:
    return _NORM_RE.sub(" ", value.lower()).strip()


def _walk_directory_sync(root: Path) -> list[tuple[Path, int]]:
    if not root.exists() or not root.is_dir():
        return []
    out: list[tuple[Path, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root):
        for fname in sorted(filenames):
            fpath = Path(dirpath) / fname
            try:
                if fpath.is_file():
                    out.append((fpath, fpath.stat().st_size))
            except OSError:
                continue
    out.sort(key=lambda item: str(item[0]))
    return out


LookupFn = Callable[[str], Awaitable[list[MetadataSearchResult]]]


class MoviesLibraryScanner:
    """Strictly read-only scanner for existing Movies folders (zero DB/disk mutations)."""

    def __init__(
        self,
        *,
        parser: MoviesMediaParser,
        strategy: MoviesImportStrategy,
        prober: VideoMediaInfoProber,
    ) -> None:
        self._parser = parser
        self._strategy = strategy
        self._prober = prober

    async def scan(
        self,
        root_path: Path,
        *,
        allowed_extensions: Sequence[str],
        existing_tmdb_ids: set[int],
        existing_file_paths: set[str],
        lookup_fn: LookupFn | None = None,
    ) -> tuple[list[LibraryImportCandidate], int]:
        files = await asyncio.to_thread(_walk_directory_sync, root_path)
        candidates: list[LibraryImportCandidate] = []
        ignored_count = 0

        for fpath, fsize in files:
            cls = self._strategy.classify_file(
                fpath,
                size_bytes=fsize,
                allowed_extensions=allowed_extensions,
                ignore_samples=True,
            )
            if cls.kind != "media":
                ignored_count += 1
                continue

            try:
                rel_path = str(fpath.relative_to(root_path)).replace("\\", "/")
            except ValueError:
                rel_path = fpath.name

            folder_name = fpath.parent.name if fpath.parent != root_path else ""
            # Parse filename first; if folder carries richer title/year/ID, blend cleanly
            parsed_file = self._parser.parse_release(fpath.name)
            parsed_folder = self._parser.parse_release(folder_name) if folder_name else None

            eff_title = parsed_file.normalized_title
            eff_year = parsed_file.year
            eff_imdb = parsed_file.extra_tokens.get("imdb_id")
            eff_tmdb = parsed_file.extra_tokens.get("tmdb_id")

            if parsed_folder is not None:
                if eff_tmdb is None:
                    eff_tmdb = parsed_folder.extra_tokens.get("tmdb_id")
                if eff_imdb is None:
                    eff_imdb = parsed_folder.extra_tokens.get("imdb_id")
                if eff_year is None and parsed_folder.year is not None:
                    eff_year = parsed_folder.year
                if (
                    not eff_title
                    or len(eff_title) < 2
                    or (parsed_folder.year is not None and parsed_file.year is None)
                ):
                    eff_title = parsed_folder.normalized_title or eff_title

            media_info: VideoMediaInfo = await self._prober.probe(fpath)

            matched_tmdb_id: int | None = None
            matched_title: str | None = None
            matched_year: int | None = None
            matched_poster: str | None = None
            confidence: Literal["high", "medium", "low", "unmatched"] = "unmatched"
            warnings: list[str] = []

            if lookup_fn is not None:
                query = (
                    f"tmdb:{eff_tmdb}"
                    if eff_tmdb
                    else (
                        f"imdb:{eff_imdb}"
                        if eff_imdb
                        else (f"{eff_title} ({eff_year})" if eff_year else eff_title)
                    )
                )
                try:
                    results = await lookup_fn(query)
                    if not results and eff_year and eff_title and not (eff_tmdb or eff_imdb):
                        # Retry without year for ±1 year festival tolerance
                        results = await lookup_fn(eff_title)
                    best, conf = self._pick_best_match(
                        results,
                        expected_title=eff_title,
                        expected_year=eff_year,
                        expected_tmdb=eff_tmdb,
                        expected_imdb=eff_imdb,
                    )
                    if best is not None:
                        matched_tmdb_id = int(best.external_id)
                        matched_title = best.title
                        matched_year = best.year
                        matched_poster = str(best.extra.get("poster_url") or "") or None
                        confidence = conf
                except Exception as exc:
                    warnings.append(f"TMDB lookup failed: {exc}")
            else:
                warnings.append("TMDB metadata provider not configured; select TMDB ID manually.")

            already_in_lib = (str(fpath) in existing_file_paths) or (
                matched_tmdb_id is not None and matched_tmdb_id in existing_tmdb_ids
            )
            if already_in_lib:
                warnings.append("Already tracked in Movies library.")
            if confidence in ("low", "unmatched"):
                warnings.append("Review or override TMDB match before importing.")

            candidates.append(
                LibraryImportCandidate(
                    file_path=str(fpath),
                    relative_path=rel_path,
                    folder_name=folder_name,
                    size_bytes=fsize,
                    parsed_title=eff_title,
                    parsed_year=eff_year,
                    parsed_quality_id=parsed_file.quality_id,
                    parsed_quality_title=parsed_file.quality_title,
                    parsed_edition=parsed_file.edition,
                    parsed_release_group=parsed_file.release_group,
                    matched_tmdb_id=matched_tmdb_id,
                    matched_title=matched_title,
                    matched_year=matched_year,
                    matched_poster_url=matched_poster,
                    confidence=confidence,
                    already_in_library=already_in_lib,
                    media_info=media_info,
                    warnings=warnings,
                )
            )

        return candidates, ignored_count

    def _pick_best_match(
        self,
        results: Sequence[MetadataSearchResult],
        *,
        expected_title: str,
        expected_year: int | None,
        expected_tmdb: int | None,
        expected_imdb: str | None,
    ) -> tuple[MetadataSearchResult | None, Literal["high", "medium", "low", "unmatched"]]:
        if not results:
            return None, "unmatched"
        if expected_tmdb or expected_imdb:
            return results[0], "high"

        norm_exp = normalize_match_title(expected_title)
        best: MetadataSearchResult | None = None
        best_score = -1
        best_conf: Literal["high", "medium", "low", "unmatched"] = "unmatched"

        for res in results:
            titles_to_check = [res.title]
            orig = res.extra.get("original_title")
            if isinstance(orig, str) and orig:
                titles_to_check.append(orig)
            alts = res.extra.get("alternate_titles")
            if isinstance(alts, list):
                titles_to_check.extend(str(a) for a in alts if a)

            norm_titles = [normalize_match_title(t) for t in titles_to_check if t]
            exact_title = norm_exp in norm_titles
            partial_title = any(
                norm_exp and nt and (norm_exp in nt or nt in norm_exp) for nt in norm_titles
            )

            year_diff: int | None = None
            if expected_year is not None and res.year is not None:
                year_diff = abs(expected_year - res.year)

            score = 0
            conf: Literal["high", "medium", "low", "unmatched"] = "low"
            if exact_title and (year_diff is None or year_diff <= 1):
                score = 100 - (year_diff or 0) * 5
                conf = "high"
            elif exact_title:
                score = 70
                conf = "medium"
            elif partial_title and (year_diff is None or year_diff <= 1):
                score = 65 - (year_diff or 0) * 5
                conf = "medium"
            elif partial_title:
                score = 35
                conf = "low"
            else:
                score = 10
                conf = "low"

            if score > best_score:
                best_score = score
                best = res
                best_conf = conf

        return best, best_conf
