"""Add plugin_instances and plugin_health_states tables.

Revision ID: 0002_plugin_registry
Revises: 0001_initial_core
Create Date: 2026-11-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_plugin_registry"
down_revision = "0001_initial_core"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "plugin_instances",
        sa.Column("instance_id", sa.String(length=36), nullable=False),
        sa.Column("plugin_id", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("display_name", sa.String(length=128), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="25"),
        sa.Column("media_types_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("settings_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("execution_policy_json", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "priority >= 1 AND priority <= 100", name="ck_plugin_instances_priority"
        ),
        sa.PrimaryKeyConstraint("instance_id"),
    )
    op.create_index(
        "ix_plugin_instances_category_enabled_priority",
        "plugin_instances",
        ["category", "enabled", "priority", "display_name"],
    )
    op.create_index("ix_plugin_instances_plugin_id", "plugin_instances", ["plugin_id"])

    op.create_table(
        "plugin_health_states",
        sa.Column("instance_id", sa.String(length=36), nullable=False),
        sa.Column("circuit_state", sa.String(length=16), nullable=False, server_default="closed"),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_invocations", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_failures", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cooldown_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rate_limited_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_latency_ms", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["plugin_instances.instance_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("instance_id"),
    )
    op.create_index(
        "ix_plugin_health_states_circuit_state",
        "plugin_health_states",
        ["circuit_state"],
    )


def downgrade() -> None:
    op.drop_table("plugin_health_states")
    op.drop_table("plugin_instances")
