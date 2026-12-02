"""Purpose-built deterministic Movies Release Parser (`FR-003`, `SC-001`).

Implements `media_harvester.core.decisions.parser.MediaParser` tuned to Radarr/TRaSH
naming conventions with zero external dependencies and strict typing.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import normalize_search_text

_VIDEO_EXT_RE = re.compile(r"\.(mkv|mp4|m4v|avi|mov|ts|m2ts|webm|wmv|iso)$", re.IGNORECASE)
_IMDB_RE = re.compile(r"(?:[\[{(\s._-]|^)imdb[\s._-]*?(tt\d{6,10})|(\btt\d{7,10}\b)", re.IGNORECASE)
_TMDB_RE = re.compile(r"[\[{(\s._-]tmdb(?:id)?[\s._:-]*(\d{1,9})[\]})]?", re.IGNORECASE)
_CRC_RE = re.compile(r"\[[0-9A-Fa-f]{8}\]")

_QUALITY_TITLES: dict[str, str] = {
    "workprint": "Workprint",
    "cam": "CAM",
    "telesync": "Telesync",
    "telecine": "Telecine",
    "sdtv": "SDTV",
    "dvd": "DVD",
    "webrip_480p": "WEBRip-480p",
    "webdl_480p": "WEBDL-480p",
    "hdtv_720p": "HDTV-720p",
    "webrip_720p": "WEBRip-720p",
    "webdl_720p": "WEBDL-720p",
    "bluray_720p": "Bluray-720p",
    "hdtv_1080p": "HDTV-1080p",
    "webrip_1080p": "WEBRip-1080p",
    "webdl_1080p": "WEBDL-1080p",
    "bluray_1080p": "Bluray-1080p",
    "remux_1080p": "Remux-1080p",
    "webrip_2160p": "WEBRip-2160p",
    "webdl_2160p": "WEBDL-2160p",
    "bluray_2160p": "Bluray-2160p",
    "remux_2160p": "Remux-2160p",
    "unknown": "Unknown",
}

_RESOLUTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("2160p", re.compile(r"(?:^|[\s._\-\[\(])(2160p|4k|uhd)(?:$|[\s._\-\]\)])", re.IGNORECASE)),
    ("1080p", re.compile(r"(?:^|[\s._\-\[\(])(1080[pi])(?:$|[\s._\-\]\)])", re.IGNORECASE)),
    ("720p", re.compile(r"(?:^|[\s._\-\[\(])(720p)(?:$|[\s._\-\]\)])", re.IGNORECASE)),
    ("576p", re.compile(r"(?:^|[\s._\-\[\(])(576[pi])(?:$|[\s._\-\]\)])", re.IGNORECASE)),
    ("480p", re.compile(r"(?:^|[\s._\-\[\(])(480[pi])(?:$|[\s._\-\]\)])", re.IGNORECASE)),
)

_EDITION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Director's Cut",
        re.compile(r"\b(?:directors?[\s._'-]*cut|dc)\b", re.IGNORECASE),
    ),
    (
        "Extended",
        re.compile(r"\b(?:extended(?:[\s._-]*(?:edition|cut|version))?)\b", re.IGNORECASE),
    ),
    ("IMAX", re.compile(r"\bimax(?:[\s._-]*(?:edition|enhanced))?\b", re.IGNORECASE)),
    ("Unrated", re.compile(r"\bunrated(?:[\s._-]*(?:edition|cut))?\b", re.IGNORECASE)),
    ("Remastered", re.compile(r"\b(?:remastered|4k[\s._-]*remaster)\b", re.IGNORECASE)),
    ("Theatrical", re.compile(r"\btheatrical(?:[\s._-]*(?:cut|edition))?\b", re.IGNORECASE)),
    ("Criterion", re.compile(r"\bcriterion(?:[\s._-]*collection)?\b", re.IGNORECASE)),
    ("Special Edition", re.compile(r"\bspecial[\s._-]*edition\b", re.IGNORECASE)),
    ("Final Cut", re.compile(r"\bfinal[\s._-]*cut\b", re.IGNORECASE)),
    ("Ultimate Edition", re.compile(r"\bultimate(?:[\s._-]*(?:cut|edition))\b", re.IGNORECASE)),
    ("Open Matte", re.compile(r"\bopen[\s._-]*matte\b", re.IGNORECASE)),
    ("Collector's Edition", re.compile(r"\bcollectors?[\s._'-]*edition\b", re.IGNORECASE)),
    ("Uncut", re.compile(r"\buncut\b", re.IGNORECASE)),
)

_LANGUAGE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Multi", re.compile(r"\b(?:multi|multilang)\b", re.IGNORECASE)),
    ("Dual Audio", re.compile(r"\bdual[\s._-]*audio\b", re.IGNORECASE)),
    ("French", re.compile(r"\b(?:french|vff|vfq|truefrench)\b", re.IGNORECASE)),
    ("German", re.compile(r"\b(?:german|deutsch|dl)\b", re.IGNORECASE)),
    ("Spanish", re.compile(r"\b(?:spanish|espanol|latino|castellano)\b", re.IGNORECASE)),
    ("Italian", re.compile(r"\b(?:italian|ita)\b", re.IGNORECASE)),
    ("Japanese", re.compile(r"\b(?:japanese|jpn)\b", re.IGNORECASE)),
    ("Korean", re.compile(r"\b(?:korean|kor)\b", re.IGNORECASE)),
    ("Portuguese", re.compile(r"\b(?:portuguese|pt-br|dublado)\b", re.IGNORECASE)),
    ("Hindi", re.compile(r"\bhindi\b", re.IGNORECASE)),
    ("Russian", re.compile(r"\brussian\b", re.IGNORECASE)),
    ("Nordic", re.compile(r"\bnordic\b", re.IGNORECASE)),
)

_TECH_CUTOFF_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{])("
    r"2160p|1080[pi]|720p|576[pi]|480[pi]|4k|uhd|"
    r"remux|blu[\s._-]*ray|bdrip|brrip|web[\s._-]*dl|web[\s._-]*rip|web|"
    r"hdtv|sdtv|pdtv|dvd[\s._-]*rip|dvd[\s._-]*r|dvd|"
    r"hd[\s._-]*cam|cam[\s._-]*rip|cam|hd[\s._-]*ts|telesync|telecine|workprint|wp|"
    r"x265|x264|h\.?265|h\.?264|hevc|avc|av1|xvid|divx|vc-?1|mpeg2|"
    r"hdr10\+?|hdr|dovi|dv|dolby[\s._-]*vision|hlg|"
    r"truehd|dts[\s._-]*hd|dts|ddp|dd\+|eac3|ac3|aac|flac|opus|"
    r"directors?[\s._'-]*cut|extended|imax|unrated|remastered|theatrical|"
    r"criterion|special[\s._-]*edition|final[\s._-]*cut|ultimate[\s._-]*(?:cut|edition)|"
    r"open[\s._-]*matte|collectors?[\s._'-]*edition|uncut|"
    r"proper|repack|rerip|internal|limited|multi|dual[\s._-]*audio|"
    r"3d|hsbs|sbs|hou|hc|hardcoded|"
    r"imdb[\s._-]*tt\d+|tmdb(?:id)?[\s._:-]*\d+|tt\d{7,10}"
    r")(?:$|[\s._\-\]\)\}])",
    re.IGNORECASE,
)

_NON_GROUP_TOKENS: frozenset[str] = frozenset(
    {
        "x264",
        "x265",
        "h264",
        "h265",
        "hevc",
        "avc",
        "av1",
        "xvid",
        "divx",
        "vc1",
        "mpeg2",
        "10bit",
        "8bit",
        "hdr",
        "hdr10",
        "hdr10plus",
        "dv",
        "dovi",
        "hlg",
        "sdr",
        "dl",
        "rip",
        "ray",
        "remux",
        "bluray",
        "webdl",
        "webrip",
        "web",
        "hdtv",
        "sdtv",
        "dvd",
        "dvdrip",
        "cam",
        "ts",
        "hdts",
        "hdcam",
        "wp",
        "tc",
        "proper",
        "repack",
        "rerip",
        "dts",
        "ma",
        "hd",
        "truehd",
        "atmos",
        "ddp",
        "eac3",
        "ac3",
        "aac",
        "flac",
        "opus",
        "x",
        "cut",
        "edition",
        "extended",
        "unrated",
        "imax",
        "remastered",
        "theatrical",
        "uncut",
        "sample",
        "1",
        "2",
        "cd1",
        "cd2",
        "multi",
        "dual",
        "audio",
        "3d",
        "sbs",
        "hsbs",
        "hou",
        "hc",
        "1080p",
        "2160p",
        "720p",
        "480p",
        "576p",
        "4k",
        "uhd",
        "part1",
        "part2",
        "vision",
        "plus",
        "matte",
        "sub",
        "subs",
        "eng",
        "english",
        "french",
        "german",
        "spanish",
        "ita",
        "jpn",
        "kor",
        "dub",
        "ac",
    }
)


def _detect_resolution(text: str) -> str | None:
    for res, pat in _RESOLUTION_PATTERNS:
        if pat.search(text):
            return res
    return None


def _detect_source_and_quality(text: str, resolution: str | None) -> tuple[str | None, str]:
    lower = text.lower()
    # Low-quality theatrical rips first (never confused with HD tiers)
    if re.search(r"(?:^|[\s._\-\[\(])(workprint|wp)(?:$|[\s._\-\]\)])", lower):
        return "Workprint", "workprint"
    if re.search(r"(?:^|[\s._\-\[\(])(hd[\s._-]*cam|cam[\s._-]*rip|cam)(?:$|[\s._\-\]\)])", lower):
        return "CAM", "cam"
    if re.search(
        r"(?:^|[\s._\-\[\(])(hd[\s._-]*ts|telesync|ts[\s._-]*rip|ts)(?:$|[\s._\-\]\)])", lower
    ) and not re.search(r"\b(?:dts|ts-?h)\b", lower):
        # Guard against "DTS" (already excluded by word boundary) and ".ts" ext (already stripped)
        return "Telesync", "telesync"
    if re.search(r"(?:^|[\s._\-\[\(])(telecine|hd[\s._-]*tc)(?:$|[\s._\-\]\)])", lower):
        return "Telecine", "telecine"

    # Remux
    if re.search(r"(?:^|[\s._\-\[\(])remux(?:$|[\s._\-\]\)])", lower):
        if resolution == "2160p":
            return "Remux", "remux_2160p"
        return "Remux", "remux_1080p"

    # Bluray
    if re.search(
        r"(?:^|[\s._\-\[\(])(blu[\s._-]*ray|bd[\s._-]*rip|br[\s._-]*rip|bd[\s._-]*r|uhd[\s._-]*bd|bdmv)(?:$|[\s._\-\]\)])",
        lower,
    ):
        if resolution == "2160p":
            return "Bluray", "bluray_2160p"
        if resolution == "720p":
            return "Bluray", "bluray_720p"
        if resolution in ("480p", "576p"):
            return "DVD", "dvd"
        return "Bluray", "bluray_1080p"

    # WEBDL
    if re.search(
        r"(?:^|[\s._\-\[\(])(web[\s._-]*dl|amzn[\s._-]*web|nf[\s._-]*web|dsnp[\s._-]*web|atvp[\s._-]*web|hmax[\s._-]*web|web)(?:$|[\s._\-\]\)])",
        lower,
    ) and not re.search(r"(?:^|[\s._\-\[\(])web[\s._-]*rip(?:$|[\s._\-\]\)])", lower):
        if resolution == "2160p":
            return "WEBDL", "webdl_2160p"
        if resolution == "720p":
            return "WEBDL", "webdl_720p"
        if resolution in ("480p", "576p"):
            return "WEBDL", "webdl_480p"
        return "WEBDL", "webdl_1080p"

    # WEBRip
    if re.search(r"(?:^|[\s._\-\[\(])web[\s._-]*rip(?:$|[\s._\-\]\)])", lower):
        if resolution == "2160p":
            return "WEBRip", "webrip_2160p"
        if resolution == "720p":
            return "WEBRip", "webrip_720p"
        if resolution in ("480p", "576p"):
            return "WEBRip", "webrip_480p"
        return "WEBRip", "webrip_1080p"

    # HDTV
    if re.search(r"(?:^|[\s._\-\[\(])hdtv(?:$|[\s._\-\]\)])", lower):
        if resolution == "720p":
            return "HDTV", "hdtv_720p"
        if resolution in ("480p", "576p"):
            return "SDTV", "sdtv"
        return "HDTV", "hdtv_1080p"

    # DVD
    if re.search(
        r"(?:^|[\s._\-\[\(])(dvd[\s._-]*rip|dvd[\s._-]*r|dvd[\s._-]*9|dvd[\s._-]*5|dvd)(?:$|[\s._\-\]\)])",
        lower,
    ):
        return "DVD", "dvd"

    # SDTV
    if re.search(r"(?:^|[\s._\-\[\(])(sdtv|pdtv|dsr|tvrip)(?:$|[\s._\-\]\)])", lower):
        return "SDTV", "sdtv"

    # Resolution-only fallback
    if resolution == "2160p":
        return "WEBDL", "webdl_2160p"
    if resolution == "1080p":
        return "WEBDL", "webdl_1080p"
    if resolution == "720p":
        return "WEBDL", "webdl_720p"
    if resolution in ("480p", "576p"):
        return "SDTV", "sdtv"
    return None, "unknown"


def _detect_video_codec(text: str) -> str | None:
    if re.search(r"\b(?:x265|h\.?265|hevc)\b", text, re.IGNORECASE):
        return "x265"
    if re.search(r"\b(?:x264|h\.?264|avc)\b", text, re.IGNORECASE):
        return "x264"
    if re.search(r"\bav1\b", text, re.IGNORECASE):
        return "AV1"
    if re.search(r"\bvc-?1\b", text, re.IGNORECASE):
        return "VC-1"
    if re.search(r"\bmpeg-?2\b", text, re.IGNORECASE):
        return "MPEG2"
    if re.search(r"\b(?:xvid|divx)\b", text, re.IGNORECASE):
        return "XviD"
    return None


def _detect_audio(text: str) -> tuple[str | None, str | None]:
    has_atmos = bool(re.search(r"\batmos\b", text, re.IGNORECASE))
    codec: str | None = None
    if re.search(r"\btruehd\b", text, re.IGNORECASE):
        codec = "TrueHD Atmos" if has_atmos else "TrueHD"
    elif re.search(r"\bdts[\s._-]*x\b", text, re.IGNORECASE):
        codec = "DTS-X"
    elif re.search(r"\bdts[\s._-]*hd[\s._-]*ma\b", text, re.IGNORECASE):
        codec = "DTS-HD MA"
    elif re.search(r"\bdts[\s._-]*hd\b", text, re.IGNORECASE):
        codec = "DTS-HD"
    elif re.search(r"\bdts\b", text, re.IGNORECASE):
        codec = "DTS"
    elif re.search(r"\b(?:ddp|dd\+|e-?ac-?3)\b", text, re.IGNORECASE):
        codec = "EAC3 Atmos" if has_atmos else "EAC3"
    elif re.search(r"\b(?:ac-?3|dd(?:5\.?1|2\.?0)?)\b", text, re.IGNORECASE):
        codec = "AC3"
    elif re.search(r"\bflac\b", text, re.IGNORECASE):
        codec = "FLAC"
    elif re.search(r"\bopus\b", text, re.IGNORECASE):
        codec = "Opus"
    elif re.search(r"\baac\b", text, re.IGNORECASE):
        codec = "AAC"
    elif re.search(r"\bl?pcm\b", text, re.IGNORECASE):
        codec = "PCM"

    ch_match = re.search(r"(?:^|[\s._\-\[\(a-zA-Z])([7521]\.[01])(?:$|[\s._\-\]\)])", text)
    channels = ch_match.group(1) if ch_match else None
    return codec, channels


def _detect_dynamic_range(text: str) -> str:
    has_dv = bool(
        re.search(r"(?:^|[\s._\-\[\(])(dv|dovi|dolby[\s._-]*vision)(?:$|[\s._\-\]\)])", text, re.I)
    )
    has_hdr10p = bool(
        re.search(r"(?:^|[\s._\-\[\(])hdr10(?:\+|plus)(?:$|[\s._\-\]\)])", text, re.IGNORECASE)
    )
    has_hdr10 = bool(
        re.search(r"(?:^|[\s._\-\[\(])hdr10(?:$|[\s._\-\]\)])", text, re.IGNORECASE)
    )
    has_hdr = bool(re.search(r"(?:^|[\s._\-\[\(])hdr(?:$|[\s._\-\]\)])", text, re.IGNORECASE))
    has_hlg = bool(re.search(r"\bhlg\b", text, re.IGNORECASE))

    if has_dv and has_hdr10p:
        return "DV HDR10+"
    if has_dv and (has_hdr10 or has_hdr):
        return "DV HDR10"
    if has_dv:
        return "DV"
    if has_hdr10p:
        return "HDR10+"
    if has_hdr10:
        return "HDR10"
    if has_hlg:
        return "HLG"
    if has_hdr:
        return "HDR"
    return "SDR"


def _detect_editions(text: str) -> str | None:
    found: list[str] = []
    for label, pat in _EDITION_PATTERNS:
        if pat.search(text) and label not in found:
            found.append(label)
    return " ".join(found) if found else None


def _detect_languages(text: str) -> list[str]:
    langs: list[str] = []
    for label, pat in _LANGUAGE_PATTERNS:
        if (
            label == "German"
            and re.search(r"\bweb[\s._-]*dl\b", text, re.IGNORECASE)
            and not re.search(r"\b(?:german|deutsch)\b", text, re.IGNORECASE)
        ):
            continue
        if pat.search(text) and label not in langs:
            langs.append(label)
    return langs or ["English"]


def _detect_release_group(text: str) -> str | None:
    cleaned = _CRC_RE.sub("", text).strip()
    cleaned = re.sub(r"[\[\{](?:imdb|tmdb)[^\]\}]*[\]\}]", "", cleaned, flags=re.IGNORECASE).strip()

    # Check anime fansub prefix `[GroupName] Title...`
    anime_match = re.match(r"^\[([A-Za-z0-9][A-Za-z0-9._\-\s]{1,28})\]\s+", cleaned)
    anime_group: str | None = None
    if anime_match:
        cand = anime_match.group(1).strip()
        if cand.lower() not in _NON_GROUP_TOKENS:
            anime_group = cand

    # Check trailing `-GROUP` (optionally wrapped in brackets at the end)
    tail_match = re.search(r"-([A-Za-z0-9][A-Za-z0-9_]{1,28})(?:\s*[\]\)]*)?$", cleaned)
    if tail_match:
        cand = tail_match.group(1).strip()
        if cand.lower() not in _NON_GROUP_TOKENS and not cand.isdigit():
            return cand

    # Check trailing `[GROUP]`
    bracket_tail = re.search(r"\[([A-Za-z0-9][A-Za-z0-9_]{1,24})\]$", cleaned)
    if bracket_tail:
        cand = bracket_tail.group(1).strip()
        if cand.lower() not in _NON_GROUP_TOKENS and not cand.isdigit():
            return cand

    return anime_group


def _extract_title_and_year(text: str) -> tuple[str, int | None, str]:
    """Return (clean_title, year, post_title_tail) using non-consuming year boundaries."""
    working = re.sub(r"^\[[^\]]{1,30}\]\s*", "", text).strip()
    working = _CRC_RE.sub(" ", working)
    working = re.sub(
        r"[\[\{](?:imdb|tmdb)[^\]\}]*[\]\}]", " ", working, flags=re.IGNORECASE
    ).strip()

    # Use lookaround boundaries so adjacent years ("Blade.Runner.2049.2017", "1917.2019")
    # are ALL discovered without consuming separators.
    all_years = list(re.finditer(r"(?<![A-Za-z0-9])((?:19|20)\d{2})(?![A-Za-z0-9])", working))

    chosen_year: int | None = None
    title_raw = working
    tail = working

    if all_years:
        # Prefer the LAST plausible release year (1900..2035) that has non-empty title before it
        # (handles "2001 A Space Odyssey 1968", "Blade Runner 2049 2017", "1917 2019").
        for ym in reversed(all_years):
            y_val = int(ym.group(1))
            if not (1900 <= y_val <= 2035):
                continue
            prefix = working[: ym.start()].strip(" ._-([")
            if prefix:
                chosen_year = y_val
                title_raw = prefix
                tail = working[ym.end() :]
                break
        if chosen_year is None:
            for ym in reversed(all_years):
                prefix = working[: ym.start()].strip(" ._-([")
                if prefix:
                    chosen_year = int(ym.group(1))
                    title_raw = prefix
                    tail = working[ym.end() :]
                    break
    else:
        tech_match = _TECH_CUTOFF_RE.search(working)
        if tech_match:
            title_raw = working[: tech_match.start()]
            tail = working[tech_match.start() :]

    clean = re.sub(r"[._]+", " ", title_raw)
    clean = re.sub(r"[\(\[\{]\s*[\)\]\}]", " ", clean)
    clean = re.sub(r"\s*-\s*$", "", clean)
    clean = re.sub(r"\s+", " ", clean).strip(" -([")
    if not clean:
        clean = re.sub(r"[._]+", " ", working).strip()
    return clean, chosen_year, tail


class MoviesMediaParser:
    """Dedicated Movies release parser implementing Feature 005 MediaParser protocol."""

    media_type: MediaType = "movies"

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        _ = categories
        raw = title.strip()
        stem = _VIDEO_EXT_RE.sub("", raw)

        imdb_id: str | None = None
        imdb_m = _IMDB_RE.search(stem)
        if imdb_m:
            imdb_id = (imdb_m.group(1) or imdb_m.group(2) or "").lower() or None

        tmdb_id: int | None = None
        tmdb_m = _TMDB_RE.search(stem)
        if tmdb_m:
            tmdb_id = int(tmdb_m.group(1))

        norm_title, year, tech_tail = _extract_title_and_year(stem)
        resolution = _detect_resolution(tech_tail) or _detect_resolution(stem)
        source, quality_id = _detect_source_and_quality(tech_tail or stem, resolution)
        quality_title = _QUALITY_TITLES.get(quality_id, "Unknown")
        video_codec = _detect_video_codec(tech_tail or stem)
        audio_codec, audio_channels = _detect_audio(tech_tail or stem)
        dynamic_range = _detect_dynamic_range(tech_tail or stem)
        edition = _detect_editions(tech_tail if year is not None else stem)
        languages = _detect_languages(tech_tail or stem)
        release_group = _detect_release_group(stem)
        is_proper = bool(re.search(r"\bproper\b", tech_tail or stem, re.IGNORECASE))
        is_repack = bool(re.search(r"\b(?:repack|rerip)\b", tech_tail or stem, re.IGNORECASE))
        is_3d = bool(
            re.search(
                r"(?:^|[\s._\-\[\(])(3d|hsbs|sbs|hou)(?:$|[\s._\-\]\)])",
                tech_tail or stem,
                re.I,
            )
        )
        is_hc = bool(
            re.search(
                r"(?:^|[\s._\-\[\(])(hc|hardcoded[\s._-]*subs?|korsub)(?:$|[\s._\-\]\)])",
                tech_tail or stem,
                re.I,
            )
        )
        part_m = re.search(
            r"(?:^|[\s._\-\[\(])(cd[\s._-]*[1-4]|part[\s._-]*[1-4]|disc[\s._-]*[1-4])(?:$|[\s._\-\]\)])",
            tech_tail or stem,
            re.IGNORECASE,
        )
        multi_part = re.sub(r"[\s._-]+", " ", part_m.group(1)).upper() if part_m else None

        extra: dict[str, Any] = {
            "imdb_id": imdb_id,
            "tmdb_id": tmdb_id,
            "audio_codec": audio_codec,
            "audio_channels": audio_channels,
            "dynamic_range": dynamic_range,
            "is_3d": is_3d,
            "is_hardcoded_subs": is_hc,
            "multi_part": multi_part,
            "languages": languages,
        }

        return ParsedReleaseInfo(
            media_type="movies",
            raw_title=raw,
            normalized_title=norm_title,
            year=year,
            quality_id=quality_id,
            quality_title=quality_title,
            source=source,
            resolution=resolution,
            codec=video_codec,
            edition=edition,
            is_proper=is_proper,
            is_repack=is_repack,
            language=languages[0].lower(),
            release_group=release_group,
            extra_tokens=extra,
        )

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        """Match parsed movie release by IMDB/TMDB ID first, then title + ±1 year tolerance."""
        if expected_external_ids:
            parsed_imdb = parsed.extra_tokens.get("imdb_id")
            exp_imdb = expected_external_ids.get("imdb_id") or expected_external_ids.get("imdbid")
            if parsed_imdb and exp_imdb:
                if str(parsed_imdb).lower() == str(exp_imdb).lower():
                    return True, None
                return (
                    False,
                    f"Release IMDB ID '{parsed_imdb}' does not match expected '{exp_imdb}'.",
                )
            parsed_tmdb = parsed.extra_tokens.get("tmdb_id")
            exp_tmdb = expected_external_ids.get("tmdb_id") or expected_external_ids.get("tmdbid")
            if parsed_tmdb is not None and exp_tmdb:
                if str(parsed_tmdb) == str(exp_tmdb):
                    return True, None
                return (
                    False,
                    f"Release TMDB ID '{parsed_tmdb}' does not match expected '{exp_tmdb}'.",
                )

        if expected_title:
            exp_norm = normalize_search_text(expected_title)
            cand_norm = normalize_search_text(parsed.normalized_title)
            raw_norm = normalize_search_text(parsed.raw_title)
            if exp_norm and exp_norm != cand_norm and exp_norm not in raw_norm:
                exp_words = [w for w in exp_norm.split() if len(w) >= 2]
                if not exp_words or not all(w in raw_norm.split() for w in exp_words):
                    return (
                        False,
                        f"Release title '{parsed.normalized_title}' does not match expected "
                        f"movie '{expected_title}'.",
                    )

        if (
            expected_year is not None
            and parsed.year is not None
            and abs(parsed.year - expected_year) > 1
        ):
            return (
                False,
                f"Release year {parsed.year} does not match expected movie year "
                f"{expected_year}.",
            )

        return True, None
