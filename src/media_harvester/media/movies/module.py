"""Self-contained Movies Media Module (`006-media-movies`, Constitution Principles III & IV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.importing.strategy import ImportStrategy
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.media._scaffold import FoundationalMediaModule
from media_harvester.media.movies.parser import MoviesMediaParser
from media_harvester.media.movies.router import build_movies_router
from media_harvester.media.movies.strategy import MoviesImportStrategy
from media_harvester.media.movies.tmdb import TmdbMetadataProviderPlugin


class MoviesMediaModule(FoundationalMediaModule):
    """Complete, isolated Movies domain module loaded ONLY when `movies` is enabled."""

    def __init__(self) -> None:
        super().__init__(
            media_type="movies",
            display_name="Movies",
            icon="film",
            accent_color="#f59e0b",
            accent_name="amber",
        )
        self._parser = MoviesMediaParser()
        self._strategy = MoviesImportStrategy()

    def get_migrations_path(self) -> Path | None:
        return Path(__file__).resolve().parent / "migrations"

    def get_media_parser(self) -> MediaParser:
        return self._parser

    def get_import_strategy(self) -> ImportStrategy:
        return self._strategy

    def get_builtin_plugins(self) -> tuple[type[BasePlugin[Any]], ...]:
        """Expose TMDB Metadata Provider strictly when `movies` is enabled (Principle III)."""
        return (TmdbMetadataProviderPlugin,)

    def build_router(self) -> APIRouter:
        router = super().build_router()
        router.include_router(build_movies_router())
        return router


def create_module() -> MoviesMediaModule:
    return MoviesMediaModule()
