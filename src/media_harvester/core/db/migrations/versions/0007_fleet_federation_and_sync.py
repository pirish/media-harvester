"""Add shared infrastructure sync bindings and audit runs (`012`).

Revision ID: 0007_fleet_federation_and_sync
Revises: 0006_notifications
Create Date: 2026-12-02 23:05:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007_fleet_federation_and_sync"
down_revision = "0006_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shared_sync_bindings",
        sa.Column("binding_id", sa.String(length=36), primary_key=True),
        sa.Column("sync_id", sa.String(length=128), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("managed_by", sa.String(length=32), nullable=False, server_default="shared_sync"),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("locked_fields_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("resource_type", "sync_id", name="uq_shared_sync_type_key"),
    )
    op.create_index(
        "ix_shared_sync_target",
        "shared_sync_bindings",
        ["resource_type", "target_id"],
    )
    op.create_index("ix_shared_sync_status", "shared_sync_bindings", ["status"])

    op.create_table(
        "shared_sync_runs",
        sa.Column("run_id", sa.String(length=36), primary_key=True),
        sa.Column("source", sa.String(length=512), nullable=False),
        sa.Column("trigger", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("unchanged_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("disabled_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("detached_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("deleted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_shared_sync_runs_started_at", "shared_sync_runs", ["started_at"])


def downgrade() -> None:
    op.drop_table("shared_sync_runs")
    op.drop_table("shared_sync_bindings")
