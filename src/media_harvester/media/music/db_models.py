"""Isolated SQLAlchemy 2.x ORM models for the Music Media Module (`009-media-music`).

All 8 tables live in the independent `music` Alembic branch (`music_0001_initial`) and are
created ONLY when `music` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES` (Principle III).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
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


class MusicRootFolder(Base):
    """Dedicated storage root folder configured strictly for Music."""

    __tablename__ = "music_root_folders"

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


class MusicMetadataProfile(Base):
    """Music-scoped Metadata Profile controlling which Release Group types are monitored."""

    __tablename__ = "music_metadata_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    primary_types_json: Mapped[str] = mapped_column(Text, nullable=False, default='["Album","EP"]')
    allowed_secondary_types_json: Mapped[str] = mapped_column(
        Text, nullable=False, default='["Studio"]'
    )
    excluded_secondary_types_json: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        default='["Live","Compilation","Soundtrack","Remix","Demo","DJ-mix"]',
    )
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicSettings(Base):
    """Singleton Music-specific naming templates and companion release-file policy."""

    __tablename__ = "music_settings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    artist_folder_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Artist Name}"
    )
    album_folder_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Album Title} ({Release Year})"
    )
    standard_track_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Track:00} - {Track Title}"
    )
    multi_disc_track_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="Disc {Medium:00}/{Track:00} - {Track Title}"
    )
    various_artists_track_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Track:00} - {Track Artist} - {Track Title}"
    )
    colon_replacement: Mapped[str] = mapped_column(String(32), nullable=False, default="space_dash")
    companion_file_extensions_json: Mapped[str] = mapped_column(
        Text, nullable=False, default='[".lrc",".cue",".log"]'
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicArtist(Base):
    """Tracked musical artist, band, or canonical Various Artists compilation entity."""

    __tablename__ = "music_artists"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    musicbrainz_artist_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, unique=True
    )
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    sort_name: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    disambiguation: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    artist_type: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="continuing")
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    genres_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_various_artists: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_local_unlinked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    monitor_policy: Mapped[str] = mapped_column(String(32), nullable=False, default="all")
    quality_profile_id: Mapped[str] = mapped_column(String(36), nullable=False)
    metadata_profile_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_metadata_profiles.id"),
        nullable=False,
        index=True,
    )
    root_folder_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_root_folders.id"),
        nullable=False,
        index=True,
    )
    folder_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    artwork_cache_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_metadata_refresh_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicAlbum(Base):
    """Conceptual Album / Release Group belonging to a MusicArtist."""

    __tablename__ = "music_albums"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    artist_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_artists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    musicbrainz_release_group_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, unique=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    sort_title: Mapped[str] = mapped_column(String(512), nullable=False)
    disambiguation: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    primary_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="Album", index=True
    )
    secondary_types_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    release_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    genres_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    artwork_cache_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_local_unlinked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    selected_release_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicAlbumRelease(Base):
    """Published edition of a MusicAlbum (e.g. Standard CD, Deluxe Web, 2-Disc Vinyl)."""

    __tablename__ = "music_album_releases"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    album_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_albums.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    musicbrainz_release_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, unique=True
    )
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, default="Official")
    country: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    media_format: Mapped[str] = mapped_column(String(64), nullable=False, default="Digital Media")
    label: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    catalog_number: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    medium_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    track_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_selected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicTrackFile(Base):
    """Physical audio file on disk owned by an Artist and Album."""

    __tablename__ = "music_track_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    artist_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_artists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    album_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_albums.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    disc_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    track_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    absolute_path: Mapped[str] = mapped_column(String(1536), nullable=False, unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False)
    quality_title: Mapped[str] = mapped_column(String(64), nullable=False)
    release_group: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    edition_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    codec: Mapped[str] = mapped_column(String(32), nullable=False)
    is_lossless: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    bitrate_kbps: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bitrate_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    sample_rate_hz: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bit_depth: Mapped[int | None] = mapped_column(Integer, nullable=True)
    channels: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    audio_tags_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    companion_files_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class MusicTrack(Base):
    """Individual track entry on a MusicAlbumRelease."""

    __tablename__ = "music_tracks"
    __table_args__ = (
        UniqueConstraint(
            "album_release_id",
            "medium_number",
            "track_number",
            name="uq_music_tracks_release_disc_num",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    album_release_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_album_releases.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    album_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("music_albums.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    musicbrainz_recording_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    musicbrainz_track_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    medium_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    medium_format: Mapped[str] = mapped_column(String(64), nullable=False, default="CD")
    medium_title: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    track_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    track_artist: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    track_file_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("music_track_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
