"""Initial Music Media Module schema (`009-media-music`).

Revision ID: music_0001_initial
Revises:
Create Date: 2026-12-02 14:40:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "music_0001_initial"
down_revision = None
branch_labels = ("music",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "music_root_folders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("label", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "music_metadata_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column(
            "primary_types_json",
            sa.Text(),
            nullable=False,
            server_default='["Album","EP"]',
        ),
        sa.Column(
            "allowed_secondary_types_json",
            sa.Text(),
            nullable=False,
            server_default='["Studio"]',
        ),
        sa.Column(
            "excluded_secondary_types_json",
            sa.Text(),
            nullable=False,
            server_default='["Live","Compilation","Soundtrack","Remix","Demo","DJ-mix"]',
        ),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "music_settings",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column(
            "artist_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Artist Name}",
        ),
        sa.Column(
            "album_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Album Title} ({Release Year})",
        ),
        sa.Column(
            "standard_track_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Track:00} - {Track Title}",
        ),
        sa.Column(
            "multi_disc_track_format",
            sa.String(length=512),
            nullable=False,
            server_default="Disc {Medium:00}/{Track:00} - {Track Title}",
        ),
        sa.Column(
            "various_artists_track_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Track:00} - {Track Artist} - {Track Title}",
        ),
        sa.Column(
            "colon_replacement",
            sa.String(length=32),
            nullable=False,
            server_default="space_dash",
        ),
        sa.Column(
            "companion_file_extensions_json",
            sa.Text(),
            nullable=False,
            server_default='[".lrc",".cue",".log"]',
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "music_artists",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("musicbrainz_artist_id", sa.String(length=36), nullable=True, unique=True),
        sa.Column("name", sa.String(length=512), nullable=False),
        sa.Column("sort_name", sa.String(length=512), nullable=False),
        sa.Column("disambiguation", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("artist_type", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="continuing"),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("genres_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_various_artists", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_local_unlinked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("monitor_policy", sa.String(length=32), nullable=False, server_default="all"),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=False),
        sa.Column(
            "metadata_profile_id",
            sa.String(length=36),
            sa.ForeignKey("music_metadata_profiles.id"),
            nullable=False,
        ),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("music_root_folders.id"),
            nullable=False,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False),
        sa.Column("artwork_cache_key", sa.String(length=255), nullable=True),
        sa.Column("last_metadata_refresh_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_music_artists_sort_name", "music_artists", ["sort_name"])
    op.create_index("ix_music_artists_monitored", "music_artists", ["monitored"])
    op.create_index(
        "ix_music_artists_metadata_profile_id", "music_artists", ["metadata_profile_id"]
    )
    op.create_index("ix_music_artists_root_folder_id", "music_artists", ["root_folder_id"])

    op.create_table(
        "music_albums",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "artist_id",
            sa.String(length=36),
            sa.ForeignKey("music_artists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("musicbrainz_release_group_id", sa.String(length=36), nullable=True, unique=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("sort_title", sa.String(length=512), nullable=False),
        sa.Column("disambiguation", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("primary_type", sa.String(length=32), nullable=False, server_default="Album"),
        sa.Column("secondary_types_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("genres_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("artwork_cache_key", sa.String(length=255), nullable=True),
        sa.Column("is_local_unlinked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("selected_release_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_music_albums_artist_id", "music_albums", ["artist_id"])
    op.create_index("ix_music_albums_release_date", "music_albums", ["release_date"])
    op.create_index("ix_music_albums_monitored", "music_albums", ["monitored"])
    op.create_index("ix_music_albums_primary_type", "music_albums", ["primary_type"])

    op.create_table(
        "music_album_releases",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "album_id",
            sa.String(length=36),
            sa.ForeignKey("music_albums.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("musicbrainz_release_id", sa.String(length=36), nullable=True, unique=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False, server_default="Official"),
        sa.Column("country", sa.String(length=16), nullable=False, server_default=""),
        sa.Column(
            "media_format", sa.String(length=64), nullable=False, server_default="Digital Media"
        ),
        sa.Column("label", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("catalog_number", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("medium_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("track_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_selected", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_music_album_releases_album_id", "music_album_releases", ["album_id"])

    op.create_table(
        "music_track_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "artist_id",
            sa.String(length=36),
            sa.ForeignKey("music_artists.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "album_id",
            sa.String(length=36),
            sa.ForeignKey("music_albums.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("disc_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("track_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("absolute_path", sa.String(length=1536), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("quality_id", sa.String(length=64), nullable=False),
        sa.Column("quality_title", sa.String(length=64), nullable=False),
        sa.Column("release_group", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("edition_tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("codec", sa.String(length=32), nullable=False),
        sa.Column("is_lossless", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("bitrate_kbps", sa.Integer(), nullable=True),
        sa.Column("bitrate_mode", sa.String(length=16), nullable=True),
        sa.Column("sample_rate_hz", sa.Integer(), nullable=True),
        sa.Column("bit_depth", sa.Integer(), nullable=True),
        sa.Column("channels", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("audio_tags_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("companion_files_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("file_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_music_track_files_artist_id", "music_track_files", ["artist_id"])
    op.create_index("ix_music_track_files_album_id", "music_track_files", ["album_id"])

    op.create_table(
        "music_tracks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "album_release_id",
            sa.String(length=36),
            sa.ForeignKey("music_album_releases.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "album_id",
            sa.String(length=36),
            sa.ForeignKey("music_albums.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("musicbrainz_recording_id", sa.String(length=36), nullable=True),
        sa.Column("musicbrainz_track_id", sa.String(length=36), nullable=True),
        sa.Column("medium_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("medium_format", sa.String(length=64), nullable=False, server_default="CD"),
        sa.Column("medium_title", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("track_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("track_artist", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("duration_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "track_file_id",
            sa.String(length=36),
            sa.ForeignKey("music_track_files.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "album_release_id",
            "medium_number",
            "track_number",
            name="uq_music_tracks_release_disc_num",
        ),
    )
    op.create_index("ix_music_tracks_album_release_id", "music_tracks", ["album_release_id"])
    op.create_index("ix_music_tracks_album_id", "music_tracks", ["album_id"])
    op.create_index("ix_music_tracks_track_file_id", "music_tracks", ["track_file_id"])


def downgrade() -> None:
    op.drop_index("ix_music_tracks_track_file_id", table_name="music_tracks")
    op.drop_index("ix_music_tracks_album_id", table_name="music_tracks")
    op.drop_index("ix_music_tracks_album_release_id", table_name="music_tracks")
    op.drop_table("music_tracks")

    op.drop_index("ix_music_track_files_album_id", table_name="music_track_files")
    op.drop_index("ix_music_track_files_artist_id", table_name="music_track_files")
    op.drop_table("music_track_files")

    op.drop_index("ix_music_album_releases_album_id", table_name="music_album_releases")
    op.drop_table("music_album_releases")

    op.drop_index("ix_music_albums_primary_type", table_name="music_albums")
    op.drop_index("ix_music_albums_monitored", table_name="music_albums")
    op.drop_index("ix_music_albums_release_date", table_name="music_albums")
    op.drop_index("ix_music_albums_artist_id", table_name="music_albums")
    op.drop_table("music_albums")

    op.drop_index("ix_music_artists_root_folder_id", table_name="music_artists")
    op.drop_index("ix_music_artists_metadata_profile_id", table_name="music_artists")
    op.drop_index("ix_music_artists_monitored", table_name="music_artists")
    op.drop_index("ix_music_artists_sort_name", table_name="music_artists")
    op.drop_table("music_artists")

    op.drop_table("music_settings")
    op.drop_table("music_metadata_profiles")
    op.drop_table("music_root_folders")
