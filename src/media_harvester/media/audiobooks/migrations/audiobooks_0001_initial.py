"""Initial Audiobooks Media Module schema (`007-media-audiobooks`).

Revision ID: audiobooks_0001_initial
Revises:
Create Date: 2026-12-02 00:25:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "audiobooks_0001_initial"
down_revision = None
branch_labels = ("audiobooks",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "audiobooks_root_folders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("label", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "audiobook_authors",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("external_ids_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("sort_name", sa.String(length=256), nullable=False),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("image_url", sa.String(length=1024), nullable=True),
        sa.Column("image_cache_path", sa.String(length=512), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("monitor_new_books", sa.String(length=16), nullable=False, server_default="none"),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=True),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("audiobooks_root_folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audiobook_authors_name", "audiobook_authors", ["name"])
    op.create_index("ix_audiobook_authors_sort_name", "audiobook_authors", ["sort_name"])

    op.create_table(
        "audiobooks",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "author_id",
            sa.String(length=36),
            sa.ForeignKey("audiobook_authors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("sort_title", sa.String(length=512), nullable=False),
        sa.Column("subtitle", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("series_name", sa.String(length=256), nullable=True),
        sa.Column("series_position", sa.String(length=32), nullable=True),
        sa.Column("series_position_num", sa.Float(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("genres_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("cover_url", sa.String(length=1024), nullable=True),
        sa.Column("cover_cache_path", sa.String(length=512), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="missing"),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("selected_edition_id", sa.String(length=36), nullable=True),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=True),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("audiobooks_root_folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audiobooks_author_id", "audiobooks", ["author_id"])
    op.create_index("ix_audiobooks_title", "audiobooks", ["title"])
    op.create_index("ix_audiobooks_sort_title", "audiobooks", ["sort_title"])
    op.create_index("ix_audiobooks_series_name", "audiobooks", ["series_name"])
    op.create_index("ix_audiobooks_series_position_num", "audiobooks", ["series_position_num"])
    op.create_index("ix_audiobooks_release_date", "audiobooks", ["release_date"])
    op.create_index("ix_audiobooks_status", "audiobooks", ["status"])
    op.create_index("ix_audiobooks_monitored", "audiobooks", ["monitored"])

    op.create_table(
        "audiobook_editions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "audiobook_id",
            sa.String(length=36),
            sa.ForeignKey("audiobooks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("asin", sa.String(length=32), nullable=True),
        sa.Column("isbn", sa.String(length=32), nullable=True),
        sa.Column("openlibrary_key", sa.String(length=128), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("narrators_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("is_abridged", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("language", sa.String(length=64), nullable=False, server_default="English"),
        sa.Column("publisher", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("cover_url", sa.String(length=1024), nullable=True),
        sa.Column("is_manual", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audiobook_editions_audiobook_id", "audiobook_editions", ["audiobook_id"])
    op.create_index("ix_audiobook_editions_asin", "audiobook_editions", ["asin"])
    op.create_index("ix_audiobook_editions_isbn", "audiobook_editions", ["isbn"])
    op.create_index(
        "ix_audiobook_editions_openlibrary_key", "audiobook_editions", ["openlibrary_key"]
    )

    op.create_table(
        "audiobook_assets",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "audiobook_id",
            sa.String(length=36),
            sa.ForeignKey("audiobooks.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "edition_id",
            sa.String(length=36),
            sa.ForeignKey("audiobook_editions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("tracked_file_id", sa.String(length=36), nullable=True),
        sa.Column("folder_path", sa.String(length=1024), nullable=False),
        sa.Column(
            "relative_folder_path", sa.String(length=1024), nullable=False, server_default=""
        ),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("codec", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("total_size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_duration_seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("avg_bitrate_kbps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("has_chapters", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("chapter_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quality_id", sa.String(length=64), nullable=False, server_default="unknown"),
        sa.Column("quality_title", sa.String(length=128), nullable=False, server_default="Unknown"),
        sa.Column("release_group", sa.String(length=128), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False, server_default=""),
        sa.Column("custom_format_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "duration_mismatch_overridden",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column("files_manifest_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audiobook_assets_tracked_file_id", "audiobook_assets", ["tracked_file_id"])

    op.create_table(
        "audiobooks_metadata_cache",
        sa.Column("cache_key", sa.String(length=256), primary_key=True),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_audiobooks_metadata_cache_expires_at", "audiobooks_metadata_cache", ["expires_at"]
    )

    op.create_table(
        "audiobooks_preferences",
        sa.Column("id", sa.String(length=32), primary_key=True, server_default="default"),
        sa.Column("duration_tolerance_percent", sa.Float(), nullable=False, server_default="15"),
        sa.Column(
            "multi_file_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Book Title} - Part {PartNumber:00}",
        ),
        sa.Column(
            "author_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Author Name}",
        ),
        sa.Column(
            "default_monitor_mode",
            sa.String(length=32),
            nullable=False,
            server_default="selected_book",
        ),
        sa.Column("prefer_unabridged", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("audiobooks_preferences")
    op.drop_index("ix_audiobooks_metadata_cache_expires_at", table_name="audiobooks_metadata_cache")
    op.drop_table("audiobooks_metadata_cache")
    op.drop_index("ix_audiobook_assets_tracked_file_id", table_name="audiobook_assets")
    op.drop_table("audiobook_assets")
    op.drop_index("ix_audiobook_editions_openlibrary_key", table_name="audiobook_editions")
    op.drop_index("ix_audiobook_editions_isbn", table_name="audiobook_editions")
    op.drop_index("ix_audiobook_editions_asin", table_name="audiobook_editions")
    op.drop_index("ix_audiobook_editions_audiobook_id", table_name="audiobook_editions")
    op.drop_table("audiobook_editions")
    op.drop_index("ix_audiobooks_monitored", table_name="audiobooks")
    op.drop_index("ix_audiobooks_status", table_name="audiobooks")
    op.drop_index("ix_audiobooks_release_date", table_name="audiobooks")
    op.drop_index("ix_audiobooks_series_position_num", table_name="audiobooks")
    op.drop_index("ix_audiobooks_series_name", table_name="audiobooks")
    op.drop_index("ix_audiobooks_sort_title", table_name="audiobooks")
    op.drop_index("ix_audiobooks_title", table_name="audiobooks")
    op.drop_index("ix_audiobooks_author_id", table_name="audiobooks")
    op.drop_table("audiobooks")
    op.drop_index("ix_audiobook_authors_sort_name", table_name="audiobook_authors")
    op.drop_index("ix_audiobook_authors_name", table_name="audiobook_authors")
    op.drop_table("audiobook_authors")
    op.drop_table("audiobooks_root_folders")
