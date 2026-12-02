"""TV Naming Templates & Multi-Episode Naming Styles (`FR-009`).

Supports separate templates for Standard, Daily, and Anime episodes alongside Series Folder,
Season Folder, and Specials Folder templates plus all 5 Multi-Episode styles:
- `extend`: `S01E01-02-03`
- `duplicate`: `S01E01.S01E02.S01E03`
- `repeat`: `S01E01E02E03`
- `scene`: `S01E01-E02-E03`
- `range`: `S01E01-E03`

Zero `eval`, 100% deterministic preview-to-disk parity, and safe illegal-character sanitization.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from media_harvester.core.importing.models import ColonReplacementMode
from media_harvester.core.importing.naming import render_template_string, sanitize_segment
from media_harvester.media.tv.schemas import (
    MultiEpisodeStyle,
    SeriesType,
    TvNamingPreviewResponse,
)

DEFAULT_STANDARD_EPISODE_FORMAT = (
    "{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]"
)
DEFAULT_DAILY_EPISODE_FORMAT = "{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]"
DEFAULT_ANIME_EPISODE_FORMAT = (
    "{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000} - {Episode Title} [{Quality Full}]"
)
DEFAULT_SERIES_FOLDER_FORMAT = "{Series Title} ({Series Year})"
DEFAULT_SEASON_FOLDER_FORMAT = "Season {Season:00}"
DEFAULT_SPECIALS_FOLDER_FORMAT = "Specials"

_SE_PATTERN = re.compile(
    r"S\{Season(?::(?P<sfmt>[0-9d]+))?\}E\{Episode(?::(?P<efmt>[0-9d]+))?\}",
    re.IGNORECASE,
)
_ABS_PATTERN = re.compile(r"\{Absolute(?::(?P<afmt>[0-9d]+))?\}", re.IGNORECASE)


def _pad_width(fmt: str | None, default: int = 2) -> int:
    if not fmt:
        return default
    if set(fmt) == {"0"}:
        return len(fmt)
    m = re.fullmatch(r"0([1-9]\d*)d?", fmt)
    if m:
        return int(m.group(1))
    return default


def clean_title(title: str) -> str:
    """Return a clean alphanumeric+spaces title suitable for `{Series CleanTitle}`."""
    cleaned = re.sub(r"[^A-Za-z0-9\s]", " ", title)
    return re.sub(r"\s+", " ", cleaned).strip()


def compute_sort_title(title: str) -> str:
    """Strip leading English articles (`The `, `A `, `An `) for consistent library sorting."""
    stripped = title.strip()
    lowered = stripped.lower()
    for prefix in ("the ", "a ", "an "):
        if lowered.startswith(prefix) and len(stripped) > len(prefix):
            return stripped[len(prefix) :].strip().lower()
    return lowered


def format_multi_episode_token(
    season_number: int,
    episode_numbers: list[int],
    style: MultiEpisodeStyle = "extend",
    *,
    season_width: int = 2,
    episode_width: int = 2,
) -> str:
    """Format `SxxExx` for single or multi-episode files using the configured Sonarr style."""
    unique_eps = sorted(set(episode_numbers))
    if not unique_eps:
        return f"S{season_number:0{season_width}d}E00"
    s_part = f"S{season_number:0{season_width}d}"
    if len(unique_eps) == 1:
        return f"{s_part}E{unique_eps[0]:0{episode_width}d}"

    formatted_eps = [f"{ep:0{episode_width}d}" for ep in unique_eps]
    if style == "duplicate":
        return ".".join(f"{s_part}E{ep}" for ep in formatted_eps)
    if style == "repeat":
        return s_part + "".join(f"E{ep}" for ep in formatted_eps)
    if style == "scene":
        return f"{s_part}E{formatted_eps[0]}" + "".join(f"-E{ep}" for ep in formatted_eps[1:])
    if style == "range":
        return f"{s_part}E{formatted_eps[0]}-E{formatted_eps[-1]}"
    # Default: "extend" -> S01E01-02-03
    return f"{s_part}E{formatted_eps[0]}" + "".join(f"-{ep}" for ep in formatted_eps[1:])


def format_absolute_range(
    absolute_numbers: list[int],
    *,
    width: int = 3,
) -> str:
    unique_abs = sorted(set(absolute_numbers))
    if not unique_abs:
        return ""
    if len(unique_abs) == 1:
        return f"{unique_abs[0]:0{width}d}"
    return f"{unique_abs[0]:0{width}d}-{unique_abs[-1]:0{width}d}"


@dataclass(frozen=True, slots=True)
class TvNamingOptions:
    standard_episode_format: str = DEFAULT_STANDARD_EPISODE_FORMAT
    daily_episode_format: str = DEFAULT_DAILY_EPISODE_FORMAT
    anime_episode_format: str = DEFAULT_ANIME_EPISODE_FORMAT
    series_folder_format: str = DEFAULT_SERIES_FOLDER_FORMAT
    season_folder_format: str = DEFAULT_SEASON_FOLDER_FORMAT
    specials_folder_format: str = DEFAULT_SPECIALS_FOLDER_FORMAT
    multi_episode_style: MultiEpisodeStyle = "extend"
    colon_replacement: ColonReplacementMode = "space_dash"


@dataclass(frozen=True, slots=True)
class TvEpisodeNamingContext:
    series_title: str
    series_year: int | None
    series_type: SeriesType
    season_number: int
    episode_numbers: list[int]
    episode_title: str
    absolute_episode_numbers: list[int] | None = None
    air_date: str | None = None
    quality_full: str = "Unknown"
    video_codec: str | None = None
    audio_codec: str | None = None
    dynamic_range: str | None = None
    release_group: str | None = None
    tvdb_id: int | None = None
    tmdb_id: int | None = None
    extension: str = ".mkv"


def _build_token_dict(ctx: TvEpisodeNamingContext) -> dict[str, object]:
    first_ep = ctx.episode_numbers[0] if ctx.episode_numbers else 0
    first_abs = ctx.absolute_episode_numbers[0] if ctx.absolute_episode_numbers else None
    return {
        "Series Title": ctx.series_title,
        "Series CleanTitle": clean_title(ctx.series_title),
        "Series Year": ctx.series_year if ctx.series_year is not None else "",
        "Season": ctx.season_number,
        "Episode": first_ep,
        "Absolute": first_abs if first_abs is not None else "",
        "Air Date": ctx.air_date or "",
        "Episode Title": ctx.episode_title,
        "Title": ctx.episode_title,
        "Quality Full": ctx.quality_full,
        "Quality Title": ctx.quality_full,
        "MediaInfo VideoCodec": ctx.video_codec or "",
        "MediaInfo AudioCodec": ctx.audio_codec or "",
        "MediaInfo VideoDynamicRange": (
            ctx.dynamic_range if ctx.dynamic_range and ctx.dynamic_range != "SDR" else ""
        ),
        "Release Group": ctx.release_group or "",
        "TvdbId": ctx.tvdb_id if ctx.tvdb_id is not None else "",
        "TmdbId": ctx.tmdb_id if ctx.tmdb_id is not None else "",
    }


def format_series_folder(
    *,
    series_title: str,
    series_year: int | None,
    tvdb_id: int | None = None,
    tmdb_id: int | None = None,
    options: TvNamingOptions | None = None,
) -> str:
    """Format the top-level Series folder name."""
    opts = options or TvNamingOptions()
    tokens: dict[str, object] = {
        "Series Title": series_title,
        "Series CleanTitle": clean_title(series_title),
        "Series Year": series_year if series_year is not None else "",
        "TvdbId": tvdb_id if tvdb_id is not None else "",
        "TmdbId": tmdb_id if tmdb_id is not None else "",
    }
    rendered = render_template_string(opts.series_folder_format, tokens)
    # Clean empty parentheses if Series Year was missing
    rendered = re.sub(r"\(\s*\)", "", rendered)
    rendered = re.sub(r"\s{2,}", " ", rendered).strip()
    return sanitize_segment(rendered or series_title, colon_replacement=opts.colon_replacement)


def format_season_folder(
    season_number: int,
    options: TvNamingOptions | None = None,
) -> str:
    """Format `Season XX` or `Specials` (for Season `0`)."""
    opts = options or TvNamingOptions()
    template = opts.specials_folder_format if season_number == 0 else opts.season_folder_format
    rendered = render_template_string(template, {"Season": season_number})
    return sanitize_segment(
        rendered or (f"Season {season_number:02d}" if season_number > 0 else "Specials"),
        colon_replacement=opts.colon_replacement,
    )


def format_episode_filename(
    ctx: TvEpisodeNamingContext,
    options: TvNamingOptions | None = None,
) -> str:
    """Format a TV episode filename (without directory prefix, with extension)."""
    opts = options or TvNamingOptions()
    if ctx.series_type == "daily" and ctx.air_date:
        template = opts.daily_episode_format
    elif ctx.series_type == "anime":
        template = opts.anime_episode_format
    else:
        template = opts.standard_episode_format

    # Expand S{Season:00}E{Episode:00} using the configured Multi-Episode Naming Style
    def _replace_se(match: re.Match[str]) -> str:
        s_width = _pad_width(match.group("sfmt"), default=2)
        e_width = _pad_width(match.group("efmt"), default=2)
        return format_multi_episode_token(
            ctx.season_number,
            ctx.episode_numbers,
            opts.multi_episode_style,
            season_width=s_width,
            episode_width=e_width,
        )

    expanded = _SE_PATTERN.sub(_replace_se, template)

    # Expand {Absolute:000} cleanly for single or multi-episode anime
    if ctx.absolute_episode_numbers:

        def _replace_abs(match: re.Match[str]) -> str:
            a_width = _pad_width(match.group("afmt"), default=3)
            return format_absolute_range(ctx.absolute_episode_numbers or [], width=a_width)

        expanded = _ABS_PATTERN.sub(_replace_abs, expanded)
    else:
        # Remove orphan ` - {Absolute:000}` when absolute number is unavailable
        expanded = re.sub(r"\s*-\s*\{Absolute(?::[0-9d]+)?\}", "", expanded, flags=re.IGNORECASE)
        expanded = _ABS_PATTERN.sub("", expanded)

    tokens = _build_token_dict(ctx)
    stem = render_template_string(expanded, tokens)
    stem = re.sub(r"\[\s*\]", "", stem)
    stem = re.sub(r"\(\s*\)", "", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip(" -.")
    safe_stem = sanitize_segment(
        stem or f"{ctx.series_title} - S{ctx.season_number:02d}E{ctx.episode_numbers[0]:02d}",
        colon_replacement=opts.colon_replacement,
    )
    ext = ctx.extension if ctx.extension.startswith(".") else f".{ctx.extension}"
    return f"{safe_stem}{ext.lower()}"


def build_naming_preview(options: TvNamingOptions) -> TvNamingPreviewResponse:
    """Generate live dry-run preview examples across Standard, Daily, and Anime series types."""
    series_folder = format_series_folder(
        series_title="The Expanse: Origins",
        series_year=2015,
        tvdb_id=280619,
        tmdb_id=63639,
        options=options,
    )
    season_folder = format_season_folder(1, options=options)
    specials_folder = format_season_folder(0, options=options)

    standard_single = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="The Expanse",
            series_year=2015,
            series_type="standard",
            season_number=1,
            episode_numbers=[5],
            episode_title="Back to the Butcher",
            quality_full="WEBDL-1080p",
            video_codec="x265",
            audio_codec="EAC3",
            dynamic_range="HDR10",
            release_group="NTb",
            tvdb_id=280619,
            tmdb_id=63639,
            extension=".mkv",
        ),
        options=options,
    )
    standard_multi = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="The Expanse",
            series_year=2015,
            series_type="standard",
            season_number=1,
            episode_numbers=[1, 2, 3],
            episode_title="Dulcinea",
            quality_full="Bluray-1080p",
            video_codec="x264",
            audio_codec="DTS",
            release_group="FLUX",
            tvdb_id=280619,
            tmdb_id=63639,
            extension=".mkv",
        ),
        options=options,
    )
    daily_episode = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="The Late Briefing",
            series_year=2019,
            series_type="daily",
            season_number=7,
            episode_numbers=[42],
            episode_title="Orbital Summit Recap",
            air_date="2026-11-15",
            quality_full="WEBDL-1080p",
            video_codec="x264",
            audio_codec="AAC",
            release_group="BAE",
            extension=".mkv",
        ),
        options=options,
    )
    anime_single = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="Frieren Beyond Journey's End",
            series_year=2023,
            series_type="anime",
            season_number=2,
            episode_numbers=[14],
            absolute_episode_numbers=[42],
            episode_title="The Northern Plateau",
            quality_full="Bluray-1080p",
            video_codec="x265",
            audio_codec="FLAC",
            release_group="SubsPlease",
            tvdb_id=424536,
            tmdb_id=209867,
            extension=".mkv",
        ),
        options=options,
    )
    anime_multi = format_episode_filename(
        TvEpisodeNamingContext(
            series_title="Frieren Beyond Journey's End",
            series_year=2023,
            series_type="anime",
            season_number=1,
            episode_numbers=[1, 2],
            absolute_episode_numbers=[1, 2],
            episode_title="The Journey's End",
            quality_full="Bluray-1080p",
            video_codec="x265",
            audio_codec="FLAC",
            release_group="Judas",
            tvdb_id=424536,
            tmdb_id=209867,
            extension=".mkv",
        ),
        options=options,
    )

    return TvNamingPreviewResponse(
        series_folder=series_folder,
        season_folder=season_folder,
        specials_folder=specials_folder,
        standard_single=standard_single,
        standard_multi=standard_multi,
        daily_episode=daily_episode,
        anime_single=anime_single,
        anime_multi=anime_multi,
        multi_episode_style=options.multi_episode_style,
    )
