"""Self-contained Audiobooks Media Module (`007-media-audiobooks`, Principles III & IV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.importing.strategy import ImportStrategy
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.media._scaffold import FoundationalMediaModule
from media_harvester.media.audiobooks.metadata_provider import AudnexusMetadataProviderPlugin
from media_harvester.media.audiobooks.parser import AudiobooksMediaParser
from media_harvester.media.audiobooks.router import build_audiobooks_router
from media_harvester.media.audiobooks.strategy import AudiobooksImportStrategy


class AudiobooksMediaModule(FoundationalMediaModule):
    """Complete, isolated Audiobooks domain module loaded ONLY when `audiobooks` is enabled."""

    def __init__(self) -> None:
        super().__init__(
            media_type="audiobooks",
            display_name="Audiobooks",
            icon="headphones",
            accent_color="#8b5cf6",
            accent_name="violet",
        )
        self._parser = AudiobooksMediaParser()
        self._strategy = AudiobooksImportStrategy()

    def get_migrations_path(self) -> Path | None:
        return Path(__file__).resolve().parent / "migrations"

    def get_media_parser(self) -> MediaParser:
        return self._parser

    def get_import_strategy(self) -> ImportStrategy:
        return self._strategy

    def get_builtin_plugins(self) -> tuple[type[BasePlugin[Any]], ...]:
        """Expose Audnexus/OpenLibrary provider strictly when `audiobooks` is enabled."""
        return (AudnexusMetadataProviderPlugin,)

    def build_router(self) -> APIRouter:
        router = super().build_router()
        # Replace generic scaffold POST /manual-import with Audiobooks' duration-aware Manual Import
        router.routes[:] = [
            r
            for r in router.routes
            if not (
                getattr(r, "path", "").endswith("/manual-import")
                and "POST" in (getattr(r, "methods", None) or set())
            )
        ]
        router.include_router(build_audiobooks_router())
        return router


def create_module() -> AudiobooksMediaModule:
    return AudiobooksMediaModule()
