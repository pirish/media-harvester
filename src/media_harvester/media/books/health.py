"""Dedicated Books Health Check (Constitution Principle III).

Registered strictly when `books` is enabled. Verifies:
1. Accessibility of configured Books Root Folders.
2. Configured & enabled Book Metadata Providers (`books.openlibrary`, `books.hardcover`,
   `books.googlebooks`) readiness and transient metadata warnings.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.media.books.db_models import BookRootFolderRow

BOOKS_METADATA_PLUGIN_IDS: tuple[str, ...] = (
    "books.openlibrary",
    "books.hardcover",
    "books.googlebooks",
)


def _check_books_roots_sync(paths: list[str]) -> list[str]:
    inaccessible: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists() or not p.is_dir():
            inaccessible.append(raw)
    return inaccessible


class BooksHealthCheck:
    """Health check scoped strictly to the Books domain."""

    check_key = "books.health"
    source = "books"
    media_type = "books"

    def __init__(self, *, db: DatabaseManager) -> None:
        self._db = db
        self._last_metadata_warning: str | None = None

    def set_metadata_warning(self, message: str | None) -> None:
        self._last_metadata_warning = message

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            rf_rows = (await session.execute(select(BookRootFolderRow))).scalars().all()
            meta_rows = (
                (
                    await session.execute(
                        select(PluginInstance).where(
                            PluginInstance.category == "metadata",
                            PluginInstance.plugin_id.in_(BOOKS_METADATA_PLUGIN_IDS),
                            PluginInstance.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )

        inaccessible = await asyncio.to_thread(_check_books_roots_sync, [rf.path for rf in rf_rows])
        if inaccessible:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="BOOKS_ROOT_FOLDER_INACCESSIBLE",
                message=f"Inaccessible Books root folder(s): {', '.join(inaccessible)}",
                remediation="Verify Books root folder mount points and read/write permissions.",
            )

        warnings: list[str] = []
        if not meta_rows:
            warnings.append(
                "No enabled Book metadata provider found "
                "(enable OpenLibrary, Hardcover, or Google Books in Books Settings)"
            )
        if self._last_metadata_warning:
            warnings.append(self._last_metadata_warning)

        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="BOOKS_METADATA_PROVIDER_WARNING",
                message="; ".join(warnings),
                remediation="Verify Book metadata provider settings or API keys in Books Settings.",
            )

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="BOOKS_HEALTHY",
            message=(
                f"Books module healthy ({len(rf_rows)} root folder(s), "
                f"{len(meta_rows)} metadata provider(s))."
            ),
        )
