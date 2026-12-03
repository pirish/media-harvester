"""Initial Books (eBooks) Media Module schema (`010-media-books`).

Revision ID: books_0001_initial
Revises:
Create Date: 2026-12-02 16:45:00+00:00
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "books_0001_initial"
down_revision = None
branch_labels = ("books",)
depends_on = None


def upgrade() -> None:
    op.create_table(
        "books_root_folders",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("label", sa.String(length=128), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "books_metadata_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False, unique=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "allowed_languages_json",
            sa.Text(),
            nullable=False,
            server_default='["en"]',
        ),
        sa.Column("min_pages", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("skip_missing_isbn", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("skip_summaries", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("skip_box_sets", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "books_naming_config",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("rename_books", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("flat_folder_mode", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "author_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Author Name}",
        ),
        sa.Column(
            "book_folder_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})",
        ),
        sa.Column(
            "book_file_format",
            sa.String(length=512),
            nullable=False,
            server_default="{Book Title} - {Author Name}",
        ),
        sa.Column(
            "illegal_char_replacement",
            sa.String(length=16),
            nullable=False,
            server_default="-",
        ),
        sa.Column(
            "multi_format_policy",
            sa.String(length=32),
            nullable=False,
            server_default="import_best_format_only",
        ),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "books_authors",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("external_ids_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column(
            "primary_provider",
            sa.String(length=64),
            nullable=False,
            server_default="openlibrary",
        ),
        sa.Column("local_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("sort_name", sa.String(length=256), nullable=False),
        sa.Column("bio", sa.Text(), nullable=False, server_default=""),
        sa.Column("cover_cache_key", sa.String(length=128), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "monitor_policy",
            sa.String(length=32),
            nullable=False,
            server_default="all_books",
        ),
        sa.Column("quality_profile_id", sa.String(length=64), nullable=False),
        sa.Column(
            "metadata_profile_id",
            sa.String(length=36),
            sa.ForeignKey("books_metadata_profiles.id"),
            nullable=False,
        ),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("books_root_folders.id"),
            nullable=False,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_books_authors_name", "books_authors", ["name"])
    op.create_index("ix_books_authors_sort_name", "books_authors", ["sort_name"])

    op.create_table(
        "books_series",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "author_id",
            sa.String(length=36),
            sa.ForeignKey("books_authors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_books_series_author_id", "books_series", ["author_id"])
    op.create_index("ix_books_series_external_id", "books_series", ["external_id"])
    op.create_index("ix_books_series_title", "books_series", ["title"])

    op.create_table(
        "books_books",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "author_id",
            sa.String(length=36),
            sa.ForeignKey("books_authors.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "series_id",
            sa.String(length=36),
            sa.ForeignKey("books_series.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("series_position", sa.String(length=32), nullable=True),
        sa.Column("series_position_num", sa.Float(), nullable=True),
        sa.Column("external_ids_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("local_only", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("sort_title", sa.String(length=512), nullable=False),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("release_year", sa.Integer(), nullable=True),
        sa.Column("is_omnibus", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("cover_cache_key", sa.String(length=128), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("selected_edition_id", sa.String(length=36), nullable=True),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_books_books_author_id", "books_books", ["author_id"])
    op.create_index("ix_books_books_series_id", "books_books", ["series_id"])
    op.create_index("ix_books_books_series_position_num", "books_books", ["series_position_num"])
    op.create_index("ix_books_books_title", "books_books", ["title"])
    op.create_index("ix_books_books_release_date", "books_books", ["release_date"])
    op.create_index("ix_books_books_monitored", "books_books", ["monitored"])

    op.create_table(
        "books_editions",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "book_id",
            sa.String(length=36),
            sa.ForeignKey("books_books.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(length=128), nullable=True),
        sa.Column("isbn10", sa.String(length=16), nullable=True),
        sa.Column("isbn13", sa.String(length=16), nullable=True),
        sa.Column("asin", sa.String(length=16), nullable=True),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("edition_notes", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("language", sa.String(length=32), nullable=False, server_default="en"),
        sa.Column("publisher", sa.String(length=256), nullable=False, server_default=""),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("publication_date", sa.Date(), nullable=True),
        sa.Column("format_type", sa.String(length=64), nullable=False, server_default="ebook"),
        sa.Column("cover_cache_key", sa.String(length=128), nullable=True),
        sa.Column("completeness_score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_books_editions_book_id", "books_editions", ["book_id"])
    op.create_index("ix_books_editions_isbn10", "books_editions", ["isbn10"])
    op.create_index("ix_books_editions_isbn13", "books_editions", ["isbn13"])
    op.create_index("ix_books_editions_asin", "books_editions", ["asin"])
    op.create_index("ix_books_editions_language", "books_editions", ["language"])

    op.create_table(
        "books_files",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "book_id",
            sa.String(length=36),
            sa.ForeignKey("books_books.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "edition_id",
            sa.String(length=36),
            sa.ForeignKey("books_editions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("books_root_folders.id"),
            nullable=False,
        ),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("format", sa.String(length=16), nullable=False),
        sa.Column("quality_id", sa.String(length=64), nullable=False),
        sa.Column("quality_title", sa.String(length=64), nullable=False),
        sa.Column("release_group", sa.String(length=128), nullable=True),
        sa.Column("embedded_metadata_json", sa.Text(), nullable=False, default="{}"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("root_folder_id", "relative_path", name="uq_books_files_root_relpath"),
    )
    op.create_index("ix_books_files_book_id", "books_files", ["book_id"])
    op.create_index("ix_books_files_format", "books_files", ["format"])


def downgrade() -> None:
    op.drop_table("books_files")
    op.drop_table("books_editions")
    op.drop_table("books_books")
    op.drop_table("books_series")
    op.drop_table("books_authors")
    op.drop_table("books_naming_config")
    op.drop_table("books_metadata_profiles")
    op.drop_table("books_root_folders")
