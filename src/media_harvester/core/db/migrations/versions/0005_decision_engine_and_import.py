"""Add Decision Engine, Quality Profiles, Naming, Import Settings, Library Files & Media History.

Revision ID: 0005_decision_engine_and_import
Revises: 0004_download_clients
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_decision_engine_and_import"
down_revision = "0004_download_clients"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quality_definitions",
        sa.Column("definition_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("quality_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=128), nullable=False),
        sa.Column("rank", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "sizing_mode", sa.String(length=32), nullable=False, server_default="mb_per_minute"
        ),
        sa.Column("fallback_runtime_minutes", sa.Float(), nullable=True),
        sa.Column("min_size", sa.Float(), nullable=False, server_default="0"),
        sa.Column("preferred_size", sa.Float(), nullable=False, server_default="0"),
        sa.Column("max_size", sa.Float(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("definition_id"),
        sa.UniqueConstraint(
            "media_type", "quality_id", name="uq_quality_definitions_media_quality"
        ),
    )
    op.create_index(
        "ix_quality_definitions_media_rank", "quality_definitions", ["media_type", "rank"]
    )

    op.create_table(
        "quality_profiles",
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("upgrade_allowed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cutoff_quality_id", sa.String(length=64), nullable=False),
        sa.Column("min_custom_format_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "upgrade_until_custom_format_score", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column("min_upgrade_format_score", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "preferred_protocol", sa.String(length=16), nullable=False, server_default="usenet"
        ),
        sa.Column("items_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("format_scores_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("profile_id"),
        sa.UniqueConstraint("media_type", "name", name="uq_quality_profiles_media_name"),
    )
    op.create_index("ix_quality_profiles_media", "quality_profiles", ["media_type"])

    op.create_table(
        "custom_formats",
        sa.Column("format_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column(
            "include_when_renaming", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("conditions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("format_id"),
        sa.UniqueConstraint("media_type", "name", name="uq_custom_formats_media_name"),
    )
    op.create_index("ix_custom_formats_media", "custom_formats", ["media_type"])

    op.create_table(
        "release_profiles",
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("must_contain_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("must_not_contain_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("preferred_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("profile_id"),
    )
    op.create_index("ix_release_profiles_media", "release_profiles", ["media_type"])

    op.create_table(
        "naming_configs",
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("rename_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "replace_illegal_characters", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column(
            "colon_replacement", sa.String(length=32), nullable=False, server_default="space_dash"
        ),
        sa.Column("folder_format", sa.String(length=512), nullable=False),
        sa.Column("file_format", sa.String(length=512), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("media_type"),
    )

    op.create_table(
        "import_settings",
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("root_folder", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("use_hardlinks", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("min_free_space_mb", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("recycle_bin_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("recycle_bin_cleanup_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("file_permissions", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("folder_permissions", sa.String(length=16), nullable=False, server_default=""),
        sa.Column("allowed_extensions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("ignore_samples", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("media_type"),
    )

    op.create_table(
        "tracked_library_files",
        sa.Column("file_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("media_item_id", sa.String(length=128), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("absolute_path", sa.String(length=2048), nullable=False),
        sa.Column("quality_id", sa.String(length=64), nullable=False),
        sa.Column("custom_formats_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("release_group", sa.String(length=128), nullable=True),
        sa.Column("edition", sa.String(length=256), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("transfer_mode", sa.String(length=32), nullable=False),
        sa.Column("source_download_id", sa.String(length=36), nullable=True),
        sa.Column("extra_tokens_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("file_id"),
        sa.UniqueConstraint(
            "media_type", "absolute_path", name="uq_tracked_library_files_media_path"
        ),
    )
    op.create_index(
        "ix_tracked_library_files_media_item",
        "tracked_library_files",
        ["media_type", "media_item_id"],
    )

    op.create_table(
        "media_history_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("media_item_id", sa.String(length=128), nullable=True),
        sa.Column("file_id", sa.String(length=36), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False),
        sa.Column("quality_id", sa.String(length=64), nullable=True),
        sa.Column("custom_formats_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("indexer_id", sa.String(length=36), nullable=True),
        sa.Column("download_client_id", sa.String(length=36), nullable=True),
        sa.Column("source_path", sa.String(length=2048), nullable=True),
        sa.Column("destination_path", sa.String(length=2048), nullable=True),
        sa.Column("transfer_mode", sa.String(length=32), nullable=True),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_media_history_media_created", "media_history_events", ["media_type", "created_at"]
    )
    op.create_index(
        "ix_media_history_media_item", "media_history_events", ["media_type", "media_item_id"]
    )
    op.create_index(
        "ix_media_history_media_type_event", "media_history_events", ["media_type", "event_type"]
    )


def downgrade() -> None:
    op.drop_index("ix_media_history_media_type_event", table_name="media_history_events")
    op.drop_index("ix_media_history_media_item", table_name="media_history_events")
    op.drop_index("ix_media_history_media_created", table_name="media_history_events")
    op.drop_table("media_history_events")

    op.drop_index("ix_tracked_library_files_media_item", table_name="tracked_library_files")
    op.drop_table("tracked_library_files")

    op.drop_table("import_settings")
    op.drop_table("naming_configs")

    op.drop_index("ix_release_profiles_media", table_name="release_profiles")
    op.drop_table("release_profiles")

    op.drop_index("ix_custom_formats_media", table_name="custom_formats")
    op.drop_table("custom_formats")

    op.drop_index("ix_quality_profiles_media", table_name="quality_profiles")
    op.drop_table("quality_profiles")

    op.drop_index("ix_quality_definitions_media_rank", table_name="quality_definitions")
    op.drop_table("quality_definitions")
