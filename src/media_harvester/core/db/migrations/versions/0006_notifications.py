"""Add notification routing configs and persisted delivery audit/retry queue (`011`).

Revision ID: 0006_notifications
Revises: 0005_decision_engine_and_import
Create Date: 2026-12-02 21:25:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_notifications"
down_revision = "0005_decision_engine_and_import"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_target_configs",
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("triggers_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("path_mappings_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("debounce_seconds", sa.Float(), nullable=False, server_default="5.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "notification_deliveries",
        sa.Column("delivery_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("target_name", sa.String(length=128), nullable=False),
        sa.Column("plugin_id", sa.String(length=64), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("trigger", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("coalesce_key", sa.String(length=256), nullable=True),
        sa.Column("coalesced_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notif_deliveries_instance", "notification_deliveries", ["instance_id"])
    op.create_index("ix_notif_deliveries_event", "notification_deliveries", ["event_id"])
    op.create_index("ix_notif_deliveries_trigger", "notification_deliveries", ["trigger"])
    op.create_index("ix_notif_deliveries_media_type", "notification_deliveries", ["media_type"])
    op.create_index(
        "ix_notif_deliveries_status_retry",
        "notification_deliveries",
        ["status", "next_retry_at"],
    )
    op.create_index("ix_notif_deliveries_created_at", "notification_deliveries", ["created_at"])


def downgrade() -> None:
    op.drop_table("notification_deliveries")
    op.drop_table("notification_target_configs")
