"""Add remote_path_mappings, tracked_downloads, delay_profiles, blocklist_entries & history.

Revision ID: 0004_download_clients
Revises: 0003_indexer_framework
Create Date: 2026-12-01
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_download_clients"
down_revision = "0003_indexer_framework"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "remote_path_mappings",
        sa.Column("mapping_id", sa.String(length=36), nullable=False),
        sa.Column("host", sa.String(length=255), nullable=False),
        sa.Column("remote_path", sa.String(length=1024), nullable=False),
        sa.Column("local_path", sa.String(length=1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("mapping_id"),
    )
    op.create_index("ix_remote_path_mappings_host", "remote_path_mappings", ["host"])

    op.create_table(
        "tracked_downloads",
        sa.Column("download_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("media_item_id", sa.String(length=128), nullable=True),
        sa.Column("client_instance_id", sa.String(length=36), nullable=True),
        sa.Column("client_name", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("external_download_id", sa.String(length=255), nullable=True),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("indexer_id", sa.String(length=36), nullable=True),
        sa.Column("release_guid", sa.String(length=512), nullable=True),
        sa.Column("info_hash", sa.String(length=64), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("remaining_bytes", sa.BigInteger(), nullable=True),
        sa.Column("progress_percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("eta_seconds", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("remote_output_path", sa.String(length=1024), nullable=True),
        sa.Column("mapped_local_path", sa.String(length=1024), nullable=True),
        sa.Column("seeding_complete", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_orphan", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("delay_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pending_payload_json", sa.Text(), nullable=True),
        sa.Column("warnings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "size_bytes IS NULL OR size_bytes >= 0", name="ck_tracked_downloads_size_nonneg"
        ),
        sa.CheckConstraint(
            "remaining_bytes IS NULL OR remaining_bytes >= 0",
            name="ck_tracked_downloads_remaining_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["client_instance_id"],
            ["plugin_instances.instance_id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("download_id"),
    )
    op.create_index(
        "ix_tracked_downloads_media_status",
        "tracked_downloads",
        ["media_type", "status"],
    )
    op.create_index(
        "ix_tracked_downloads_client_ext",
        "tracked_downloads",
        ["client_instance_id", "external_download_id"],
    )
    op.create_index(
        "ix_tracked_downloads_media_item",
        "tracked_downloads",
        ["media_type", "media_item_id"],
    )

    op.create_table(
        "delay_profiles",
        sa.Column("profile_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False, server_default="100"),
        sa.Column(
            "preferred_protocol", sa.String(length=16), nullable=False, server_default="usenet"
        ),
        sa.Column("usenet_delay_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("torrent_delay_minutes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "bypass_if_highest_quality", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
        sa.Column("bypass_if_above_custom_format_score", sa.Integer(), nullable=True),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("order_index >= 1", name="ck_delay_profiles_order_pos"),
        sa.CheckConstraint("usenet_delay_minutes >= 0", name="ck_delay_profiles_usenet_nonneg"),
        sa.CheckConstraint("torrent_delay_minutes >= 0", name="ck_delay_profiles_torrent_nonneg"),
        sa.PrimaryKeyConstraint("profile_id"),
    )
    op.create_index(
        "ix_delay_profiles_media_order",
        "delay_profiles",
        ["media_type", "order_index"],
    )

    op.create_table(
        "blocklist_entries",
        sa.Column("entry_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("indexer_id", sa.String(length=36), nullable=True),
        sa.Column("release_guid", sa.String(length=512), nullable=True),
        sa.Column("info_hash", sa.String(length=64), nullable=True),
        sa.Column("release_title", sa.String(length=512), nullable=False),
        sa.Column("normalized_title", sa.String(length=512), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(length=32), nullable=False, server_default="automatic"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("entry_id"),
    )
    op.create_index(
        "ix_blocklist_media_guid",
        "blocklist_entries",
        ["media_type", "indexer_id", "release_guid"],
    )
    op.create_index(
        "ix_blocklist_media_hash",
        "blocklist_entries",
        ["media_type", "info_hash"],
    )
    op.create_index(
        "ix_blocklist_media_title_proto",
        "blocklist_entries",
        ["media_type", "normalized_title", "protocol"],
    )

    op.create_table(
        "download_history_events",
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("download_id", sa.String(length=36), nullable=True),
        sa.Column("client_instance_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("release_title", sa.String(length=512), nullable=False),
        sa.Column("protocol", sa.String(length=16), nullable=False),
        sa.Column("details_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_download_history_media_created",
        "download_history_events",
        ["media_type", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("download_history_events")
    op.drop_table("blocklist_entries")
    op.drop_table("delay_profiles")
    op.drop_table("tracked_downloads")
    op.drop_table("remote_path_mappings")
