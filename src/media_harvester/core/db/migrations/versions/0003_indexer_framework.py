"""Add indexer_capabilities_cache, indexer_quota_states, and indexer_sync_states tables.

Revision ID: 0003_indexer_framework
Revises: 0002_plugin_registry
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_indexer_framework"
down_revision = "0002_plugin_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "indexer_capabilities_cache",
        sa.Column("instance_id", sa.String(length=36), nullable=False),
        sa.Column("capabilities_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("cached_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["plugin_instances.instance_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("instance_id"),
    )

    op.create_table(
        "indexer_quota_states",
        sa.Column("instance_id", sa.String(length=36), nullable=False),
        sa.Column("queries_today", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("grabs_today", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quota_reset_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pause_reason", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("queries_today >= 0", name="ck_indexer_quota_queries_nonneg"),
        sa.CheckConstraint("grabs_today >= 0", name="ck_indexer_quota_grabs_nonneg"),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["plugin_instances.instance_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("instance_id"),
    )
    op.create_index(
        "ix_indexer_quota_states_paused_until",
        "indexer_quota_states",
        ["paused_until"],
    )

    op.create_table(
        "indexer_sync_states",
        sa.Column("instance_id", sa.String(length=36), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("last_seen_guid", sa.String(length=512), nullable=True),
        sa.Column("last_seen_published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_item_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("last_item_count >= 0", name="ck_indexer_sync_item_count_nonneg"),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["plugin_instances.instance_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("instance_id", "media_type"),
    )
    op.create_index(
        "ix_indexer_sync_states_media_type",
        "indexer_sync_states",
        ["media_type"],
    )


def downgrade() -> None:
    op.drop_table("indexer_sync_states")
    op.drop_table("indexer_quota_states")
    op.drop_table("indexer_capabilities_cache")
