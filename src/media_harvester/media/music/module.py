"""Self-contained Music Media Module (`009-media-music`, Principles III & IV)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter

from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.importing.strategy import ImportStrategy
from media_harvester.core.plugins.contracts import BasePlugin
from media_harvester.media._scaffold import FoundationalMediaModule
from media_harvester.media.music.metadata_providers import MusicBrainzMetadataProviderPlugin
from media_harvester.media.music.parser import MusicMediaParser
from media_harvester.media.music.router import build_music_router
from media_harvester.media.music.strategy import MusicImportStrategy


class MusicMediaModule(FoundationalMediaModule):
    """Complete, isolated Music domain module loaded ONLY when `music` is enabled."""

    def __init__(self) -> None:
        super().__init__(
            media_type="music",
            display_name="Music",
            icon="music",
            accent_color="#10b981",
            accent_name="emerald",
        )
        self._parser = MusicMediaParser()
        self._strategy = MusicImportStrategy()

    def get_migrations_path(self) -> Path | None:
        return Path(__file__).resolve().parent / "migrations"

    def get_media_parser(self) -> MediaParser:
        return self._parser

    def get_import_strategy(self) -> ImportStrategy:
        return self._strategy

    def get_builtin_plugins(self) -> tuple[type[BasePlugin[Any]], ...]:
        """Expose zero-key MusicBrainz provider strictly when `music` is enabled."""
        return (MusicBrainzMetadataProviderPlugin,)

    def build_router(self) -> APIRouter:
        router = super().build_router()
        # Strip generic scaffold POST /manual-import and POST /naming/preview so Music owns them
        router.routes[:] = [
            r
            for r in router.routes
            if not (
                (
                    getattr(r, "path", "").endswith("/manual-import")
                    or getattr(r, "path", "").endswith("/naming/preview")
                )
                and "POST" in (getattr(r, "methods", None) or set())
            )
        ]
        router.include_router(build_music_router())
        return router


def create_module() -> MusicMediaModule:
    return MusicMediaModule()
