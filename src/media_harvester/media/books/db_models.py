"""Isolated SQLAlchemy 2.x ORM models for the Books (eBooks) Media Module (`010-media-books`).

All 8 tables live in the independent `books` Alembic branch (`books_0001_initial`) and are
created ONLY when `books` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES` (Principle III).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from media_harvester.core.db.base import Base, utcnow


def _uuid_str() -> str:
    return str(uuid.uuid4())


class BookRootFolderRow(Base):
    """Dedicated storage root folder configured strictly for Books (Principle IV)."""

    __tablename__ = "books_root_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    path: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BookMetadataProfileRow(Base):
    """Books-isolated Metadata Profile controlling allowed languages, min pages & filters."""

    __tablename__ = "books_metadata_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    allowed_languages_json: Mapped[str] = mapped_column(Text, nullable=False, default='["en"]')
    min_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    skip_missing_isbn: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    skip_summaries: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    skip_box_sets: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BooksNamingConfigRow(Base):
    """Singleton Books naming template & multi-format import policy configuration."""

    __tablename__ = "books_naming_config"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="books")
    rename_books: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    flat_folder_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    author_folder_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Author Name}"
    )
    book_folder_format: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})",
    )
    book_file_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Book Title} - {Author Name}"
    )
    illegal_char_replacement: Mapped[str] = mapped_column(String(16), nullable=False, default="-")
    multi_format_policy: Mapped[str] = mapped_column(
        String(32), nullable=False, default="import_best_format_only"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BookAuthorRow(Base):
    """Tracked Book Author entity."""

    __tablename__ = "books_authors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    external_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    primary_provider: Mapped[str] = mapped_column(String(64), nullable=False, default="openlibrary")
    local_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    sort_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cover_cache_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    monitor_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="all_books")
    quality_profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_profile_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_metadata_profiles.id"), nullable=False
    )
    root_folder_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_root_folders.id"), nullable=False
    )
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BookSeriesRow(Base):
    """Named sequence of related books belonging to an author."""

    __tablename__ = "books_series"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    author_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_authors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BookRow(Base):
    """Individual literary work owned by an Author (and optionally a primary BookSeries)."""

    __tablename__ = "books_books"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    author_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_authors.id", ondelete="CASCADE"), nullable=False, index=True
    )
    series_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("books_series.id", ondelete="SET NULL"), nullable=True, index=True
    )
    series_position: Mapped[str | None] = mapped_column(String(32), nullable=True)
    series_position_num: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    external_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    local_only: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    sort_title: Mapped[str] = mapped_column(String(512), nullable=False)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_omnibus: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    cover_cache_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    selected_edition_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class BookEditionRow(Base):
    """Published edition of a Book (deduplicated by canonical ISBN-13 / ASIN)."""

    __tablename__ = "books_editions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    book_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    isbn10: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    isbn13: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    asin: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    edition_notes: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    language: Mapped[str] = mapped_column(String(32), nullable=False, default="en", index=True)
    publisher: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    format_type: Mapped[str] = mapped_column(String(64), nullable=False, default="ebook")
    cover_cache_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    completeness_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class BookFileRow(Base):
    """Tracked digital book file on disk inside a Books Root Folder."""

    __tablename__ = "books_files"
    __table_args__ = (
        UniqueConstraint("root_folder_id", "relative_path", name="uq_books_files_root_relpath"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    book_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_books.id", ondelete="CASCADE"), nullable=False, index=True
    )
    edition_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("books_editions.id", ondelete="SET NULL"), nullable=True
    )
    root_folder_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("books_root_folders.id"), nullable=False
    )
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    format: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False)
    quality_title: Mapped[str] = mapped_column(String(64), nullable=False)
    release_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedded_metadata_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
