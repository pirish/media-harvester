"""Add Telegram, WhatsApp & IRC ChatOps persistence tables (`013`).

Revision ID: 0008_chatops_messaging
Revises: 0007_fleet_federation_and_sync
Create Date: 2026-12-17 22:55:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008_chatops_messaging"
down_revision = "0007_fleet_federation_and_sync"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_authorized_senders",
        sa.Column("sender_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("external_user_id", sa.String(length=128), nullable=False),
        sa.Column("allowed_chat_id", sa.String(length=128), nullable=True),
        sa.Column("display_label", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("role", sa.String(length=16), nullable=False, server_default="readonly"),
        sa.Column("allowed_media_types_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("instance_id", "external_user_id", name="uq_chat_sender_instance_user"),
    )
    op.create_index("ix_chat_senders_instance", "chat_authorized_senders", ["instance_id"])
    op.create_index("ix_chat_senders_platform", "chat_authorized_senders", ["platform"])

    op.create_table(
        "chat_pending_interactions",
        sa.Column("interaction_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("chat_id", sa.String(length=128), nullable=False),
        sa.Column("external_user_id", sa.String(length=128), nullable=False),
        sa.Column("action_kind", sa.String(length=32), nullable=False, server_default="search_add"),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_chat_pending_lookup",
        "chat_pending_interactions",
        ["instance_id", "chat_id", "external_user_id"],
    )
    op.create_index("ix_chat_pending_expires", "chat_pending_interactions", ["expires_at"])

    op.create_table(
        "chat_processed_updates",
        sa.Column("receipt_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("external_update_id", sa.String(length=192), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "instance_id", "platform", "external_update_id", name="uq_chat_processed_update"
        ),
    )
    op.create_index("ix_chat_processed_at", "chat_processed_updates", ["processed_at"])

    op.create_table(
        "chat_command_audit_logs",
        sa.Column("audit_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", sa.String(length=16), nullable=False),
        sa.Column("sender_ref", sa.String(length=128), nullable=False),
        sa.Column("chat_ref", sa.String(length=128), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=True),
        sa.Column("command", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_audit_instance", "chat_command_audit_logs", ["instance_id"])
    op.create_index("ix_chat_audit_platform", "chat_command_audit_logs", ["platform"])
    op.create_index("ix_chat_audit_status", "chat_command_audit_logs", ["status"])
    op.create_index("ix_chat_audit_created_at", "chat_command_audit_logs", ["created_at"])

    op.create_table(
        "chat_poller_states",
        sa.Column(
            "instance_id",
            sa.String(length=36),
            sa.ForeignKey("plugin_instances.instance_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("platform", sa.String(length=16), nullable=False, server_default="telegram"),
        sa.Column("last_update_id", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("lease_owner", sa.String(length=128), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_poll_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_chat_poller_platform", "chat_poller_states", ["platform"])


def downgrade() -> None:
    op.drop_table("chat_poller_states")
    op.drop_table("chat_command_audit_logs")
    op.drop_table("chat_processed_updates")
    op.drop_table("chat_pending_interactions")
    op.drop_table("chat_authorized_senders")
