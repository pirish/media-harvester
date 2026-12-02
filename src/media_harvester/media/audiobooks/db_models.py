"""Isolated SQLAlchemy 2.x ORM models for the Audiobooks Media Module (`007-media-audiobooks`).

All tables live in the independent `audiobooks` Alembic branch and are created
ONLY when `audiobooks` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES` (Principle III).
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
)
from sqlalchemy.orm import Mapped, mapped_column

from media_harvester.core.db.base import Base, utcnow


def _uuid_str() -> str:
    return str(uuid.uuid4())


class AudiobooksRootFolder(Base):
    """Dedicated storage root folder configured strictly for Audiobooks."""

    __tablename__ = "audiobooks_root_folders"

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


class AudiobookAuthor(Base):
    """Tracked Audiobook Author with selectable catalog monitoring policy (Clarification Q1)."""

    __tablename__ = "audiobook_authors"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    external_ids_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    sort_name: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    image_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    image_cache_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    monitor_new_books: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    quality_profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    root_folder_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("audiobooks_root_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class Audiobook(Base):
    """Logical Audiobook work belonging to an Author with optional Series order."""

    __tablename__ = "audiobooks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    author_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("audiobook_authors.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    sort_title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    subtitle: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    series_name: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    series_position: Mapped[str | None] = mapped_column(String(32), nullable=True)
    series_position_num: Mapped[float | None] = mapped_column(Float, nullable=True, index=True)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    genres_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    cover_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    cover_cache_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="missing", index=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    selected_edition_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    quality_profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    root_folder_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("audiobooks_root_folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class AudiobookEdition(Base):
    """Edition of an Audiobook distinguished by narrator, duration, abridgment, ASIN/ISBN."""

    __tablename__ = "audiobook_editions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    audiobook_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("audiobooks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    asin: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    isbn: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    openlibrary_key: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    narrators_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_abridged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    language: Mapped[str] = mapped_column(String(64), nullable=False, default="English")
    publisher: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    cover_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    is_manual: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class AudiobookAsset(Base):
    """Cohesive single-file (M4B) or multi-file folder audio asset on disk."""

    __tablename__ = "audiobook_assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    audiobook_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("audiobooks.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    edition_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("audiobook_editions.id", ondelete="SET NULL"),
        nullable=True,
    )
    tracked_file_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    relative_folder_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    format: Mapped[str] = mapped_column(String(32), nullable=False)
    codec: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    total_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    total_duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    avg_bitrate_kbps: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    has_chapters: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    chapter_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    quality_title: Mapped[str] = mapped_column(String(128), nullable=False, default="Unknown")
    release_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    custom_format_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duration_mismatch_overridden: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    files_manifest_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class AudiobooksMetadataCache(Base):
    """Local TTL cache for Audnexus / Audible catalog / OpenLibrary responses."""

    __tablename__ = "audiobooks_metadata_cache"

    cache_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class AudiobooksPreferences(Base):
    """Isolated Audiobooks operational preferences singleton (`id='default'`)."""

    __tablename__ = "audiobooks_preferences"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    duration_tolerance_percent: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    multi_file_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Book Title} - Part {PartNumber:00}"
    )
    author_folder_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Author Name}"
    )
    default_monitor_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="selected_book"
    )
    prefer_unabridged: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
