"""Unit tests for ISBN Normalization, Edition Deduplication & BookMetadataProfile (`T013`, `Q4`)."""

from __future__ import annotations

import pytest

from media_harvester.media.books.metadata_providers import deduplicate_editions
from media_harvester.media.books.monitoring import (
    EditionCandidateInfo,
    MetadataProfileRules,
    is_summary_or_study_guide,
    normalize_isbn10,
    normalize_isbn13,
    normalize_isbn_pair,
    select_best_edition_id,
)


@pytest.mark.unit
def test_isbn_normalization_and_promotion() -> None:
    assert normalize_isbn10("0-441-17271-7") == "0441172717"
    assert normalize_isbn13("978-0-441-17271-9") == "9780441172719"
    # ISBN-10 automatically promotes to canonical 978 ISBN-13
    i10, i13 = normalize_isbn_pair("0441172717", None)
    assert i10 == "0441172717"
    assert i13 == "9780441172719"
    # Invalid check digit rejected
    assert normalize_isbn13("9780441172710") is None


@pytest.mark.unit
def test_edition_deduplication_prefers_richest_record() -> None:
    editions = deduplicate_editions(
        [
            {"isbn10": "0441172717", "title": "Dune", "language": "en"},
            {
                "isbn13": "9780441172719",
                "title": "Dune",
                "language": "en",
                "publisher": "Ace",
                "page_count": 688,
                "cover_url": "https://covers.openlibrary.org/b/id/1-L.jpg",
            },
        ]
    )
    assert len(editions) == 1
    assert editions[0]["isbn13"] == "9780441172719"
    assert editions[0]["publisher"] == "Ace"
    assert editions[0]["page_count"] == 688


@pytest.mark.unit
def test_metadata_profile_filtering_and_best_edition_selection() -> None:
    rules = MetadataProfileRules(
        allowed_languages=frozenset({"en"}),
        min_pages=100,
        skip_missing_isbn=False,
        skip_summaries=True,
        skip_box_sets=False,
    )
    assert is_summary_or_study_guide("Study Guide: Summary of Dune") is True
    qualifies_sum, _ = select_best_edition_id([], rules, book_title="Summary of Dune")
    assert qualifies_sum is False

    ed_es = EditionCandidateInfo(
        edition_id="ed-es",
        title="Dune",
        language="es",
        isbn10=None,
        isbn13="9788497596824",
        page_count=700,
        completeness_score=90,
    )
    ed_en = EditionCandidateInfo(
        edition_id="ed-en",
        title="Dune",
        language="en",
        isbn10="0441172717",
        isbn13="9780441172719",
        page_count=688,
        completeness_score=85,
    )
    qualifies, best_id = select_best_edition_id(
        [ed_es, ed_en],
        rules,
        book_title="Dune",
        current_selected_id="ed-es",
    )
    assert qualifies is True
    # Q4: switches away from disallowed Spanish edition to qualifying English edition
    assert best_id == "ed-en"
