"""Pluggable MediaParser protocol & baseline domain parser (FR-003)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Protocol, runtime_checkable

from media_harvester.core.config import MediaType
from media_harvester.core.decisions.defaults import STARTER_QUALITY_DEFINITIONS
from media_harvester.core.decisions.models import ParsedReleaseInfo

_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_YEAR_RE = re.compile(r"(?:^|[\s.\-_(\[])((?:19|20)\d{2})(?:$|[\s.\-_)\]])")
_GROUP_RE = re.compile(r"-([A-Za-z0-9]{2,24})(?:\.[A-Za-z0-9]{2,5})?$")
_SEASON_EP_RE = re.compile(r"\bS(\d{1,2})E(\d{1,3})\b", re.IGNORECASE)
_PROPER_RE = re.compile(r"\bPROPER\b", re.IGNORECASE)
_REPACK_RE = re.compile(r"\b(?:REPACK|RERIP)\b", re.IGNORECASE)

_EDITION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bdirector['\u2019]?s[\s._-]*cut\b", re.IGNORECASE), "Director's Cut"),
    (re.compile(r"\bextended(?:[\s._-]*(?:edition|cut))?\b", re.IGNORECASE), "Extended"),
    (re.compile(r"\bimax\b", re.IGNORECASE), "IMAX"),
    (re.compile(r"\bunrated\b", re.IGNORECASE), "Unrated"),
    (re.compile(r"\bunabridged\b", re.IGNORECASE), "Unabridged"),
    (re.compile(r"\bremastered\b", re.IGNORECASE), "Remastered"),
)


def normalize_search_text(text: str) -> str:
    return _NON_ALNUM_RE.sub(" ", text.lower()).strip()


@runtime_checkable
class MediaParser(Protocol):
    """Domain-specific release title parser hook implemented by Media Modules (006-010)."""

    media_type: MediaType

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        """Deterministically parse a release title into canonical quality and trait tokens."""
        ...

    def matches_target(
        self,
        parsed: ParsedReleaseInfo,
        *,
        expected_title: str | None = None,
        expected_year: int | None = None,
        expected_external_ids: Mapping[str, str] | None = None,
    ) -> tuple[bool, str | None]:
        """Return (is_match, mismatch_reason) for EntityMatchSpecification."""
        ...


class BaselineMediaParser:
    """Working deterministic starter parser covering all 5 media domains."""

    def __init__(self, media_type: MediaType) -> None:
        self.media_type: MediaType = media_type
        self._quality_titles: dict[str, str] = {
            qd.quality_id: qd.title for qd in STARTER_QUALITY_DEFINITIONS[media_type]
        }

    def _detect_video_quality(
        self, lower: str
    ) -> tuple[str, str | None, str | None, str | None]:
        res: str | None = None
        if "2160p" in lower or "4k" in lower or "uhd" in lower:
            res = "2160p"
        elif "1080p" in lower:
            res = "1080p"
        elif "720p" in lower:
            res = "720p"

        modifier: str | None = None
        if re.search(r"\b(?:cam|hdcam|ts|telesync|hdts)\b", lower):
            return ("cam" if self.media_type == "movies" else "sdtv", "cam", res, "cam")
        if "remux" in lower:
            modifier = "remux"
            if res == "2160p":
                return (
                    "remux_2160p" if "remux_2160p" in self._quality_titles else "bluray_2160p",
                    "bluray",
                    "2160p",
                    modifier,
                )
            return (
                "remux_1080p" if "remux_1080p" in self._quality_titles else "bluray_1080p",
                "bluray",
                "1080p",
                modifier,
            )

        is_bluray = bool(re.search(r"\b(?:blu[\s._-]?ray|bdrip|brrip)\b", lower))
        is_web = bool(re.search(r"\b(?:web[\s._-]?dl|web[\s._-]?rip|web)\b", lower))
        source = "bluray" if is_bluray else ("webdl" if is_web else "tv")

        if res == "2160p":
            qid = "bluray_2160p" if is_bluray else "webdl_2160p"
            return (qid, source, res, modifier)
        if res == "1080p":
            qid = "bluray_1080p" if is_bluray else "webdl_1080p"
            return (qid, source, res, modifier)
        if res == "720p":
            qid = "bluray_720p" if is_bluray else "webdl_720p"
            return (qid, source, res, modifier)
        return ("sdtv", source, "480p", modifier)

    def _detect_audio_quality(
        self, lower: str
    ) -> tuple[str, str | None, str | None, str | None]:
        if "flac" in lower:
            if self.media_type == "audiobooks":
                return ("flac_audiobook", "flac", None, "lossless")
            if re.search(r"\b24[\s._-]?bit\b", lower):
                return ("flac_24bit", "flac", None, "24bit")
            return ("flac_16bit", "flac", None, "16bit")
        if "m4b" in lower or "aac" in lower:
            if self.media_type == "audiobooks":
                return ("m4b_hq", "m4b", None, None)
            return ("mp3_320", "aac", None, None)
        if "320" in lower:
            return ("mp3_320", "mp3", None, "320kbps")
        if "192" in lower and self.media_type == "music":
            return ("mp3_192", "mp3", None, "192kbps")
        if "128" in lower and self.media_type == "audiobooks":
            return ("mp3_128", "mp3", None, "128kbps")
        if "64" in lower and self.media_type == "audiobooks":
            return ("mp3_64", "mp3", None, "64kbps")
        if "mp3" in lower:
            return ("mp3_320" if self.media_type == "music" else "mp3_128", "mp3", None, None)
        return ("unknown", None, None, None)

    def _detect_book_quality(
        self, lower: str
    ) -> tuple[str, str | None, str | None, str | None]:
        if "epub" in lower:
            return ("epub", "epub", None, None)
        if "azw3" in lower:
            return ("azw3", "azw3", None, None)
        if "mobi" in lower:
            return ("mobi", "mobi", None, None)
        if "cbz" in lower or "cbr" in lower:
            return ("cbz", "cbz", None, None)
        if "pdf" in lower:
            return ("pdf", "pdf", None, None)
        return ("unknown", None, None, None)

    def _detect_codec(self, lower: str) -> str | None:
        if re.search(r"\b(?:x265|h\.?265|hevc)\b", lower):
            return "x265"
        if re.search(r"\b(?:x264|h\.?264|avc)\b", lower):
            return "x264"
        if re.search(r"\bav1\b", lower):
            return "av1"
        if "flac" in lower:
            return "flac"
        if "m4b" in lower or "aac" in lower:
            return "aac"
        if "mp3" in lower:
            return "mp3"
        if "epub" in lower:
            return "epub"
        return None

    def parse_release(
        self,
        title: str,
        *,
        categories: Sequence[str] = (),
    ) -> ParsedReleaseInfo:
        raw = title.strip()
        lower = raw.lower()
        norm = normalize_search_text(raw)

        if self.media_type in ("movies", "tv"):
            qid, source, res, modifier = self._detect_video_quality(lower)
        elif self.media_type in ("audiobooks", "music"):
            qid, source, res, modifier = self._detect_audio_quality(lower)
        else:
            qid, source, res, modifier = self._detect_book_quality(lower)

        q_title = self._quality_titles.get(qid, "Unknown")
        year_match = _YEAR_RE.search(raw)
        year = int(year_match.group(1)) if year_match else None

        group_match = _GROUP_RE.search(raw)
        group = group_match.group(1) if group_match else None

        edition: str | None = None
        for pat, label in _EDITION_PATTERNS:
            if pat.search(raw):
                edition = label
                break

        extra_tokens: dict[str, object] = {}
        se_match = _SEASON_EP_RE.search(raw)
        if se_match:
            extra_tokens["Season"] = int(se_match.group(1))
            extra_tokens["Episode"] = int(se_match.group(2))

        language = "english"
        if re.search(r"\b(?:french|vff|truefrench)\b", lower):
            language = "french"
        elif re.search(r"\b(?:german|deutsch)\b", lower):
            language = "german"
        elif re.search(r"\b(?:spanish|espanol|latino)\b", lower):
            language = "spanish"
        elif re.search(r"\b(?:multi)\b", lower):
            language = "multi"

        return ParsedReleaseInfo(
            media_type=self.media_type,
            raw_title=raw,
            normalized_title=norm,
            quality_id=qid,
            quality_title=q_title,
            source=source,
            resolution=res,
            codec=self._detect_codec(lower),
            edition=edition,
            release_group=group,
            language=language,
            year=year,
            is_proper=bool(_PROPER_RE.search(raw)),
            is_repack=bool(_REPACK_RE.search(raw)),
            quality_modifier=modifier,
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
        if expected_title and expected_title.strip():
            wanted_tokens = [
                tok
                for tok in normalize_search_text(expected_title).split()
                if len(tok) > 1 or tok.isdigit()
            ]
            haystack = set(parsed.normalized_title.split())
            if wanted_tokens:
                missing = [tok for tok in wanted_tokens if tok not in haystack]
                if missing:
                    return (
                        False,
                        f"Release title does not match expected title '{expected_title}'.",
                    )

        if (
            expected_year is not None
            and parsed.year is not None
            and abs(parsed.year - expected_year) > 1
        ):
            return (
                False,
                f"Release year {parsed.year} does not match expected year {expected_year}.",
            )

        return (True, None)
