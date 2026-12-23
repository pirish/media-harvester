"""Add Media-Cron delegated processing, ad-hoc intake & review tables (`014`).

Revision ID: 0009_media_cron_integration
Revises: 0008_chatops_messaging
Create Date: 2026-12-23 09:35:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009_media_cron_integration"
down_revision = "0008_chatops_messaging"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "import_settings",
        sa.Column(
            "execution_mode",
            sa.String(length=16),
            nullable=False,
            server_default="builtin",
        ),
    )
    op.add_column(
        "import_settings",
        sa.Column(
            "media_cron_options_json",
            sa.Text(),
            nullable=False,
            server_default="{}",
        ),
    )

    op.create_table(
        "delegated_import_jobs",
        sa.Column("job_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "job_type", sa.String(length=32), nullable=False, server_default="import_download"
        ),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column(
            "tracked_download_id",
            sa.String(length=36),
            sa.ForeignKey("tracked_downloads.download_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("media_item_id", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("worker_id", sa.String(length=128), nullable=True),
        sa.Column("lease_token", sa.String(length=64), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("progress_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("result_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("failure_code", sa.String(length=64), nullable=True),
        sa.Column("failure_message", sa.Text(), nullable=True),
        sa.Column("quarantine_path", sa.Text(), nullable=True),
        sa.Column("last_idempotency_key", sa.String(length=192), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_delegated_jobs_claim",
        "delegated_import_jobs",
        ["status", "media_type", "next_retry_at", "created_at"],
    )
    op.create_index("ix_delegated_jobs_download", "delegated_import_jobs", ["tracked_download_id"])
    op.create_index("ix_delegated_jobs_media_item", "delegated_import_jobs", ["media_item_id"])
    op.create_index("ix_delegated_jobs_worker", "delegated_import_jobs", ["worker_id"])
    op.create_index("ix_delegated_jobs_lease_exp", "delegated_import_jobs", ["lease_expires_at"])
    op.create_index(
        "ix_delegated_jobs_idempotency", "delegated_import_jobs", ["last_idempotency_key"]
    )

    op.create_table(
        "registered_integration_workers",
        sa.Column("worker_id", sa.String(length=128), primary_key=True),
        sa.Column("hostname", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("version", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("mode", sa.String(length=16), nullable=False, server_default="cron"),
        sa.Column("supported_media_types_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("capabilities_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("active_job_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_integration_workers_last_seen", "registered_integration_workers", ["last_seen_at"]
    )

    op.create_table(
        "ad_hoc_intake_submissions",
        sa.Column("intake_id", sa.String(length=36), primary_key=True),
        sa.Column("idempotency_key", sa.String(length=192), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("media_type", sa.String(length=32), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False, server_default="directory"),
        sa.Column("disposition", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("auto_created", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("matched_entity_id", sa.String(length=64), nullable=True),
        sa.Column("imported_file_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("files_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("detected_metadata_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("response_message", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("idempotency_key", name="uq_adhoc_intake_idempotency"),
    )
    op.create_index("ix_adhoc_intake_worker", "ad_hoc_intake_submissions", ["worker_id"])
    op.create_index("ix_adhoc_intake_media_type", "ad_hoc_intake_submissions", ["media_type"])
    op.create_index("ix_adhoc_intake_status", "ad_hoc_intake_submissions", ["status"])
    op.create_index("ix_adhoc_intake_created_at", "ad_hoc_intake_submissions", ["created_at"])

    op.create_table(
        "external_review_items",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("review_item_id", sa.String(length=128), nullable=False),
        sa.Column("worker_id", sa.String(length=128), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("media_type_guess", sa.String(length=32), nullable=True),
        sa.Column("source_path", sa.Text(), nullable=False),
        sa.Column("review_path", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("detected_hints_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open"),
        sa.Column("resolution_action", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("review_item_id", name="uq_external_review_item_id"),
    )
    op.create_index("ix_external_review_worker", "external_review_items", ["worker_id"])
    op.create_index("ix_external_review_media_guess", "external_review_items", ["media_type_guess"])
    op.create_index("ix_external_review_status", "external_review_items", ["status"])
    op.create_index("ix_external_review_created_at", "external_review_items", ["created_at"])


def downgrade() -> None:
    op.drop_table("external_review_items")
    op.drop_table("ad_hoc_intake_submissions")
    op.drop_table("registered_integration_workers")
    op.drop_table("delegated_import_jobs")
    op.drop_column("import_settings", "media_cron_options_json")
    op.drop_column("import_settings", "execution_mode")
