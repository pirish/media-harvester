"""Audiobooks Release Parser (`007-media-audiobooks`, FR-003, SC-001).

Parses real-world audiobook release titles into format, bitrate tier, chaptered flag,
abridged/unabridged status, narrator hints, ASIN, series/book position, author, title,
year, language, and release group—with 100% rejection of eBook-only releases and
distinguishable non-audiobook music releases.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.downloads.blocklist import normalize_release_title

_EBOOK_ONLY_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{\|/])"
    r"(?:epub|azw3|azw|mobi|pdf|cbz|cbr|kfx|fb2|djvu|lit|ebook|e-book|retail[\s._-]?ebook)"
    r"(?:$|[\s._\-\]\)\}\|/,])",
    re.IGNORECASE,
)

_AUDIOBOOK_EXPLICIT_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{])"
    r"(?:m4b|audiobook|audio[\s._-]?book|unabridged|abridged|narrated[\s._-]?by|"
    r"read[\s._-]?by|audible|chaptered|chapters|full[\s._-]?cast)"
    r"(?:$|[\s._\-\]\)\}])",
    re.IGNORECASE,
)

_MUSIC_REJECT_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{])"
    r"(?:vinyl|24bit[\s._-]?(?:48|88|96|192)khz|cd[\s._-]?single|discography|"
    r"greatest[\s._-]?hits|web[\s._-]?flac[\s._-]?ep|ost|soundtrack|"
    r"bootleg|live[\s._-]?at[\s._-]?|remix[\s._-]?ep|single[\s._-]?cd|va[\s._-]-\s)"
    r"(?:$|[\s._\-\]\)\}])",
    re.IGNORECASE,
)

_FORMAT_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{\|/])"
    r"(?P<fmt>m4b|m4a|mp3|flac|opus|aac|ogg)"
    r"(?:$|[\s._\-\]\)\}\|/,])",
    re.IGNORECASE,
)

_BITRATE_RE = re.compile(
    r"(?:^|[\s._\-\[\(\{/@])(?P<br>32|48|56|64|80|96|112|128|160|192|224|256|320)"
    r"\s*(?:kbps|kbit/s|k\b|kb/s)",
    re.IGNORECASE,
)

_LOSSLESS_RE = re.compile(r"\b(?:lossless|flac|alac)\b", re.IGNORECASE)
_CHAPTERED_RE = re.compile(
    r"\b(?:chaptered|with[\s._-]?chapters|chapters|multi[\s._-]?chapter|chap)\b",
    re.IGNORECASE,
)
_UNABRIDGED_RE = re.compile(r"\bunabridged\b", re.IGNORECASE)
_ABRIDGED_RE = re.compile(r"(?<!un)\babridged\b", re.IGNORECASE)
_FULL_CAST_RE = re.compile(
    r"\b(?:full[\s._-]?cast|dramatized|graphic[\s._-]?audio)\b", re.IGNORECASE
)

_NARRATOR_RE = re.compile(
    r"(?:narrated[\s._-]?by|read[\s._-]?by|narrator[\s._-]*[:\-])\s*"
    r"(?P<narrator>[A-Za-z][A-Za-z .'\-&]{2,60}?)"
    r"(?=\s*(?:[\[\(\{\|]|,\s*(?:unabridged|abridged|m4b|mp3|flac|opus|aac|ogg|kbps|\d{4})|\s+-\s+|\s*$))",
    re.IGNORECASE,
)

_ASIN_TOKEN_RE = re.compile(r"\b(?P<asin>B[0-9A-Z]{9})\b")
_YEAR_TOKEN_RE = re.compile(r"(?<!\d)(?P<year>19\d{2}|20\d{2})(?!\d)")
_SERIES_POS_RE = re.compile(
    r"(?:book|vol(?:ume)?|part|#)\s*(?P<pos>\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_LANGUAGE_MAP: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:german|deutsch|ger)\b", re.IGNORECASE), "German"),
    (re.compile(r"\b(?:french|fran[cç]ais|fre)\b", re.IGNORECASE), "French"),
    (re.compile(r"\b(?:spanish|espa[nñ]ol|spa)\b", re.IGNORECASE), "Spanish"),
    (re.compile(r"\b(?:italian|italiano|ita)\b", re.IGNORECASE), "Italian"),
    (re.compile(r"\b(?:japanese|jpn)\b", re.IGNORECASE), "Japanese"),
    (re.compile(r"\b(?:english|eng)\b", re.IGNORECASE), "English"),
)
_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,20})(?:\.[A-Za-z0-9]{2,4})?$")
_TECH_STRIP_RE = re.compile(
    r"[\[\(\{][^\]\)\}]*"
    r"(?:m4b|m4a|mp3|flac|opus|aac|ogg|kbps|unabridged|abridged|audiobook|audio\s*book|"
    r"chaptered|chapters|audible|read\s*by|narrated\s*by|B[0-9A-Z]{9}|19\d{2}|20\d{2})"
    r"[^\]\)\}]*[\]\)\}]",
    re.IGNORECASE,
)
_TRAILING_NOISE_RE = re.compile(
    r"\b(?:audiobook|audio\s*book|unabridged|abridged|chaptered|chapters|m4b|m4a|mp3|flac|opus|"
    r"aac|ogg|lossless|retail|audible|full\s*cast|\d{2,3}\s*kbps|\d{2,3}k)\b.*$",
    re.IGNORECASE,
)


def _classify_quality(
    fmt: str | None,
    bitrate_kbps: int | None,
    *,
    is_chaptered: bool,
    is_lossless: bool,
) -> tuple[str, str, str]:
    """Return (quality_id, quality_title, bitrate_tier)."""
    if fmt == "FLAC" or is_lossless:
        return ("flac_audiobook", "FLAC-Lossless", "Lossless")
    if fmt == "M4B":
        tier = f"{bitrate_kbps}kbps" if bitrate_kbps else "128kbps"
        if is_chaptered:
            return ("m4b_chaptered", "M4B-Chaptered", tier)
        return ("m4b_hq", "M4B", tier)
    if fmt == "OPUS":
        tier = f"{bitrate_kbps}kbps" if bitrate_kbps else "64kbps"
        return ("opus", "OPUS", tier)
    if fmt in ("M4A", "AAC"):
        tier = f"{bitrate_kbps}kbps" if bitrate_kbps else "128kbps"
        return ("aac_m4a", "AAC-M4A", tier)
    if fmt == "OGG":
        tier = f"{bitrate_kbps}kbps" if bitrate_kbps else "128kbps"
        return ("ogg_vorbis", "OGG-Vorbis", tier)
    if fmt == "MP3":
        if bitrate_kbps is not None:
            if bitrate_kbps >= 256:
                return ("mp3_320", "MP3-320", "320kbps")
            if bitrate_kbps >= 160:
                return ("mp3_192", "MP3-192", "192kbps")
            if bitrate_kbps >= 96:
                return ("mp3_128", "MP3-128", "128kbps")
            return ("mp3_64", "MP3-64", "64kbps")
        return ("mp3_128", "MP3-128", "128kbps")
    # Fallback when explicit Audiobook marker exists without file format token
    if bitrate_kbps is not None:
        if bitrate_kbps >= 256:
            return ("mp3_320", "MP3-320", "320kbps")
        if bitrate_kbps >= 160:
            return ("mp3_192", "MP3-192", "192kbps")
        if bitrate_kbps >= 96:
            return ("mp3_128", "MP3-128", "128kbps")
        return ("mp3_64", "MP3-64", "64kbps")
    return ("mp3_128", "MP3-128", "128kbps")


def _extract_author_and_title(cleaned: str) -> tuple[str | None, str]:
    """Split `Author - Title` or `Author - Series 01 - Title` cleanly."""
    work = _TECH_STRIP_RE.sub(" ", cleaned)
    work = _NARRATOR_RE.sub(" ", work)
    work = _TRAILING_NOISE_RE.sub("", work)
    work = re.sub(r"[._]+", " ", work)
    work = re.sub(r"\s{2,}", " ", work).strip(" -|_,;:")
    if not work:
        return None, cleaned.strip()

    segments = [s.strip() for s in re.split(r"\s+-\s+", work) if s.strip()]
    if len(segments) >= 3:
        return segments[0], segments[-1]
    if len(segments) == 2:
        # Handle `Title by Author` or `Author - Title`
        return segments[0], segments[1]

    by_match = re.match(
        r"^(?P<title>.+?)\s+by\s+(?P<author>[A-Za-z][A-Za-z .'\-]{2,60})$", work, re.IGNORECASE
    )
    if by_match:
        return by_match.group("author").strip(), by_match.group("title").strip()

    return None, work


class AudiobooksMediaParser(MediaParser):
    """Domain release parser for `media_type="audiobooks"` (FR-003, SC-001)."""

    media_type = "audiobooks"

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        raw = title.strip()
        lower_cats = {str(c).strip() for c in categories}
        has_ebook_marker = bool(_EBOOK_ONLY_RE.search(raw))
        has_audio_explicit = bool(_AUDIOBOOK_EXPLICIT_RE.search(raw))
        fmt_match = _FORMAT_RE.search(raw)
        fmt = fmt_match.group("fmt").upper() if fmt_match else None

        # 100% eBook-only rejection: any eBook marker without explicit audio format/audiobook cues
        if has_ebook_marker and fmt is None and not has_audio_explicit:
            return ParsedReleaseInfo(
                media_type="audiobooks",
                raw_title=raw,
                normalized_title=normalize_release_title(raw),
                quality_id="rejected_ebook",
                quality_title="Rejected (eBook)",
                extra_tokens={"rejected_reason": "ebook_only"},
            )
        # Even if eBook + audiobook bundle has eBook-only category 7020 and no audio format
        if has_ebook_marker and fmt is None and ("7020" in lower_cats or "7000" in lower_cats):
            return ParsedReleaseInfo(
                media_type="audiobooks",
                raw_title=raw,
                normalized_title=normalize_release_title(raw),
                quality_id="rejected_ebook",
                quality_title="Rejected (eBook)",
                extra_tokens={"rejected_reason": "ebook_only"},
            )

        # Reject clearly distinguishable music releases (vinyl, 24bit/96kHz, singles, OST, etc.)
        if _MUSIC_REJECT_RE.search(raw) and not has_audio_explicit and fmt != "M4B":
            return ParsedReleaseInfo(
                media_type="audiobooks",
                raw_title=raw,
                normalized_title=normalize_release_title(raw),
                quality_id="rejected_music",
                quality_title="Rejected (Music)",
                extra_tokens={"rejected_reason": "music_release"},
            )

        br_match = _BITRATE_RE.search(raw)
        bitrate_kbps = int(br_match.group("br")) if br_match else None
        is_lossless = bool(_LOSSLESS_RE.search(raw))
        is_chaptered = bool(_CHAPTERED_RE.search(raw))
        is_unabridged = bool(_UNABRIDGED_RE.search(raw))
        is_abridged = bool(_ABRIDGED_RE.search(raw)) and not is_unabridged
        is_full_cast = bool(_FULL_CAST_RE.search(raw))

        quality_id, quality_title, bitrate_tier = _classify_quality(
            fmt,
            bitrate_kbps,
            is_chaptered=is_chaptered,
            is_lossless=is_lossless,
        )

        narrator_match = _NARRATOR_RE.search(raw)
        narrator = (
            re.sub(r"[._]+", " ", narrator_match.group("narrator")).strip(" -_,")
            if narrator_match
            else None
        )
        asin_match = _ASIN_TOKEN_RE.search(raw)
        asin = asin_match.group("asin").upper() if asin_match else None

        year_match = _YEAR_TOKEN_RE.search(raw)
        year = int(year_match.group("year")) if year_match else None

        series_pos_match = _SERIES_POS_RE.search(raw)
        series_position = series_pos_match.group("pos") if series_pos_match else None

        language = "English"
        for lang_re, lang_name in _LANGUAGE_MAP:
            if lang_re.search(raw):
                language = lang_name
                break

        group_match = _GROUP_RE.search(raw)
        release_group = group_match.group(1) if group_match else None
        if release_group and release_group.lower() in {
            "m4b",
            "mp3",
            "flac",
            "opus",
            "aac",
            "ogg",
            "m4a",
            "unabridged",
            "abridged",
            "audiobook",
            "chaptered",
        }:
            release_group = None

        author, parsed_title = _extract_author_and_title(raw)

        # Build Custom Format-friendly `edition` trait string (Finding U1)
        edition_traits: list[str] = []
        if is_full_cast:
            edition_traits.append("Full Cast")
        if is_abridged:
            edition_traits.append("Abridged")
        elif is_unabridged:
            edition_traits.append("Unabridged")
        if is_chaptered:
            edition_traits.append("Chaptered")
        edition_str = " ".join(edition_traits) if edition_traits else None

        external_ids: dict[str, str] = {}
        if asin:
            external_ids["asin"] = asin

        extra_tokens: dict[str, Any] = {
            "Format": fmt or ("FLAC" if is_lossless else "MP3"),
            "BitrateTier": bitrate_tier,
            "Chaptered": is_chaptered,
            "Abridged": is_abridged,
            "Unabridged": is_unabridged,
            "FullCast": is_full_cast,
        }
        if author:
            extra_tokens["Author"] = author
            extra_tokens["Author Name"] = author
        if narrator:
            extra_tokens["Narrator"] = narrator
        if asin:
            extra_tokens["ASIN"] = asin
        if series_position:
            extra_tokens["SeriesPosition"] = series_position
            extra_tokens["Series Position"] = series_position

        return ParsedReleaseInfo(
            media_type="audiobooks",
            raw_title=parsed_title or raw,
            normalized_title=normalize_release_title(parsed_title or raw),
            year=year,
            quality_id=quality_id,
            quality_title=quality_title,
            source=fmt or "AUDIOBOOK",
            codec=fmt or ("FLAC" if is_lossless else "MP3"),
            edition=edition_str,
            language=language,
            quality_modifier=bitrate_tier,
            release_group=release_group,
            extra_tokens=extra_tokens,
        )

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        if parsed.quality_id == "rejected_ebook":
            return False, "Rejected: release is an eBook (not an Audiobook)."
        if parsed.quality_id == "rejected_music":
            return False, "Rejected: release appears to be a Music album rather than an Audiobook."

        if expected_external_ids:
            exp_asin = expected_external_ids.get("asin")
            parsed_asin = str(parsed.extra_tokens.get("ASIN") or "").strip()
            if exp_asin and parsed_asin:
                if exp_asin.strip().upper() == parsed_asin.upper():
                    return True, None
                return False, f"ASIN mismatch: got {parsed_asin}, expected {exp_asin}."

        if not expected_title:
            return True, None

        exp_norm = normalize_release_title(expected_title)
        cand_norm = parsed.normalized_title or normalize_release_title(parsed.raw_title)
        if not exp_norm or not cand_norm:
            return True, None

        if exp_norm in cand_norm or cand_norm in exp_norm:
            return True, None

        exp_tokens = {t for t in exp_norm.split() if len(t) > 2}
        cand_tokens = set(cand_norm.split())
        if not exp_tokens:
            return True, None
        overlap = len(exp_tokens & cand_tokens) / len(exp_tokens)
        if overlap >= 0.6:
            return True, None

        return False, f"Audiobook title '{parsed.raw_title}' does not match '{expected_title}'."
