"""Self-contained TV Series Media Module (`008-media-tv-series`, Principles III & IV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.importing.strategy import ImportStrategy
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.media._scaffold import FoundationalMediaModule
from media_harvester.media.tv.metadata_providers import (
    TmdbTvMetadataProviderPlugin,
    TvdbV4MetadataProviderPlugin,
)
from media_harvester.media.tv.parser import TvMediaParser
from media_harvester.media.tv.router import build_tv_router
from media_harvester.media.tv.strategy import TvImportStrategy


class TvMediaModule(FoundationalMediaModule):
    """Complete, isolated TV Series domain module loaded ONLY when `tv` is enabled."""

    def __init__(self) -> None:
        super().__init__(
            media_type="tv",
            display_name="TV Series",
            icon="tv",
            accent_color="#06b6d4",
            accent_name="cyan",
        )
        self._parser = TvMediaParser()
        self._strategy = TvImportStrategy()

    def get_migrations_path(self) -> Path | None:
        return Path(__file__).resolve().parent / "migrations"

    def get_media_parser(self) -> MediaParser:
        return self._parser

    def get_import_strategy(self) -> ImportStrategy:
        return self._strategy

    def get_builtin_plugins(self) -> tuple[type[BasePlugin[Any]], ...]:
        """Expose TMDB TV and TheTVDB v4 providers strictly when `tv` is enabled."""
        return (TmdbTvMetadataProviderPlugin, TvdbV4MetadataProviderPlugin)

    def build_router(self) -> APIRouter:
        router = super().build_router()
        # Strip generic scaffold POST /manual-import so TV owns `/manual-import`
        router.routes[:] = [
            r
            for r in router.routes
            if not (
                getattr(r, "path", "").endswith("/manual-import")
                and "POST" in (getattr(r, "methods", None) or set())
            )
        ]
        router.include_router(build_tv_router())
        return router


def create_module() -> TvMediaModule:
    return TvMediaModule()
