"""Books Release Parser (`FR-004`, `SC-001`, `Q3`).

Parses real-world Torrent and Usenet eBook & comic release titles:
- Formats: `EPUB`, `KEPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `DJVU`, `FB2`, `TXT`, `RTF`
- Retail vs. Scan/OCR indicators
- Explicit language detection with `extra_tokens["language_explicit"]` (`Q3`)
- ISBN-10/ISBN-13 extraction
- Omnibus / Box Set / Trilogy / Anthology detection
- 100% explicit rejection of Audiobook-only releases (`M4B`, `MP3 Audiobook`, `Unabridged`,
  `Narrated by`, `Read by`, category `3030`)
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.models import ParsedReleaseInfo
from media_harvester.core.decisions.parser import normalize_search_text
from media_harvester.core.decisions.specifications import canonicalize_language
from media_harvester.media.books.monitoring import normalize_isbn10, normalize_isbn13

_AUDIOBOOK_EXPLICIT_RE = re.compile(
    r"(?:\baudiobook(?:s)?\b|\baudio[\s._-]+book\b|\bunabridged\b|\babridged[\s._-]+audio\b|"
    r"\bm4b\b|\bnarrated[\s._-]+by\b|\bread[\s._-]+by\b|\baudible\b|\bmp3[\s._-]*(?:\d{2,3}k(?:bps)?|vbr|cbr|audio)\b|"
    r"\b(?:64|96|128|192|256|320)\s*kbps\b|\bchaptered[\s._-]+m4[ab]\b)",
    re.IGNORECASE,
)
_AUDIO_EXT_RE = re.compile(r"\b(?:m4b|m4a|mp3|flac|ogg|opus|aac)\b", re.IGNORECASE)

# Format matchers ordered by specificity / preference when multi-format titles appear
_FORMAT_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\bkepub\b", re.IGNORECASE), "kepub", "KEPUB"),
    (re.compile(r"\bepub\b", re.IGNORECASE), "epub", "EPUB"),
    (re.compile(r"\bazw3\b|\bkf8\b|\bkindle[\s._-]*azw3\b", re.IGNORECASE), "azw3", "AZW3"),
    (re.compile(r"\bmobi\b|\bprc\b", re.IGNORECASE), "mobi", "MOBI"),
    (re.compile(r"\bcbz\b", re.IGNORECASE), "cbz", "CBZ"),
    (re.compile(r"\bcbr\b", re.IGNORECASE), "cbr", "CBR"),
    (re.compile(r"\bfb2\b", re.IGNORECASE), "fb2", "FB2"),
    (re.compile(r"\bdjvu\b", re.IGNORECASE), "djvu", "DJVU"),
    (re.compile(r"\bpdf\b", re.IGNORECASE), "pdf", "PDF"),
    (re.compile(r"\b(?:txt|rtf)\b", re.IGNORECASE), "txt_rtf", "TXT/RTF"),
)

_RETAIL_RE = re.compile(r"\b(?:retail|true[\s._-]*retail|publisher[\s._-]*epub)\b", re.IGNORECASE)
_SCAN_RE = re.compile(r"\b(?:scan|scanned|ocr|raw[\s._-]*scan|c2c)\b", re.IGNORECASE)
_OMNIBUS_RE = re.compile(
    r"\b(?:omnibus|box(?:ed)?[\s._-]*set|books?[\s._-]*\d+\s*[-\u2013to]+\s*\d+|"
    r"trilogy|complete[\s._-]*series|anthology|collection|vol(?:ume)?s?[\s._-]*\d+\s*[-\u2013]\s*\d+)\b",
    re.IGNORECASE,
)
_EDITION_RE = re.compile(
    r"\b(\d+(?:st|nd|rd|th)[\s._-]+ed(?:ition)?|revised(?:[\s._-]+ed(?:ition)?)?|"
    r"illustrated|deluxe(?:[\s._-]+ed(?:ition)?)?|collector['\u2019]?s[\s._-]+ed(?:ition)?|"
    r"annotated|special[\s._-]+ed(?:ition)?)\b",
    re.IGNORECASE,
)
_YEAR_RE = re.compile(r"(?:^|[\s.\-_(\[])((?:18|19|20)\d{2})(?:$|[\s.\-_)\]])")
_ISBN13_RE = re.compile(r"\b(97[89][-\s]?\d[-\s]?\d{2,7}[-\s]?\d{1,6}[-\s]?\d)\b")
_ISBN10_RE = re.compile(r"\bISBN[\s:-]*([0-9][0-9\-\s]{8,11}[0-9Xx])\b", re.IGNORECASE)
_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,24})(?:\.[a-z0-9]{2,5})?$")
_PROPER_RE = re.compile(r"\bPROPER\b", re.IGNORECASE)
_REPACK_RE = re.compile(r"\b(?:REPACK|RERIP)\b", re.IGNORECASE)

# Explicit language markers in brackets/parens or standalone words
_EXPLICIT_LANG_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:spanish|espa[nñ]ol|castellano)\b|[\[(]\s*(?:es|esp|spa)\s*[\])]", re.IGNORECASE
        ),
        "es",
    ),
    (re.compile(r"\b(?:german|deutsch)\b|[\[(]\s*(?:de|ger|deu)\s*[\])]", re.IGNORECASE), "de"),
    (re.compile(r"\b(?:french|fran[cç]ais)\b|[\[(]\s*(?:fr|fre|fra)\s*[\])]", re.IGNORECASE), "fr"),
    (re.compile(r"\b(?:italian|italiano)\b|[\[(]\s*(?:it|ita)\s*[\])]", re.IGNORECASE), "it"),
    (
        re.compile(
            r"\b(?:portuguese|portugu[eê]s)\b|[\[(]\s*(?:pt|por|pt-br)\s*[\])]", re.IGNORECASE
        ),
        "pt",
    ),
    (re.compile(r"\b(?:russian)\b|[\[(]\s*(?:ru|rus)\s*[\])]", re.IGNORECASE), "ru"),
    (re.compile(r"\b(?:japanese)\b|[\[(]\s*(?:ja|jp|jpn)\s*[\])]", re.IGNORECASE), "ja"),
    (re.compile(r"\b(?:chinese)\b|[\[(]\s*(?:zh|chs|cht|zho)\s*[\])]", re.IGNORECASE), "zh"),
    (re.compile(r"\b(?:dutch|nederlands)\b|[\[(]\s*(?:nl|dut|nld)\s*[\])]", re.IGNORECASE), "nl"),
    (re.compile(r"\b(?:polish|polski)\b|[\[(]\s*(?:pl|pol)\s*[\])]", re.IGNORECASE), "pl"),
    (re.compile(r"\b(?:swedish|svenska)\b|[\[(]\s*(?:sv|swe)\s*[\])]", re.IGNORECASE), "sv"),
    (re.compile(r"\b(?:korean)\b|[\[(]\s*(?:ko|kor)\s*[\])]", re.IGNORECASE), "ko"),
    (re.compile(r"\b(?:english)\b|[\[(]\s*(?:en|eng)\s*[\])]", re.IGNORECASE), "en"),
)

_STRIP_FOR_TITLE_RE = re.compile(
    r"[\[(][^\])]*[\])]"
    r"|\b(?:epub|kepub|azw3|kf8|mobi|pdf|cbz|cbr|djvu|fb2|txt|rtf|ebook|e-book|retail|scan|ocr|proper|repack)\b"
    r"|\bISBN[\s:-]*[0-9Xx\-]+\b",
    re.IGNORECASE,
)


def _extract_book_formats(title: str) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for pat, qid, qtitle in _FORMAT_PATTERNS:
        if pat.search(title):
            found.append((qid, qtitle))
    return found


def _detect_language(title: str) -> tuple[str, bool]:
    for pat, code in _EXPLICIT_LANG_PATTERNS:
        if pat.search(title):
            return (code, True)
    return ("en", False)


def _extract_isbn(title: str) -> str | None:
    m13 = _ISBN13_RE.search(title)
    if m13:
        norm = normalize_isbn13(m13.group(1))
        if norm:
            return norm
    m10 = _ISBN10_RE.search(title)
    if m10:
        norm13 = normalize_isbn13(m10.group(1))
        if norm13:
            return norm13
        return normalize_isbn10(m10.group(1))
    return None


def _split_author_and_title(raw_title: str) -> tuple[str | None, str]:
    cleaned = _STRIP_FOR_TITLE_RE.sub(" ", raw_title)
    cleaned = re.sub(
        r"\.(?:epub|kepub|azw3|mobi|pdf|cbz|cbr|djvu|fb2|txt|rtf)$",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s*-\s*[A-Za-z0-9]{2,18}$", "", cleaned)
    cleaned = re.sub(r"[_]+", " ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" -.")

    if " - " in cleaned:
        parts = [p.strip() for p in cleaned.split(" - ") if p.strip()]
        if len(parts) >= 2:
            return (parts[0], parts[1])
    if " by " in cleaned.lower():
        idx = cleaned.lower().rfind(" by ")
        title_part = cleaned[:idx].strip(" -.")
        author_part = cleaned[idx + 4 :].strip(" -.")
        if title_part and author_part:
            return (author_part, title_part)
    return (None, cleaned)


class BooksMediaParser:
    """Domain `MediaParser` for Books (`010-media-books`)."""

    media_type: MediaType = "books"

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        cats = {str(c).strip() for c in categories}
        formats = _extract_book_formats(title)

        # Strict 100% Audiobook rejection (`SC-001`)
        is_audio_cat = "3030" in cats and not ({"7000", "7020", "7030"} & cats)
        has_explicit_audio = bool(_AUDIOBOOK_EXPLICIT_RE.search(title))
        has_audio_ext_only = bool(_AUDIO_EXT_RE.search(title)) and not formats
        is_audiobook = is_audio_cat or has_explicit_audio or has_audio_ext_only

        lang_code, lang_explicit = _detect_language(title)
        _, lang_display = canonicalize_language(lang_code)
        isbn = _extract_isbn(title)
        is_retail = bool(_RETAIL_RE.search(title))
        is_scan = bool(_SCAN_RE.search(title))
        is_omnibus = bool(_OMNIBUS_RE.search(title))
        ed_match = _EDITION_RE.search(title)
        edition = ed_match.group(1).strip() if ed_match else None

        year: int | None = None
        for ym in _YEAR_RE.finditer(title):
            cand_yr = int(ym.group(1))
            if 1850 <= cand_yr <= 2100:
                year = cand_yr
                break

        group_match = _GROUP_RE.search(title.strip())
        release_group: str | None = None
        if group_match:
            g = group_match.group(1)
            if g.lower() not in {
                "epub",
                "kepub",
                "azw3",
                "mobi",
                "pdf",
                "cbz",
                "cbr",
                "djvu",
                "fb2",
                "txt",
                "rtf",
                "retail",
                "scan",
                "english",
                "spanish",
                "german",
                "french",
            }:
                release_group = g

        author_hint, title_hint = _split_author_and_title(title)

        if is_audiobook:
            quality_id = "audiobook_rejected"
            quality_title = "Audiobook (Rejected)"
            codec: str | None = "audio"
        elif formats:
            quality_id, quality_title = formats[0]
            codec = quality_id
        else:
            quality_id = "unknown"
            quality_title = "Unknown"
            codec = None

        source = "retail" if is_retail else ("scan" if is_scan else "ebook")
        extra_tokens: dict[str, Any] = {
            "is_audiobook": is_audiobook,
            "formats": [qid for qid, _ in formats],
            "is_retail": is_retail,
            "is_scan": is_scan,
            "is_omnibus": is_omnibus,
            "isbn": isbn,
            "author_hint": author_hint,
            "title_hint": title_hint,
            "language_code": lang_code,
            "language_display": lang_display,
            "language_explicit": lang_explicit,
        }

        return ParsedReleaseInfo(
            media_type="books",
            raw_title=title,
            normalized_title=normalize_search_text(title_hint or title),
            quality_id=quality_id,
            quality_title=quality_title,
            source=source,
            resolution=None,
            codec=codec,
            edition=edition,
            release_group=release_group,
            language=lang_code,
            year=year,
            is_proper=bool(_PROPER_RE.search(title)),
            is_repack=bool(_REPACK_RE.search(title)),
            quality_modifier="retail" if is_retail else ("scan" if is_scan else None),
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
        if parsed.extra_tokens.get("is_audiobook"):
            return (False, "Audiobook release rejected by Books parser.")

        ext_ids = expected_external_ids or {}
        # Reject omnibus/box sets for non-omnibus target books
        target_is_omnibus = ext_ids.get("is_omnibus", "false").lower() == "true"
        if parsed.extra_tokens.get("is_omnibus") and not target_is_omnibus:
            return (False, "Omnibus / Box Set release cannot auto-match a single book.")

        # Direct ISBN match shortcuts fuzzy title checks
        parsed_isbn = parsed.extra_tokens.get("isbn")
        expected_isbns = {v for k, v in ext_ids.items() if k in ("isbn13", "isbn10", "isbn") and v}
        if parsed_isbn and expected_isbns:
            if parsed_isbn in expected_isbns:
                return (True, None)
            return (False, f"Release ISBN {parsed_isbn} does not match target book ISBN.")

        raw_norm = normalize_search_text(parsed.raw_title)

        if expected_title:
            exp_norm = normalize_search_text(expected_title)
            exp_tokens = {t for t in exp_norm.split() if len(t) >= 2}
            if exp_tokens:
                title_overlap = sum(1 for t in exp_tokens if t in raw_norm.split())
                ratio = title_overlap / len(exp_tokens)
                if exp_norm not in raw_norm and ratio < 0.6:
                    return (
                        False,
                        f"Release title does not match expected book '{expected_title}'.",
                    )

        expected_author = ext_ids.get("author_name")
        if expected_author:
            author_tokens = [
                t for t in normalize_search_text(expected_author).split() if len(t) >= 3
            ]
            if author_tokens:
                # Require at least the author's surname (last token) when author hint is present
                surname = author_tokens[-1]
                if surname not in raw_norm and parsed.extra_tokens.get("author_hint"):
                    return (
                        False,
                        f"Release author does not match expected author '{expected_author}'.",
                    )

        return (True, None)
