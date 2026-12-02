"""Music Release Parser (`FR-004`, `SC-001`) plugged into the shared Decision Engine.

Parses real-world scene, private tracker, and web music releases into structured metadata:
- Artist, Album, Release Year
- All 11 audio quality tiers (`mp3_192`, `ogg_vorbis`, `mp3_v2`, `aac_256`, `mp3_v0`,
  `mp3_320`, `flac_16bit`, `alac`, `ape`, `wav`, `flac_24bit`)
- Bit depth & sample rate (`24bit`/`96kHz`, `24-192`, `16-44.1`, etc.)
- Source (`WEB`, `CD`, `Vinyl`, `SACD`, `DAT`)
- Editions (`Deluxe`, `Remaster`, `Bonus Tracks`, `Japanese Edition`, `Anniversary`, `Expanded`)
- Multi-disc hints (`2CD`, `3xCD`, `2xLP`, `Disc 1-2`)
- Various Artists indicators (`VA`, `Various Artists`, `V.A.`)
- Scene/tracker release group
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
from typing import Any

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import normalize_search_text

LOSSLESS_QUALITY_IDS: frozenset[str] = frozenset({"flac_16bit", "flac_24bit", "alac", "ape", "wav"})
LOSSY_QUALITY_IDS: frozenset[str] = frozenset(
    {"mp3_192", "ogg_vorbis", "mp3_v2", "aac_256", "mp3_v0", "mp3_320"}
)

QUALITY_TITLES: dict[str, str] = {
    "mp3_192": "MP3-192",
    "ogg_vorbis": "OGG-Vorbis",
    "mp3_v2": "MP3-V2",
    "aac_256": "AAC-256",
    "mp3_v0": "MP3-V0",
    "mp3_320": "MP3-320",
    "flac_16bit": "FLAC",
    "alac": "ALAC",
    "ape": "APE",
    "wav": "WAV",
    "flac_24bit": "FLAC-24bit",
}

_BIT_DEPTH_24_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:24[\s._\-]?bit|24[\-/](?:44\.1|48|88\.2|96|176\.4|192)|"
    r"hi[\-\s]?res|96[\s._\-]?khz|192[\s._\-]?khz|88\.2[\s._\-]?khz)(?:$|[\s._\-\]\)/])",
    re.IGNORECASE,
)
_BIT_DEPTH_16_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:16[\s._\-]?bit|16[\-/](?:44\.1|48))(?:$|[\s._\-\]\)/])",
    re.IGNORECASE,
)
_SAMPLE_RATE_RE = re.compile(
    r"\b(44\.1|48|88\.2|96|176\.4|192)\s*khz\b|\b(?:16|24)[\-/](44\.1|48|88\.2|96|176\.4|192)\b",
    re.IGNORECASE,
)

_FORMAT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("flac", re.compile(r"(?:^|[\s._\-\[\(])flac(?:$|[\s._\-\]\)/])", re.IGNORECASE)),
    (
        "alac",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:alac|m4a[\s._\-]lossless)(?:$|[\s._\-\]\)/])", re.IGNORECASE
        ),
    ),
    (
        "ape",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:ape|monkey'?s[\s._\-]?audio)(?:$|[\s._\-\]\)/])", re.IGNORECASE
        ),
    ),
    ("wav", re.compile(r"(?:^|[\s._\-\[\(])(?:wav|wave|aiff)(?:$|[\s._\-\]\)/])", re.IGNORECASE)),
    (
        "ogg_vorbis",
        re.compile(r"(?:^|[\s._\-\[\(])(?:ogg|vorbis|opus)(?:$|[\s._\-\]\)/])", re.IGNORECASE),
    ),
    (
        "aac_256",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:aac[\s._\-]?256|aac|m4a|itunes[\s._\-]?plus)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "mp3_320",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:mp3[\s._\-]?320|320[\s._\-]?kbps|cbr[\s._\-]?320|320k)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "mp3_v0",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:mp3[\s._\-]?v0|v0[\s._\-]?\(vbr\)|v0|vbr[\s._\-]?v0)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "mp3_v2",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:mp3[\s._\-]?v2|v2[\s._\-]?\(vbr\)|v2|vbr[\s._\-]?v2)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "mp3_192",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:mp3[\s._\-]?192|192[\s._\-]?kbps|192k|mp3[\s._\-]?128|128[\s._\-]?kbps)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
)
_MP3_GENERIC_RE = re.compile(r"(?:^|[\s._\-\[\(])mp3(?:$|[\s._\-\]\)/])", re.IGNORECASE)

_SOURCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SACD", re.compile(r"(?:^|[\s._\-\[\(])sacd(?:$|[\s._\-\]\)/])", re.IGNORECASE)),
    (
        "Vinyl",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:vinyl|lp|2lp|2xlp|3lp|7inch|12inch|12\")(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "WEB",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:web[\s._\-]?flac|web[\s._\-]?dl|webrip|web|qobuz|tidal|bandcamp|deezer|digital)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "CD",
        re.compile(
            r"(?:^|[\s._\-\[\(])(?:cd|cdrip|cd[\s._\-]?flac|cdda|2cd|3cd|4cd|\dxcd|cds|cdm)(?:$|[\s._\-\]\)/])",
            re.IGNORECASE,
        ),
    ),
    (
        "DAT",
        re.compile(r"(?:^|[\s._\-\[\(])(?:dat|cassette|tape)(?:$|[\s._\-\]\)/])", re.IGNORECASE),
    ),
)

_EDITION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Deluxe", re.compile(r"\bdeluxe(?:\s+edition)?\b", re.IGNORECASE)),
    ("Remaster", re.compile(r"\bremaster(?:ed)?\b", re.IGNORECASE)),
    ("Bonus Tracks", re.compile(r"\bbonus(?:\s+tracks?|\s+disc|\s+edition)?\b", re.IGNORECASE)),
    (
        "Japanese Edition",
        re.compile(r"\b(?:japan(?:ese)?|jpn)\s*(?:edition|bonus|import)?\b", re.IGNORECASE),
    ),
    (
        "Anniversary",
        re.compile(r"\b(?:\d{1,2}(?:th|st|nd|rd)\s+)?anniversary(?:\s+edition)?\b", re.IGNORECASE),
    ),
    ("Expanded", re.compile(r"\bexpanded(?:\s+edition)?\b", re.IGNORECASE)),
    ("Special Edition", re.compile(r"\bspecial\s+edition\b", re.IGNORECASE)),
    ("Limited Edition", re.compile(r"\blimited\s+edition\b", re.IGNORECASE)),
    ("Reissue", re.compile(r"\breissue\b", re.IGNORECASE)),
    ("Box Set", re.compile(r"\bbox\s*set\b", re.IGNORECASE)),
)

_MULTI_DISC_RE = re.compile(
    r"(?:^|[\s._\-\[\(])(?:(?P<num>[2-9]|1[0-9])\s*x?\s*(?:cd|lp|disc|vinyl)|"
    r"disc\s*1\s*[\-\s]\s*(?P<range_end>[2-9])|double\s+(?:cd|lp|album))(?:$|[\s._\-\]\)/])",
    re.IGNORECASE,
)

_YEAR_RE = re.compile(r"(?:^|[\s._\-\(\[])((?:19|20)\d{2})(?:$|[\s._\-\)\]])")
_SCENE_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,20})(?:\.[a-z0-9]{2,4})?$")
_VA_PREFIX_RE = re.compile(r"^(?:va|v\.a\.|various[\s._]+artists)\b", re.IGNORECASE)

_NON_GROUP_SUFFIXES: frozenset[str] = frozenset(
    {
        "flac",
        "mp3",
        "alac",
        "ape",
        "wav",
        "ogg",
        "aac",
        "web",
        "cd",
        "vinyl",
        "sacd",
        "v0",
        "v2",
        "320",
        "192",
        "256",
        "24bit",
        "16bit",
        "96khz",
        "44khz",
        "48khz",
        "deluxe",
        "remastered",
        "remaster",
        "ost",
        "ep",
        "lp",
        "cd1",
        "cd2",
    }
)

_NOISE_STRIP_RE = re.compile(
    r"[\[\(][^\]\)]*(?:flac|mp3|alac|ape|wav|ogg|aac|v0|v2|320|192|256|web|cd|vinyl|sacd|"
    r"24bit|16bit|khz|lossless|deluxe|remaster|bonus|edition|reissue|2cd|3cd|2xlp)[^\]\)]*[\]\)]",
    re.IGNORECASE,
)

_STOP_TOKEN_RE = re.compile(
    r"^(?:web|cd|cdrip|vinyl|sacd|flac|mp3|alac|ape|wav|ogg|vorbis|aac|v0|v2|320|192|256|"
    r"24bit|16bit|hi-?res|lossless|\d+x?cd|\d+x?lp|(?:19|20)\d{2}|ep|lp|ost|bootleg|promo|"
    r"repack|proper|retail|internal|limited|reissue|remastered|remaster|deluxe|bonus|japan|jpn)$",
    re.IGNORECASE,
)


def _detect_quality(title: str) -> tuple[str, int | None, int | None]:
    has_24bit = bool(_BIT_DEPTH_24_RE.search(title))
    has_16bit = bool(_BIT_DEPTH_16_RE.search(title))
    bit_depth: int | None = 24 if has_24bit else (16 if has_16bit else None)

    sample_rate_hz: int | None = None
    sr_m = _SAMPLE_RATE_RE.search(title)
    if sr_m:
        raw_khz = sr_m.group(1) or sr_m.group(2)
        if raw_khz:
            sample_rate_hz = round(float(raw_khz) * 1000)

    for fmt_key, pattern in _FORMAT_PATTERNS:
        if pattern.search(title):
            if fmt_key == "flac":
                if has_24bit:
                    return ("flac_24bit", 24, sample_rate_hz or 96000)
                return ("flac_16bit", bit_depth or 16, sample_rate_hz or 44100)
            if fmt_key in {"alac", "ape", "wav"}:
                return (fmt_key, bit_depth or 16, sample_rate_hz or 44100)
            return (fmt_key, None, sample_rate_hz)

    if _MP3_GENERIC_RE.search(title):
        # Default generic MP3 release without explicit bitrate to mp3_320 if CBR/HQ else mp3_192
        return ("mp3_320", None, sample_rate_hz)
    # 24bit-96kHz without explicit codec word implies Hi-Res FLAC
    if has_24bit:
        return ("flac_24bit", 24, sample_rate_hz or 96000)
    return ("mp3_320", None, sample_rate_hz)


def _detect_source(title: str) -> str:
    for source_name, pattern in _SOURCE_PATTERNS:
        if pattern.search(title):
            return source_name
    return ""


def _detect_editions(title: str) -> list[str]:
    found: list[str] = []
    for name, pattern in _EDITION_PATTERNS:
        if pattern.search(title):
            found.append(name)
    return found


def _detect_disc_count(title: str) -> int:
    m = _MULTI_DISC_RE.search(title)
    if not m:
        return 1
    if m.group("num"):
        return max(1, int(m.group("num")))
    if m.group("range_end"):
        return max(1, int(m.group("range_end")))
    return 2


def _extract_release_group(title: str) -> str | None:
    # Scene releases end with -GROUP (no brackets around group)
    cleaned = title.strip()
    if cleaned.endswith(("]", ")")):
        return None
    m = _SCENE_GROUP_RE.search(cleaned)
    if not m:
        return None
    candidate = m.group(1)
    if candidate.lower() in _NON_GROUP_SUFFIXES or candidate.isdigit():
        return None
    # Verify scene-like hyphenation or uppercase group convention
    if "-" in cleaned[: -len(candidate) - 1]:
        return candidate
    return None


def _clean_segment(text: str) -> str:
    s = text.replace("_", " ").strip(" -._[]()")
    s = re.sub(r"\s+", " ", s)
    return s


def _split_artist_album(title: str, release_group: str | None) -> tuple[str, str, int | None]:
    working = title.strip()
    if release_group and working.endswith(f"-{release_group}"):
        working = working[: -(len(release_group) + 1)]

    # Extract year
    years = [int(y) for y in _YEAR_RE.findall(working)]
    year = years[-1] if years else None

    # Standard spaced separator: "Artist - Album ..."
    if " - " in working:
        left, right = working.split(" - ", 1)
        artist = _clean_segment(left)
        # Strip technical bracketed blocks & trailing year from album portion
        right_clean = _NOISE_STRIP_RE.sub(" ", right)
        right_clean = re.sub(r"[\(\[]\s*(?:19|20)\d{2}\s*[\)\]]", " ", right_clean)
        # Remove trailing standalone quality/source tokens after album
        tokens = right_clean.split()
        while tokens and _STOP_TOKEN_RE.match(tokens[-1].strip("()[].,")):
            tokens.pop()
        album = _clean_segment(" ".join(tokens))
        return (artist, album, year)

    # Scene hyphenated format: "Artist-Album-WEB-FLAC-2023"
    parts = [p for p in working.split("-") if p.strip()]
    if len(parts) >= 2:
        artist = _clean_segment(parts[0])
        album_parts: list[str] = []
        for p in parts[1:]:
            p_clean = p.strip("()[]_")
            if _STOP_TOKEN_RE.match(p_clean):
                break
            if re.match(
                r"^(?:WEB|CD|FLAC|MP3|ALAC|APE|WAV|OGG|AAC|VINYL|SACD|24BIT|16BIT|V0|V2|320)",
                p_clean,
                re.IGNORECASE,
            ):
                break
            album_parts.append(p)
        album = _clean_segment(" ".join(album_parts)) if album_parts else _clean_segment(parts[1])
        return (artist, album, year)

    cleaned = _clean_segment(_NOISE_STRIP_RE.sub(" ", working))
    return ("", cleaned, year)


class MusicMediaParser:
    """Music release title parser conforming to `core.decisions.parser.MediaParser`."""

    media_type: MediaType = "music"

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        _ = categories
        release_title = title
        quality_id, bit_depth, sample_rate_hz = _detect_quality(release_title)
        quality_title = QUALITY_TITLES.get(quality_id, quality_id)
        source_type = _detect_source(release_title)
        editions = _detect_editions(release_title)
        disc_count = _detect_disc_count(release_title)
        release_group = _extract_release_group(release_title)
        artist, album, year = _split_artist_album(release_title, release_group)
        is_va = bool(_VA_PREFIX_RE.match(artist or release_title))
        if is_va and artist.lower() in {"va", "v.a.", "v.a", "various artists"}:
            artist = "Various Artists"

        is_lossless = quality_id in LOSSLESS_QUALITY_IDS
        normalized_title = (
            " ".join(part for part in (artist, album) if part).strip() or release_title.strip()
        )
        extra: dict[str, Any] = {
            "artist": artist,
            "album": album,
            "is_lossless": is_lossless,
            "bit_depth": bit_depth,
            "sample_rate_hz": sample_rate_hz,
            "source_type": source_type,
            "edition_tags": editions,
            "disc_count": disc_count,
            "is_various_artists": is_va,
        }
        return ParsedReleaseInfo(
            raw_title=release_title,
            media_type="music",
            normalized_title=normalized_title,
            year=year,
            quality_id=quality_id,
            quality_title=quality_title,
            source=source_type.lower() if source_type else None,
            codec=quality_id.split("_")[0],
            edition=" ".join(editions) if editions else None,
            release_group=release_group,
            language="english",
            is_proper=bool(re.search(r"\bproper\b", release_title, re.IGNORECASE)),
            is_repack=bool(re.search(r"\brepack\b", release_title, re.IGNORECASE)),
            extra_tokens=extra,
        )

    def parse(self, release_title: str) -> ParsedReleaseInfo:
        return self.parse_release(release_title)

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        _ = expected_external_ids
        if not expected_title:
            return (True, None)

        cand_full = normalize_search_text(parsed.normalized_title)
        cand_album = normalize_search_text(str(parsed.extra_tokens.get("album") or ""))
        exp_norm = normalize_search_text(expected_title)
        if not exp_norm:
            return (True, None)

        if exp_norm in cand_full or (
            cand_album and (exp_norm in cand_album or cand_album in exp_norm)
        ):
            matched_title = True
        else:
            sim_full = SequenceMatcher(None, exp_norm, cand_full).ratio()
            sim_album = SequenceMatcher(None, exp_norm, cand_album).ratio() if cand_album else 0.0
            matched_title = max(sim_full, sim_album) >= 0.60

        if not matched_title:
            return (
                False,
                f"Release title '{parsed.normalized_title}' does not match expected "
                f"'{expected_title}'",
            )
        if (
            expected_year is not None
            and parsed.year is not None
            and abs(parsed.year - expected_year) > 2
        ):
            editions = [str(e).lower() for e in (parsed.extra_tokens.get("edition_tags") or [])]
            if not any(
                e in {"remaster", "anniversary", "reissue", "deluxe", "expanded"} for e in editions
            ):
                return (
                    False,
                    f"Release year {parsed.year} differs from expected {expected_year}",
                )
        return (True, None)
