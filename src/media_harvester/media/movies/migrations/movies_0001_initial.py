"""Independent Movies domain Alembic migration branch (`movies_0001_initial`).

Executed strictly when `movies` is enabled in HARVESTER_ENABLED_MEDIA_TYPES (Principle III).
Compatible with SQLite (WAL) and PostgreSQL 16+ (including `db_schema` isolation).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "movies_0001_initial"
down_revision: str | None = None
branch_labels: tuple[str, ...] = ("movies",)
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "movies_root_folders",
        sa.Column("root_folder_id", sa.String(length=36), primary_key=True),
        sa.Column("path", sa.String(length=1024), nullable=False, unique=True),
        sa.Column("label", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "movie_collections",
        sa.Column("collection_id", sa.String(length=36), primary_key=True),
        sa.Column("tmdb_collection_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("sort_title", sa.String(length=255), nullable=False),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("poster_url", sa.String(length=1024), nullable=True),
        sa.Column("backdrop_url", sa.String(length=1024), nullable=True),
        sa.Column("poster_cached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("backdrop_cached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("search_on_add", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=True),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("movies_root_folders.root_folder_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "minimum_availability", sa.String(length=32), nullable=False, server_default="released"
        ),
        sa.Column("parts_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_movie_collections_tmdb_id", "movie_collections", ["tmdb_collection_id"], unique=True
    )
    op.create_index("ix_movie_collections_qprof", "movie_collections", ["quality_profile_id"])

    op.create_table(
        "movies",
        sa.Column("movie_id", sa.String(length=36), primary_key=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("imdb_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("sort_title", sa.String(length=255), nullable=False),
        sa.Column("original_title", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("alternate_titles_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("overview", sa.Text(), nullable=False, server_default=""),
        sa.Column("runtime_minutes", sa.Integer(), nullable=True),
        sa.Column("certification", sa.String(length=32), nullable=False, server_default=""),
        sa.Column("genres_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("ratings_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("tmdb_status", sa.String(length=64), nullable=False, server_default="Released"),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="missing"),
        sa.Column(
            "minimum_availability", sa.String(length=32), nullable=False, server_default="released"
        ),
        sa.Column("monitored", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("quality_profile_id", sa.String(length=36), nullable=False),
        sa.Column(
            "root_folder_id",
            sa.String(length=36),
            sa.ForeignKey("movies_root_folders.root_folder_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("folder_path", sa.String(length=1024), nullable=False, server_default=""),
        sa.Column(
            "collection_id",
            sa.String(length=36),
            sa.ForeignKey("movie_collections.collection_id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("in_cinemas_at", sa.Date(), nullable=True),
        sa.Column("digital_release_at", sa.Date(), nullable=True),
        sa.Column("physical_release_at", sa.Date(), nullable=True),
        sa.Column("poster_url", sa.String(length=1024), nullable=True),
        sa.Column("backdrop_url", sa.String(length=1024), nullable=True),
        sa.Column("poster_cached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("backdrop_cached", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tags_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("last_refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_movies_tmdb_id", "movies", ["tmdb_id"], unique=True)
    op.create_index("ix_movies_imdb_id", "movies", ["imdb_id"])
    op.create_index("ix_movies_title", "movies", ["title"])
    op.create_index("ix_movies_sort_title", "movies", ["sort_title"])
    op.create_index("ix_movies_year", "movies", ["year"])
    op.create_index("ix_movies_status", "movies", ["status"])
    op.create_index("ix_movies_monitored", "movies", ["monitored"])
    op.create_index("ix_movies_qprof", "movies", ["quality_profile_id"])
    op.create_index("ix_movies_root_folder", "movies", ["root_folder_id"])
    op.create_index("ix_movies_collection", "movies", ["collection_id"])
    op.create_index("ix_movies_in_cinemas", "movies", ["in_cinemas_at"])
    op.create_index("ix_movies_digital", "movies", ["digital_release_at"])
    op.create_index("ix_movies_physical", "movies", ["physical_release_at"])

    op.create_table(
        "movie_files",
        sa.Column("movie_file_id", sa.String(length=36), primary_key=True),
        sa.Column(
            "movie_id",
            sa.String(length=36),
            sa.ForeignKey("movies.movie_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tracked_library_file_id", sa.String(length=36), nullable=True),
        sa.Column("relative_path", sa.String(length=1024), nullable=False),
        sa.Column("absolute_path", sa.String(length=2048), nullable=False, unique=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("quality_id", sa.String(length=64), nullable=False, server_default="unknown"),
        sa.Column("quality_title", sa.String(length=128), nullable=False, server_default="Unknown"),
        sa.Column("edition", sa.String(length=128), nullable=True),
        sa.Column("release_group", sa.String(length=128), nullable=True),
        sa.Column("original_file_path", sa.String(length=2048), nullable=True),
        sa.Column("media_info_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("subtitle_paths_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_movie_files_movie_id", "movie_files", ["movie_id"])
    op.create_index("ix_movie_files_tracked_id", "movie_files", ["tracked_library_file_id"])

    op.create_table(
        "movie_import_exclusions",
        sa.Column("exclusion_id", sa.String(length=36), primary_key=True),
        sa.Column("tmdb_id", sa.Integer(), nullable=False, unique=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_movie_exclusions_tmdb_id", "movie_import_exclusions", ["tmdb_id"])

    op.create_table(
        "movies_metadata_cache",
        sa.Column("cache_key", sa.String(length=255), primary_key=True),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_movies_metadata_cache_expires", "movies_metadata_cache", ["expires_at"])


def downgrade() -> None:
    op.drop_table("movies_metadata_cache")
    op.drop_table("movie_import_exclusions")
    op.drop_table("movie_files")
    op.drop_table("movies")
    op.drop_table("movie_collections")
    op.drop_table("movies_root_folders")
