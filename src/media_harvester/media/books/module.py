"""Self-contained Books (eBooks) Media Module (`010-media-books`, Principles III & IV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.importing.strategy import ImportStrategy
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.media._scaffold import FoundationalMediaModule
from media_harvester.media.books.metadata_providers import (
    GoogleBooksMetadataProviderPlugin,
    HardcoverMetadataProviderPlugin,
    OpenLibraryMetadataProviderPlugin,
)
from media_harvester.media.books.parser import BooksMediaParser
from media_harvester.media.books.router import build_books_router
from media_harvester.media.books.strategy import BooksImportStrategy


class BooksMediaModule(FoundationalMediaModule):
    """Complete, isolated Books domain module loaded ONLY when `books` is enabled."""

    def __init__(self) -> None:
        super().__init__(
            media_type="books",
            display_name="Books",
            icon="book-open",
            accent_color="#ea580c",
            accent_name="terracotta",
        )
        self._parser = BooksMediaParser()
        self._strategy = BooksImportStrategy()

    def get_migrations_path(self) -> Path | None:
        return Path(__file__).resolve().parent / "migrations"

    def get_media_parser(self) -> MediaParser:
        return self._parser

    def get_import_strategy(self) -> ImportStrategy:
        return self._strategy

    def get_builtin_plugins(self) -> tuple[type[BasePlugin[Any]], ...]:
        """Expose OpenLibrary, Hardcover & Google Books strictly when `books` is enabled."""
        return (
            OpenLibraryMetadataProviderPlugin,
            HardcoverMetadataProviderPlugin,
            GoogleBooksMetadataProviderPlugin,
        )

    def build_router(self) -> APIRouter:
        router = super().build_router()
        # Strip generic scaffold /naming, /naming/preview, and /manual-import so Books owns them
        router.routes[:] = [
            r
            for r in router.routes
            if not (
                (
                    getattr(r, "path", "").endswith("/manual-import")
                    and "POST" in (getattr(r, "methods", None) or set())
                )
                or (
                    getattr(r, "path", "").endswith("/naming/preview")
                    and "POST" in (getattr(r, "methods", None) or set())
                )
                or (
                    getattr(r, "path", "").endswith("/naming")
                    and bool({"GET", "PUT"} & (getattr(r, "methods", None) or set()))
                )
            )
        ]
        router.include_router(build_books_router())
        return router


def create_module() -> BooksMediaModule:
    return BooksMediaModule()
