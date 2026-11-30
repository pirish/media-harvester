from __future__ import annotations

import importlib
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from media_harvester.core.config import MediaType
from media_harvester.core.modules.contracts import MediaModule, MediaModuleDescriptor

_BUILTIN_MODULE_PATHS: dict[MediaType, str] = {
    "movies": "media_harvester.media.movies.module",
    "audiobooks": "media_harvester.media.audiobooks.module",
    "tv": "media_harvester.media.tv.module",
    "music": "media_harvester.media.music.module",
    "books": "media_harvester.media.books.module",
}


class MediaModuleRegistry:
    """Conditionally loads and exposes MediaModule implementations ONLY for enabled media types."""

    def __init__(
        self,
        enabled_media_types: Sequence[MediaType],
        *,
        custom_modules: dict[MediaType, MediaModule] | None = None,
    ) -> None:
        self._enabled_order: tuple[MediaType, ...] = tuple(enabled_media_types)
        self._modules: dict[MediaType, MediaModule] = {}

        for media_type in self._enabled_order:
            if custom_modules is not None and media_type in custom_modules:
                module = custom_modules[media_type]
            else:
                module_path = _BUILTIN_MODULE_PATHS[media_type]
                imported = importlib.import_module(module_path)
                factory = imported.create_module
                module = cast(MediaModule, factory())
            if module.descriptor.media_type != media_type:
                raise ValueError(
                    f"Module descriptor mismatch: expected '{media_type}', "
                    f"got '{module.descriptor.media_type}'"
                )
            self._modules[media_type] = module

    @property
    def enabled_media_types(self) -> tuple[MediaType, ...]:
        return self._enabled_order

    def is_enabled(self, media_type: str) -> bool:
        return media_type in self._modules

    def all_modules(self) -> list[MediaModule]:
        return [self._modules[mt] for mt in self._enabled_order]

    def descriptors(
        self, *, allowed_media_types: Sequence[MediaType] | None = None
    ) -> list[MediaModuleDescriptor]:
        if allowed_media_types is None:
            return [self._modules[mt].descriptor for mt in self._enabled_order]
        allowed_set = set(allowed_media_types)
        return [self._modules[mt].descriptor for mt in self._enabled_order if mt in allowed_set]

    def migration_paths(self) -> list[Path]:
        paths: list[Path] = []
        for module in self.all_modules():
            mpath = module.get_migrations_path()
            if mpath is not None and mpath.exists():
                paths.append(mpath)
        return paths
