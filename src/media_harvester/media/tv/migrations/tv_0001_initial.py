"""Initial TV Series Media Module schema (`008-media-tv-series`).

Revision ID: tv_0001_initial
Revises:
Create Date: 2026-12-02 11:25:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "tv_0001_initial"
down_revision = None
branch_labels = ("tv",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tv_root_folders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("label", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "tv_series",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tvdb_id", sa.Integer(), nullable=True, unique=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=True, unique=True),
        sa.Column("imdb_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("sort_title", sa.String(length=512), nullable=False),
        sa.Column("alternate_titles_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("series_type", sa.String(length=16), nullable=False, server_default="standard"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="continuing"),
        sa.Column("network", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("runtime_minutes", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("genres_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("poster_url", sa.String(length=1024), nullable=True),
        sa.Column("poster_cache_path", sa.String(length=512), nullable=True),
        sa.Column("banner_url", sa.String(length=1024), nullable=True),
        sa.Column("banner_cache_path", sa.String(length=512), nullable=True),
        sa.Column("fanart_url", sa.String(length=1024), nullable=True),
        sa.Column("fanart_cache_path", sa.String(length=512), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "monitor_new_seasons", sa.String(length=16), nullable=False, server_default="all"
        ),
        sa.Column("season_folder", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=True),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("tv_root_folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tv_series_tvdb_id", "tv_series", ["tvdb_id"])
    op.create_index("ix_tv_series_tmdb_id", "tv_series", ["tmdb_id"])
    op.create_index("ix_tv_series_imdb_id", "tv_series", ["imdb_id"])
    op.create_index("ix_tv_series_title", "tv_series", ["title"])
    op.create_index("ix_tv_series_sort_title", "tv_series", ["sort_title"])
    op.create_index("ix_tv_series_year", "tv_series", ["year"])
    op.create_index("ix_tv_series_series_type", "tv_series", ["series_type"])
    op.create_index("ix_tv_series_status", "tv_series", ["status"])
    op.create_index("ix_tv_series_monitored", "tv_series", ["monitored"])

    op.create_table(
        "tv_seasons",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "series_id",
            sa.String(length=36),
            sa.ForeignKey("tv_series.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("poster_url", sa.String(length=1024), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("series_id", "season_number", name="uq_tv_seasons_series_season"),
    )
    op.create_index("ix_tv_seasons_series_id", "tv_seasons", ["series_id"])

    op.create_table(
        "tv_episode_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "series_id",
            sa.String(length=36),
            sa.ForeignKey("tv_series.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("tracked_file_id", sa.String(length=36), nullable=True),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("absolute_path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("quality_id", sa.String(length=64), nullable=False, server_default="unknown"),
        sa.Column("quality_title", sa.String(length=128), nullable=False, server_default="Unknown"),
        sa.Column("release_group", sa.String(length=128), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("edition", sa.String(length=128), nullable=True),
        sa.Column("custom_format_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("media_info_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("companion_subtitles_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tv_episode_files_series_id", "tv_episode_files", ["series_id"])
    op.create_index("ix_tv_episode_files_season_number", "tv_episode_files", ["season_number"])
    op.create_index("ix_tv_episode_files_tracked_file_id", "tv_episode_files", ["tracked_file_id"])

    op.create_table(
        "tv_episodes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "series_id",
            sa.String(length=36),
            sa.ForeignKey("tv_series.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "season_id",
            sa.String(length=36),
            sa.ForeignKey("tv_seasons.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("episode_number", sa.Integer(), nullable=False),
        sa.Column("absolute_episode_number", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False, server_default="TBA"),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("air_date_utc", sa.DateTime(timezone=True), nullable=True),
        sa.Column("runtime_minutes", sa.Integer(), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "episode_file_id",
            sa.String(length=36),
            sa.ForeignKey("tv_episode_files.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "series_id",
            "season_number",
            "episode_number",
            name="uq_tv_episodes_series_season_ep",
        ),
    )
    op.create_index("ix_tv_episodes_series_id", "tv_episodes", ["series_id"])
    op.create_index("ix_tv_episodes_season_id", "tv_episodes", ["season_id"])
    op.create_index("ix_tv_episodes_season_number", "tv_episodes", ["season_number"])
    op.create_index(
        "ix_tv_episodes_absolute_episode_number", "tv_episodes", ["absolute_episode_number"]
    )
    op.create_index("ix_tv_episodes_air_date_utc", "tv_episodes", ["air_date_utc"])
    op.create_index("ix_tv_episodes_monitored", "tv_episodes", ["monitored"])
    op.create_index("ix_tv_episodes_episode_file_id", "tv_episodes", ["episode_file_id"])

    op.create_table(
        "tv_scene_mappings",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "series_id",
            sa.String(length=36),
            sa.ForeignKey("tv_series.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scene_title", sa.String(length=512), nullable=True),
        sa.Column("scene_season", sa.Integer(), nullable=True),
        sa.Column("target_season", sa.Integer(), nullable=True),
        sa.Column("episode_offset", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("absolute_offset", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tv_scene_mappings_series_id", "tv_scene_mappings", ["series_id"])

    op.create_table(
        "tv_metadata_cache",
        sa.Column("cache_key", sa.String(length=256), primary_key=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tv_metadata_cache_expires_at", "tv_metadata_cache", ["expires_at"])

    op.create_table(
        "tv_preferences",
        sa.Column("id", sa.String(length=32), primary_key=True, server_default="default"),
        sa.Column(
            "standard_episode_format",
            sa.String(length=512),
            nullable=False,
            server_default=(
                "{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]"
            ),
        ),
        sa.Column(
            "daily_episode_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]",
        ),
        sa.Column(
            "anime_episode_format",
            sa.String(length=512),
            nullable=False,
            server_default=(
                "{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000}"
                " - {Episode Title} [{Quality Full}]"
            ),
        ),
        sa.Column(
            "series_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Series Title} ({Series Year})",
        ),
        sa.Column(
            "season_folder_format",
            sa.String(length=256),
            nullable=False,
            server_default="Season {Season:00}",
        ),
        sa.Column(
            "specials_folder_format",
            sa.String(length=256),
            nullable=False,
            server_default="Specials",
        ),
        sa.Column(
            "multi_episode_style", sa.String(length=16), nullable=False, server_default="extend"
        ),
        sa.Column(
            "import_unmonitored_in_season_pack",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "season_pack_min_eligibility_percent",
            sa.Integer(),
            nullable=False,
            server_default="75",
        ),
        sa.Column(
            "unmonitor_deleted_episodes",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "import_extra_subtitles",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "extra_subtitle_extensions_json",
            sa.Text(),
            nullable=False,
            server_default='[".srt",".ass",".sub",".idx"]',
        ),
        sa.Column(
            "tv_indexer_categories_json",
            sa.Text(),
            nullable=False,
            server_default='["5000"]',
        ),
        sa.Column(
            "anime_indexer_categories_json",
            sa.Text(),
            nullable=False,
            server_default='["5070"]',
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tv_preferences")
    op.drop_table("tv_metadata_cache")
    op.drop_table("tv_scene_mappings")
    op.drop_table("tv_episodes")
    op.drop_table("tv_episode_files")
    op.drop_table("tv_seasons")
    op.drop_table("tv_series")
    op.drop_table("tv_root_folders")
