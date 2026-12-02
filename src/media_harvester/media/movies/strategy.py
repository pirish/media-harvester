"""Movies-specific read-only ImportStrategy (`FR-005`, `FR-008`, Constitution Principle II)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.importing.models import FileClassification
from media_harvester.core.importing.strategy import BaselineImportStrategy

MOVIES_EXTRA_DIRS: frozenset[str] = frozenset(
    {
        "sample",
        "samples",
        "extras",
        "featurettes",
        "trailers",
        "deleted scenes",
        "behind the scenes",
        "interviews",
        "shorts",
        "scenes",
        "other",
        "bonus",
    }
)

_TRAILER_OR_EXTRA_RE = re.compile(
    r"(?:^|[\s._-])(?:sample|trailer|featurette|behind[\s._-]*the[\s._-]*scenes|deleted[\s._-]*scenes)(?:$|[\s._-])",
    re.IGNORECASE,
)

_SUBTITLE_LANG_TAG_RE = re.compile(
    r"(?:\.(?P<lang>[a-z]{2,3}(?:-[a-z]{2,4})?|english|french|spanish|german|italian|japanese|korean|portuguese|chinese|dutch|russian|polish|swedish|norwegian|danish|finnish|arabic|hindi))?"
    r"(?:\.(?P<mod>forced|sdh|hi|cc|default))?$",
    re.IGNORECASE,
)

_CLEAN_TITLE_RE = re.compile(r"[^A-Za-z0-9\s]+")


def clean_movie_title(title: str) -> str:
    """Produce Movies `{Movie CleanTitle}` token (alphanumeric + single spaces)."""
    cleaned = title.replace("&", " and ")
    cleaned = _CLEAN_TITLE_RE.sub(" ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_subtitle_suffix_tag(sub_path: Path, video_stem: str) -> str:
    """Preserve language & modifier tags (e.g. `.en.srt`, `.en.forced.srt`, `.es.sdh.ass`)."""
    ext = sub_path.suffix.lower()
    sub_stem = sub_path.stem

    # If subtitle shares video stem prefix, keep exact remainder (e.g. `.en.forced`)
    if sub_stem.lower().startswith(video_stem.lower()):
        remainder = sub_stem[len(video_stem) :].strip()
        if remainder.startswith("."):
            return f"{remainder.lower()}{ext}"
        if remainder:
            norm = re.sub(r"[\s_]+", ".", remainder.strip("._- ")).lower()
            return f".{norm}{ext}"
        return ext

    # Otherwise extract trailing `.lang(.mod)` from subtitle filename (e.g. `en.forced.srt`)
    m = _SUBTITLE_LANG_TAG_RE.search(sub_stem)
    parts: list[str] = []
    if m and m.group("lang"):
        parts.append(m.group("lang").lower())
    if m and m.group("mod"):
        parts.append(m.group("mod").lower())
    if parts:
        return f".{'.'.join(parts)}{ext}"

    # Fallback: check simple language word inside stem (`English.srt`, `Spanish_Forced.srt`)
    low = sub_stem.lower()
    lang_map = {
        "english": "en",
        "eng": "en",
        "french": "fr",
        "fre": "fr",
        "spanish": "es",
        "spa": "es",
        "german": "de",
        "ger": "de",
        "italian": "it",
        "ita": "it",
        "japanese": "ja",
        "jpn": "ja",
        "korean": "ko",
        "kor": "ko",
        "portuguese": "pt",
        "por": "pt",
    }
    detected_lang: str | None = None
    for word, code in lang_map.items():
        if re.search(rf"(?:^|[\s._\-\d]){word}(?:$|[\s._\-\d])", low):
            detected_lang = code
            break
    mod_parts: list[str] = []
    if detected_lang:
        mod_parts.append(detected_lang)
    for mod in ("forced", "sdh", "cc"):
        if re.search(rf"(?:^|[\s._-]){mod}(?:$|[\s._-])", low):
            mod_parts.append(mod)
    if mod_parts:
        return f".{'.'.join(mod_parts)}{ext}"
    return ext


def find_companion_subtitles(
    source_root: Path,
    video_file: Path,
    allowed_subtitle_extensions: Sequence[str],
) -> list[tuple[Path, str]]:
    """Discover companion external subtitles inside a movie download/folder (read-only)."""
    exts = {
        e.lower() if e.startswith(".") else f".{e.lower()}"
        for e in allowed_subtitle_extensions
        if e.strip()
    }
    if not exts:
        return []

    search_dir = source_root if source_root.is_dir() else video_file.parent
    if not search_dir.exists() or not search_dir.is_dir():
        return []

    found: list[tuple[Path, str]] = []
    seen_tags: dict[str, int] = {}
    for candidate in sorted(search_dir.rglob("*")):
        if not candidate.is_file():
            continue
        if candidate.suffix.lower() not in exts:
            continue
        # Skip subtitles inside bonus/extra subdirectories
        rel_parts = [p.lower() for p in candidate.relative_to(search_dir).parts[:-1]]
        if any(p in MOVIES_EXTRA_DIRS for p in rel_parts):
            continue
        tag = extract_subtitle_suffix_tag(candidate, video_file.stem)
        # Disambiguate colliding tags (e.g., two `.en.srt` files -> `.en.srt`, `.en.2.srt`)
        count = seen_tags.get(tag, 0) + 1
        seen_tags[tag] = count
        if count > 1:
            ext = candidate.suffix.lower()
            stem_tag = tag[: -len(ext)] if tag.endswith(ext) else tag
            tag = f"{stem_tag}.{count}{ext}"
        found.append((candidate, tag))
    return found


class MoviesImportStrategy(BaselineImportStrategy):
    """Read-only Movies file classifier & FR-005 naming token builder."""

    def __init__(self) -> None:
        super().__init__(media_type="movies")

    def classify_file(
        self,
        path: Path,
        *,
        size_bytes: int,
        allowed_extensions: Sequence[str],
        ignore_samples: bool = True,
    ) -> FileClassification:
        if ignore_samples:
            parts_lower = [p.lower() for p in path.parts[:-1]]
            if any(p in MOVIES_EXTRA_DIRS for p in parts_lower):
                return FileClassification(
                    source_path=path,
                    kind="sample",
                    reason=f"Ignored Movies extra/bonus directory file '{path.name}'.",
                    size_bytes=size_bytes,
                )
            if _TRAILER_OR_EXTRA_RE.search(path.stem):
                return FileClassification(
                    source_path=path,
                    kind="sample",
                    reason=f"Ignored Movies sample/trailer clip '{path.name}'.",
                    size_bytes=size_bytes,
                )
        return super().classify_file(
            path,
            size_bytes=size_bytes,
            allowed_extensions=allowed_extensions,
            ignore_samples=ignore_samples,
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

        probed_vcodec = str(extra.get("MediaInfo VideoCodec") or parsed.codec or "").strip()
        probed_acodec = str(
            extra.get("MediaInfo AudioCodec") or extra.get("audio_codec") or ""
        ).strip()
        probed_ach = str(
            extra.get("MediaInfo AudioChannels") or extra.get("audio_channels") or ""
        ).strip()
        raw_dr = str(
            extra.get("MediaInfo VideoDynamicRange") or extra.get("dynamic_range") or ""
        ).strip()
        # Plain SDR collapses cleanly so `{ [MediaInfo VideoDynamicRange]}` stays empty on SDR films
        dr_token = "" if raw_dr.upper() in ("", "SDR") else raw_dr

        imdb_id = str(extra.get("ImdbId") or extra.get("imdb_id") or "").strip()
        tmdb_id = str(extra.get("TmdbId") or extra.get("tmdb_id") or "").strip()

        tokens.update(
            {
                "Movie Title": title.strip(),
                "Movie CleanTitle": clean_movie_title(title),
                "Release Year": eff_year if eff_year is not None else "",
                "MediaInfo VideoCodec": probed_vcodec,
                "MediaInfo AudioCodec": probed_acodec,
                "MediaInfo AudioChannels": probed_ach,
                "MediaInfo VideoDynamicRange": dr_token,
                "ImdbId": imdb_id,
                "TmdbId": tmdb_id,
            }
        )
        return tokens
