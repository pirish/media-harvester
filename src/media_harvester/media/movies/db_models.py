"""SQLAlchemy 2.x ORM models for the isolated Movies media domain (`006-media-movies`)."""

from __future__ import annotations

from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from media_harvester.core.db.base import Base, utcnow


class MoviesRootFolder(Base):
    __tablename__ = "movies_root_folders"

    root_folder_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    path: Mapped[str] = mapped_column(String(1024), unique=True, nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MovieCollection(Base):
    __tablename__ = "movie_collections"

    collection_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    tmdb_collection_id: Mapped[int] = mapped_column(
        Integer, unique=True, nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    sort_title: Mapped[str] = mapped_column(String(255), nullable=False)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    poster_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    backdrop_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    poster_cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    backdrop_cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    search_on_add: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    quality_profile_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    root_folder_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("movies_root_folders.root_folder_id", ondelete="SET NULL"),
        nullable=True,
    )
    minimum_availability: Mapped[str] = mapped_column(
        String(32), nullable=False, default="released"
    )
    parts_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Movie(Base):
    __tablename__ = "movies"

    movie_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    tmdb_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    imdb_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    sort_title: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    original_title: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    alternate_titles_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    runtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    certification: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    genres_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    ratings_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    tmdb_status: Mapped[str] = mapped_column(String(64), nullable=False, default="Released")
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="missing", index=True
    )
    minimum_availability: Mapped[str] = mapped_column(
        String(32), nullable=False, default="released"
    )
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    quality_profile_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    root_folder_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("movies_root_folders.root_folder_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False, default="")
    collection_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("movie_collections.collection_id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    in_cinemas_at: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    digital_release_at: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    physical_release_at: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    poster_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    backdrop_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    poster_cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    backdrop_cached: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    last_refreshed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MovieFile(Base):
    __tablename__ = "movie_files"

    movie_file_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    movie_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("movies.movie_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tracked_library_file_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    absolute_path: Mapped[str] = mapped_column(String(2048), unique=True, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    quality_title: Mapped[str] = mapped_column(String(128), nullable=False, default="Unknown")
    edition: Mapped[str | None] = mapped_column(String(128), nullable=True)
    release_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    original_file_path: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    media_info_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    subtitle_paths_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MovieImportExclusion(Base):
    __tablename__ = "movie_import_exclusions"

    exclusion_id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid4())
    )
    tmdb_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class MoviesMetadataCache(Base):
    __tablename__ = "movies_metadata_cache"

    cache_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
