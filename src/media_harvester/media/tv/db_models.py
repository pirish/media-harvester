"""Isolated SQLAlchemy 2.x ORM models for the TV Series Media Module (`008-media-tv-series`).

All 8 tables live in the independent `tv` Alembic branch (`tv_0001_initial`) and are created
ONLY when `tv` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES` (Constitution Principle III).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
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


class TvRootFolder(Base):
    """Dedicated storage root folder configured strictly for TV Series."""

    __tablename__ = "tv_root_folders"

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


class TvSeries(Base):
    """Tracked television or anime series with cross-ID deduplication (TVDB/TMDB/IMDB)."""

    __tablename__ = "tv_series"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    tvdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True, index=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, nullable=True, unique=True, index=True)
    imdb_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    sort_title: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    alternate_titles_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    series_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="standard", index=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="continuing", index=True
    )
    network: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    runtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    genres_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    poster_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    poster_cache_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    banner_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    banner_cache_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    fanart_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    fanart_cache_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    monitor_new_seasons: Mapped[str] = mapped_column(String(16), nullable=False, default="all")
    season_folder: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    quality_profile_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    root_folder_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tv_root_folders.id", ondelete="SET NULL"),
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


class TvSeason(Base):
    """Season container belonging to a Series (`season_number == 0` represents Specials)."""

    __tablename__ = "tv_seasons"
    __table_args__ = (
        UniqueConstraint("series_id", "season_number", name="uq_tv_seasons_series_season"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    series_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tv_series.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    season_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    poster_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class TvEpisodeFile(Base):
    """Physical episode video file on disk (many-to-one with `TvEpisode` for multi-ep files)."""

    __tablename__ = "tv_episode_files"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    series_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tv_series.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    season_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    tracked_file_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    relative_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    absolute_path: Mapped[str] = mapped_column(String(1024), nullable=False, unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    quality_id: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    quality_title: Mapped[str] = mapped_column(String(128), nullable=False, default="Unknown")
    release_group: Mapped[str | None] = mapped_column(String(128), nullable=True)
    release_title: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    edition: Mapped[str | None] = mapped_column(String(128), nullable=True)
    custom_format_score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    media_info_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    companion_subtitles_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class TvEpisode(Base):
    """Individual episode belonging to a Season & Series, with nullable FK to `TvEpisodeFile`."""

    __tablename__ = "tv_episodes"
    __table_args__ = (
        UniqueConstraint(
            "series_id",
            "season_number",
            "episode_number",
            name="uq_tv_episodes_series_season_ep",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    series_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tv_series.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    season_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tv_seasons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    season_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    episode_number: Mapped[int] = mapped_column(Integer, nullable=False)
    absolute_episode_number: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(512), nullable=False, default="TBA")
    overview: Mapped[str] = mapped_column(Text, nullable=False, default="")
    air_date_utc: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    runtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    monitored: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    episode_file_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tv_episode_files.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


class TvSceneMapping(Base):
    """Per-series scene numbering or absolute episode offset override (`FR-005`)."""

    __tablename__ = "tv_scene_mappings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid_str)
    series_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tv_series.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    scene_title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    scene_season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_season: Mapped[int | None] = mapped_column(Integer, nullable=True)
    episode_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    absolute_offset: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    note: Mapped[str] = mapped_column(String(256), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class TvMetadataCache(Base):
    """Local TTL cache for TMDB TV and TVDB v4 payloads."""

    __tablename__ = "tv_metadata_cache"

    cache_key: Mapped[str] = mapped_column(String(256), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class TvPreferences(Base):
    """Singleton row (`id='default'`) storing isolated TV Media Management & Naming settings."""

    __tablename__ = "tv_preferences"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default="default")
    standard_episode_format: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]",
    )
    daily_episode_format: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default="{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]",
    )
    anime_episode_format: Mapped[str] = mapped_column(
        String(512),
        nullable=False,
        default=(
            "{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000}"
            " - {Episode Title} [{Quality Full}]"
        ),
    )
    series_folder_format: Mapped[str] = mapped_column(
        String(512), nullable=False, default="{Series Title} ({Series Year})"
    )
    season_folder_format: Mapped[str] = mapped_column(
        String(256), nullable=False, default="Season {Season:00}"
    )
    specials_folder_format: Mapped[str] = mapped_column(
        String(256), nullable=False, default="Specials"
    )
    multi_episode_style: Mapped[str] = mapped_column(String(16), nullable=False, default="extend")
    import_unmonitored_in_season_pack: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    season_pack_min_eligibility_percent: Mapped[int] = mapped_column(
        Integer, nullable=False, default=75
    )
    unmonitor_deleted_episodes: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    import_extra_subtitles: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    extra_subtitle_extensions_json: Mapped[str] = mapped_column(
        Text, nullable=False, default='[".srt",".ass",".sub",".idx"]'
    )
    tv_indexer_categories_json: Mapped[str] = mapped_column(
        Text, nullable=False, default='["5000"]'
    )
    anime_indexer_categories_json: Mapped[str] = mapped_column(
        Text, nullable=False, default='["5070"]'
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
