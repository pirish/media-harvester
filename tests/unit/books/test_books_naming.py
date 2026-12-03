"""Unit tests for Books Naming Engine & Forbidden Sidecar Guardrails (`T031`, `FR-009`)."""

from __future__ import annotations

import pytest

from media_harvester.media.books.naming import (
    BookNamingContext,
    preview_books_naming,
    render_book_relative_path,
)
from media_harvester.media.books.schemas import BooksNamingConfigDTO


@pytest.mark.unit
def test_books_naming_hierarchical_series_and_standalone_collapse() -> None:
    cfg = BooksNamingConfigDTO()
    series_path = render_book_relative_path(
        cfg,
        BookNamingContext(
            author_name="Frank Herbert",
            book_title="Dune: Messiah?",
            book_series="Dune Chronicles",
            book_series_position="2",
            release_year=1969,
            book_format="epub",
            language="en",
        ),
    )
    assert series_path == (
        "Frank Herbert/Dune Chronicles/"
        "02 - Dune- Messiah (1969)/Dune- Messiah - Frank Herbert.epub"
    )

    standalone_path = render_book_relative_path(
        cfg,
        BookNamingContext(
            author_name="Andy Weir",
            book_title="Project Hail Mary",
            release_year=2021,
            book_format="azw3",
            language="en",
        ),
    )
    assert (
        standalone_path == "Andy Weir/Project Hail Mary (2021)/Project Hail Mary - Andy Weir.azw3"
    )
    assert "//" not in standalone_path


@pytest.mark.unit
def test_books_naming_flat_dropin_and_forbidden_sidecars() -> None:
    flat_cfg = BooksNamingConfigDTO(
        flat_folder_mode=True,
        book_file_format="{Author SortName} - {Book Title} [{ISBN}] [{Language}]",
    )
    flat_path = render_book_relative_path(
        flat_cfg,
        BookNamingContext(
            author_name="Frank Herbert",
            book_title="Dune",
            isbn="9780441172719",
            language="en",
            book_format="epub",
        ),
    )
    assert "/" not in flat_path
    assert flat_path == "Herbert, Frank - Dune [9780441172719] [EN].epub"

    preview = preview_books_naming(BooksNamingConfigDTO())
    assert "Dune Chronicles" in preview.series_book_path
    assert "/" not in preview.flat_dropin_path

    # Principle II: sidecars MUST be rejected
    for forbidden in ("opf", "nfo", "jpg", "json"):
        with pytest.raises(ValueError, match="Forbidden sidecar"):
            render_book_relative_path(
                BooksNamingConfigDTO(),
                BookNamingContext(author_name="A", book_title="B", book_format=forbidden),
            )
