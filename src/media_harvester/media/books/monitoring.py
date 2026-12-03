"""Book Metadata Profile filtering, ISBN normalization & unowned re-evaluation (`FR-003`, `Q4`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

from media_harvester.core.decisions.specifications import canonicalize_language

_SUMMARY_RE = re.compile(
    r"\b(?:summary\s+of|study\s+guide|cliff\s*notes|spark\s*notes|workbook\s+for|"
    r"analysis\s+of|companion\s+guide|book\s+summary|reading\s+guide|trivia\s+quiz|"
    r"quick\s+read|unofficial\s+guide)\b",
    re.IGNORECASE,
)

_BOX_SET_RE = re.compile(
    r"\b(?:box(?:ed)?\s*set|omnibus|complete\s+series|trilogy\s+collection|"
    r"books?\s+\d+\s*[-\u2013to]+\s*\d+|anthology|bundle)\b",
    re.IGNORECASE,
)


def normalize_isbn10(raw: str | None) -> str | None:
    """Validate and return uppercase 10-char ISBN-10, or None."""
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9Xx]", "", raw).upper()
    if len(cleaned) != 10:
        return None
    if not cleaned[:9].isdigit() or (not cleaned[9].isdigit() and cleaned[9] != "X"):
        return None
    total = sum((10 - i) * (10 if ch == "X" else int(ch)) for i, ch in enumerate(cleaned))
    if total % 11 != 0:
        return None
    return cleaned


def isbn10_to_isbn13(isbn10: str) -> str:
    """Convert valid ISBN-10 to canonical 978-prefixed ISBN-13."""
    core = "978" + isbn10[:9]
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(core))
    check = (10 - (total % 10)) % 10
    return f"{core}{check}"


def normalize_isbn13(raw: str | None) -> str | None:
    """Validate and return 13-digit ISBN-13 (converting valid ISBN-10 automatically)."""
    if not raw:
        return None
    cleaned = re.sub(r"[^0-9Xx]", "", raw).upper()
    if len(cleaned) == 10:
        i10 = normalize_isbn10(cleaned)
        return isbn10_to_isbn13(i10) if i10 else None
    if len(cleaned) != 13 or not cleaned.isdigit():
        return None
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(cleaned[:12]))
    check = (10 - (total % 10)) % 10
    if int(cleaned[12]) != check:
        return None
    return cleaned


def normalize_isbn_pair(
    isbn10: str | None,
    isbn13: str | None,
) -> tuple[str | None, str | None]:
    """Return canonical `(isbn10, isbn13)` pair with ISBN-10->ISBN-13 promotion."""
    clean10 = normalize_isbn10(isbn10)
    clean13 = normalize_isbn13(isbn13)
    if clean13 is None and clean10 is not None:
        clean13 = isbn10_to_isbn13(clean10)
    return (clean10, clean13)


def is_summary_or_study_guide(title: str, overview: str = "") -> bool:
    return bool(_SUMMARY_RE.search(title) or (overview and _SUMMARY_RE.search(overview[:200])))


def is_omnibus_or_box_set(title: str) -> bool:
    return bool(_BOX_SET_RE.search(title))


def parse_series_position_num(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", raw)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def compute_edition_completeness_score(
    *,
    isbn13: str | None = None,
    isbn10: str | None = None,
    asin: str | None = None,
    language: str | None = None,
    publisher: str = "",
    page_count: int | None = None,
    publication_date: date | None = None,
    has_cover: bool = False,
    format_type: str = "ebook",
) -> int:
    """Deterministic score preferring complete, English/rich eBook editions during deduplication."""
    score = 0
    if isbn13:
        score += 30
    elif isbn10:
        score += 20
    if asin:
        score += 10
    if language:
        score += 15
    if publisher.strip():
        score += 10
    if page_count is not None and page_count > 0:
        score += 15
    if publication_date is not None:
        score += 10
    if has_cover:
        score += 20
    if format_type.lower() == "ebook":
        score += 10
    return score


@dataclass(frozen=True, slots=True)
class MetadataProfileRules:
    allowed_languages: frozenset[str]
    min_pages: int = 30
    skip_missing_isbn: bool = False
    skip_summaries: bool = True
    skip_box_sets: bool = False

    @classmethod
    def from_json(
        cls,
        *,
        allowed_languages_json: str,
        min_pages: int,
        skip_missing_isbn: bool,
        skip_summaries: bool,
        skip_box_sets: bool,
    ) -> MetadataProfileRules:
        try:
            raw_langs = json.loads(allowed_languages_json)
        except json.JSONDecodeError:
            raw_langs = ["en"]
        langs = frozenset(
            canonicalize_language(str(item))[0]
            for item in (raw_langs if isinstance(raw_langs, list) else [])
            if str(item).strip()
        )
        return cls(
            allowed_languages=langs,
            min_pages=min_pages,
            skip_missing_isbn=skip_missing_isbn,
            skip_summaries=skip_summaries,
            skip_box_sets=skip_box_sets,
        )


@dataclass(frozen=True, slots=True)
class EditionCandidateInfo:
    edition_id: str
    title: str
    language: str
    isbn10: str | None
    isbn13: str | None
    page_count: int | None
    completeness_score: int


def edition_qualifies(
    edition: EditionCandidateInfo,
    rules: MetadataProfileRules,
    *,
    book_title: str = "",
) -> bool:
    """Return True if an edition satisfies the BookMetadataProfile rules."""
    if rules.allowed_languages and "any" not in rules.allowed_languages:
        lang_code = canonicalize_language(edition.language)[0]
        if lang_code not in rules.allowed_languages:
            return False
    if rules.skip_missing_isbn and not (edition.isbn13 or edition.isbn10):
        return False
    if (
        rules.min_pages > 0
        and edition.page_count is not None
        and edition.page_count < rules.min_pages
    ):
        return False
    if rules.skip_summaries and is_summary_or_study_guide(book_title or edition.title):
        return False
    return not (rules.skip_box_sets and is_omnibus_or_box_set(book_title or edition.title))


def select_best_edition_id(
    editions: list[EditionCandidateInfo],
    rules: MetadataProfileRules,
    *,
    book_title: str = "",
    current_selected_id: str | None = None,
) -> tuple[bool, str | None]:
    """Return `(qualifies, best_edition_id)` for a book under `rules`.

    If `current_selected_id` still qualifies under `rules`, it is preserved; otherwise the
    highest-completeness qualifying edition is chosen.
    """
    if rules.skip_summaries and is_summary_or_study_guide(book_title):
        return (False, current_selected_id)
    if rules.skip_box_sets and is_omnibus_or_box_set(book_title):
        return (False, current_selected_id)

    if not editions:
        # No edition rows yet: qualify unless ISBN is strictly required
        return (not rules.skip_missing_isbn, None)

    qualifying = [ed for ed in editions if edition_qualifies(ed, rules, book_title=book_title)]
    if not qualifying:
        return (False, None)

    if current_selected_id and any(ed.edition_id == current_selected_id for ed in qualifying):
        return (True, current_selected_id)

    best = max(qualifying, key=lambda e: (e.completeness_score, e.page_count or 0, e.edition_id))
    return (True, best.edition_id)


def should_monitor_book_on_add(
    *,
    monitor_policy: str,
    qualifies_profile: bool,
    is_selected_book: bool = False,
    in_selected_series: bool = False,
    release_date: date | None = None,
    today: date | None = None,
) -> bool:
    """Evaluate initial monitoring flag for a Book under the Author's monitor policy."""
    if monitor_policy == "none":
        return False
    if monitor_policy == "specific_book":
        return is_selected_book
    if not qualifies_profile:
        return False
    if monitor_policy == "all_books":
        return True
    if monitor_policy == "series_books":
        return in_selected_series
    if monitor_policy == "future_books":
        ref = today or date.today()
        return release_date is not None and release_date > ref
    return False
