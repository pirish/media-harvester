"""Music Naming Engine (`FR-008`, Clarification Q4) & Companion Release-File Allowlist (`FR-007`).

Supports 5 dedicated Music templates:
- Artist Folder: `{Artist Name}`
- Album Folder: `{Album Title} ({Release Year})`
- Standard Track: `{Track:00} - {Track Title}`
- Multi-Disc Track: `Disc {Medium:00}/{Track:00} - {Track Title}`
- Various Artists Track: `{Track:00} - {Track Artist} - {Track Title}`

Template precedence (Clarification Q4):
1. Single-disc non-VA (`medium_count == 1`, not VA) -> `standard_track_format`
2. Multi-disc non-VA (`medium_count > 1`, not VA) -> `multi_disc_track_format`
3. Single-disc VA (`medium_count == 1`, VA) -> `various_artists_track_format`
4. Multi-disc VA (`medium_count > 1`, VA) -> disc separation from `multi_disc_track_format`
   combined with `various_artists_track_format` so multi-disc compilations never collide.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from media_harvester.core.importing.models import ColonReplacementMode
from media_harvester.core.importing.naming import render_template_string, sanitize_segment

DEFAULT_ARTIST_FOLDER_FORMAT = "{Artist Name}"
DEFAULT_ALBUM_FOLDER_FORMAT = "{Album Title} ({Release Year})"
DEFAULT_STANDARD_TRACK_FORMAT = "{Track:00} - {Track Title}"
DEFAULT_MULTI_DISC_TRACK_FORMAT = "Disc {Medium:00}/{Track:00} - {Track Title}"
DEFAULT_VARIOUS_ARTISTS_TRACK_FORMAT = "{Track:00} - {Track Artist} - {Track Title}"
DEFAULT_COMPANION_EXTENSIONS: tuple[str, ...] = (".lrc", ".cue", ".log")

# Strictly forbidden extensions (Constitution Principle II & executable safety)
FORBIDDEN_COMPANION_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".nfo",
        ".opf",
        ".json",
        ".xml",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".gif",
        ".bmp",
        ".tiff",
        ".exe",
        ".bat",
        ".cmd",
        ".sh",
        ".ps1",
        ".dll",
        ".so",
        ".msi",
        ".scr",
        ".vbs",
        ".js",
        ".com",
    }
)

_CLEAN_NON_WORD_RE = re.compile(r"[^\w\s-]", re.UNICODE)
_MULTI_SPACE_RE = re.compile(r"\s+")


def clean_music_name(value: str) -> str:
    """Produce a filesystem-clean title/artist string (`Artist Clean Name`)."""
    cleaned = _CLEAN_NON_WORD_RE.sub(" ", value or "")
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip(" .-_")
    return cleaned or "Unknown"


def validate_companion_extensions(extensions: Sequence[str]) -> list[str]:
    """Validate and normalize allowlisted pre-existing companion release extensions."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in extensions:
        item = raw.strip().lower()
        if not item:
            continue
        if not item.startswith("."):
            item = f".{item}"
        if not re.fullmatch(r"\.[a-z0-9]{1,10}", item):
            raise ValueError(f"Invalid companion file extension '{raw}'")
        if item in FORBIDDEN_COMPANION_EXTENSIONS:
            raise ValueError(
                f"Companion extension '{item}' is forbidden by Media Harvester policy "
                "(sidecar metadata, artwork exports, and executables are never allowed)"
            )
        if item not in seen:
            seen.add(item)
            normalized.append(item)
    return normalized


@dataclass(frozen=True, slots=True)
class MusicNamingConfig:
    artist_folder_format: str = DEFAULT_ARTIST_FOLDER_FORMAT
    album_folder_format: str = DEFAULT_ALBUM_FOLDER_FORMAT
    standard_track_format: str = DEFAULT_STANDARD_TRACK_FORMAT
    multi_disc_track_format: str = DEFAULT_MULTI_DISC_TRACK_FORMAT
    various_artists_track_format: str = DEFAULT_VARIOUS_ARTISTS_TRACK_FORMAT
    colon_replacement: ColonReplacementMode = "space_dash"


@dataclass(frozen=True, slots=True)
class MusicTrackNamingContext:
    artist_name: str
    album_title: str
    release_year: int | None
    album_type: str
    medium_number: int
    medium_count: int
    medium_format: str
    track_number: int
    track_title: str
    track_artist: str
    is_various_artists: bool
    extension: str
    quality_full: str = "FLAC"
    audio_codec: str = "FLAC"
    bit_depth: int | None = 16
    sample_rate_hz: int | None = 44100
    release_group: str = ""


def _build_tokens(ctx: MusicTrackNamingContext) -> dict[str, Any]:
    sample_khz = ""
    if ctx.sample_rate_hz:
        khz = ctx.sample_rate_hz / 1000.0
        sample_khz = f"{khz:.1f}kHz" if khz % 1 else f"{int(khz)}kHz"
    return {
        "Artist Name": ctx.artist_name or "Unknown Artist",
        "Artist Clean Name": clean_music_name(ctx.artist_name),
        "Album Title": ctx.album_title or "Unknown Album",
        "Album Clean Title": clean_music_name(ctx.album_title),
        "Release Year": ctx.release_year if ctx.release_year is not None else "",
        "Album Type": ctx.album_type or "Album",
        "Medium": ctx.medium_number,
        "Medium Number": ctx.medium_number,
        "Medium Format": ctx.medium_format or "Disc",
        "Track": ctx.track_number,
        "Track Number": ctx.track_number,
        "Track Title": ctx.track_title or f"Track {ctx.track_number:02d}",
        "Track Artist": ctx.track_artist or ctx.artist_name or "Unknown Artist",
        "Quality Full": ctx.quality_full or "",
        "Audio Codec": (ctx.audio_codec or "").upper(),
        "Bit Depth": f"{ctx.bit_depth}bit" if ctx.bit_depth else "",
        "Sample Rate": sample_khz,
        "Release Group": ctx.release_group or "",
    }


def _select_track_template(
    config: MusicNamingConfig,
    *,
    medium_count: int,
    is_various_artists: bool,
) -> tuple[str, str]:
    """Select active track template enforcing Clarification Q4 precedence.

    Returns `(template_name, template_string)`.
    """
    is_multi = medium_count > 1
    if is_various_artists:
        if not is_multi:
            return ("various_artists_track_format", config.various_artists_track_format)
        # Multi-disc Various Artists: combine disc separation from multi_disc_track_format
        # with the Various Artists track filename format so discs never collide.
        multi_fmt = config.multi_disc_track_format.strip()
        va_fmt = config.various_artists_track_format.strip()
        if "/" in multi_fmt:
            disc_prefix = multi_fmt.rsplit("/", 1)[0].strip("/")
            return ("multi_disc_various_artists", f"{disc_prefix}/{va_fmt}")
        return ("multi_disc_various_artists", f"{{Medium}}-{va_fmt}")

    if is_multi:
        return ("multi_disc_track_format", config.multi_disc_track_format)
    return ("standard_track_format", config.standard_track_format)


def _render_relative_segments(
    template: str,
    tokens: dict[str, Any],
    colon_replacement: ColonReplacementMode,
) -> list[str]:
    rendered = render_template_string(template, tokens)
    parts: list[str] = []
    for raw_part in rendered.replace("\\", "/").split("/"):
        cleaned = sanitize_segment(raw_part, colon_replacement=colon_replacement)
        # Strip empty trailing parens like "Album ()" when year is unknown
        cleaned = re.sub(r"\s*\(\s*\)", "", cleaned).strip(" .-_")
        if cleaned and cleaned not in {".", ".."}:
            parts.append(cleaned)
    return parts


def render_artist_folder(
    artist_name: str,
    config: MusicNamingConfig,
) -> str:
    tokens = {
        "Artist Name": artist_name or "Unknown Artist",
        "Artist Clean Name": clean_music_name(artist_name),
    }
    segs = _render_relative_segments(config.artist_folder_format, tokens, config.colon_replacement)
    return "/".join(segs) if segs else "Unknown Artist"


def render_music_track_relative_path(
    ctx: MusicTrackNamingContext,
    config: MusicNamingConfig,
) -> tuple[str, str]:
    """Render full path relative to the Music Root Folder (`Artist/Album/[Disc XX/]Track.ext`).

    Returns `(template_used, relative_posix_path)`.
    """
    tokens = _build_tokens(ctx)
    artist_segs = _render_relative_segments(
        config.artist_folder_format, tokens, config.colon_replacement
    )
    album_segs = _render_relative_segments(
        config.album_folder_format, tokens, config.colon_replacement
    )
    template_used, track_template = _select_track_template(
        config,
        medium_count=ctx.medium_count,
        is_various_artists=ctx.is_various_artists,
    )
    track_segs = _render_relative_segments(track_template, tokens, config.colon_replacement)
    if not track_segs:
        track_segs = [f"{ctx.track_number:02d} - Track"]

    ext = ctx.extension.lower()
    if ext and not ext.startswith("."):
        ext = f".{ext}"
    track_segs[-1] = f"{track_segs[-1]}{ext}"

    all_segs = [*artist_segs, *album_segs, *track_segs]
    return (template_used, str(PurePosixPath(*all_segs)))


def build_music_naming_preview(config: MusicNamingConfig) -> list[dict[str, str]]:
    """Generate live dry-run previews across all 4 canonical Music album scenarios."""
    samples: list[tuple[str, MusicTrackNamingContext]] = [
        (
            "Single-Disc Studio Album",
            MusicTrackNamingContext(
                artist_name="Daft Punk",
                album_title="Discovery",
                release_year=2001,
                album_type="Album",
                medium_number=1,
                medium_count=1,
                medium_format="CD",
                track_number=1,
                track_title="One More Time",
                track_artist="Daft Punk",
                is_various_artists=False,
                extension=".flac",
                quality_full="FLAC",
                audio_codec="FLAC",
                bit_depth=16,
                sample_rate_hz=44100,
                release_group="PERFECT",
            ),
        ),
        (
            "Multi-Disc Album (2-Disc)",
            MusicTrackNamingContext(
                artist_name="Pink Floyd",
                album_title="The Wall",
                release_year=1979,
                album_type="Album",
                medium_number=2,
                medium_count=2,
                medium_format="CD",
                track_number=1,
                track_title="Hey You",
                track_artist="Pink Floyd",
                is_various_artists=False,
                extension=".flac",
                quality_full="FLAC-24bit",
                audio_codec="FLAC",
                bit_depth=24,
                sample_rate_hz=96000,
                release_group="HIRES",
            ),
        ),
        (
            "Various Artists Compilation (Single-Disc)",
            MusicTrackNamingContext(
                artist_name="Various Artists",
                album_title="Drive: Original Motion Picture Soundtrack",
                release_year=2011,
                album_type="Album",
                medium_number=1,
                medium_count=1,
                medium_format="Digital Media",
                track_number=1,
                track_title="Nightcall",
                track_artist="Kavinsky",
                is_various_artists=True,
                extension=".flac",
                quality_full="FLAC",
                audio_codec="FLAC",
                bit_depth=16,
                sample_rate_hz=44100,
                release_group="WEB",
            ),
        ),
        (
            "Various Artists Compilation (Multi-Disc)",
            MusicTrackNamingContext(
                artist_name="Various Artists",
                album_title="Guardians of the Galaxy: Awesome Mix Vol. 1 & 2",
                release_year=2017,
                album_type="Album",
                medium_number=2,
                medium_count=2,
                medium_format="CD",
                track_number=3,
                track_title="Mr. Blue Sky",
                track_artist="Electric Light Orchestra",
                is_various_artists=True,
                extension=".mp3",
                quality_full="MP3-320",
                audio_codec="MP3",
                bit_depth=None,
                sample_rate_hz=44100,
                release_group="SCENE",
            ),
        ),
    ]
    out: list[dict[str, str]] = []
    for scenario, ctx in samples:
        tpl_used, rel_path = render_music_track_relative_path(ctx, config)
        out.append(
            {
                "scenario": scenario,
                "template_used": tpl_used,
                "relative_path": rel_path,
            }
        )
    return out
