from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog

from media_harvester.core.plugins.contracts import (
    BasePlugin,
    PluginCategory,
    PluginSource,
)
from media_harvester.core.plugins.discovery import (
    DiscoveredPluginRecord,
    EntryPointsFn,
    PluginDescriptorDTO,
    discover_plugins,
)
from media_harvester.core.plugins.schema import PluginSchemaDTO, extract_plugin_schema

logger = structlog.get_logger(__name__)

_SOURCE_PRECEDENCE: dict[PluginSource, int] = {
    "builtin": 3,
    "package": 2,
    "local": 1,
}


class PluginRegistry:
    """In-memory registry of startup-discovered plugins with collision & fault diagnostics."""

    def __init__(self, records: Sequence[DiscoveredPluginRecord] = ()) -> None:
        self._available: dict[str, DiscoveredPluginRecord] = {}
        self._diagnostics: list[PluginDescriptorDTO] = []
        for record in records:
            self.register_record(record)

    @classmethod
    def from_discovery(
        cls,
        *,
        builtin_plugins: Sequence[type[BasePlugin[Any]]] = (),
        plugins_dir: Path | None = None,
        plugins_local_enabled: bool = True,
        entry_points_fn: EntryPointsFn | None = None,
    ) -> PluginRegistry:
        records = discover_plugins(
            builtin_plugins=builtin_plugins,
            plugins_dir=plugins_dir,
            plugins_local_enabled=plugins_local_enabled,
            entry_points_fn=entry_points_fn,
        )
        return cls(records)

    def register_record(self, record: DiscoveredPluginRecord) -> None:
        desc = record.descriptor
        if desc.load_status != "available" or record.plugin_cls is None:
            self._diagnostics.append(desc)
            return

        existing = self._available.get(desc.plugin_id)
        if existing is None:
            self._available[desc.plugin_id] = record
            return

        existing_rank = _SOURCE_PRECEDENCE[existing.descriptor.source]
        new_rank = _SOURCE_PRECEDENCE[desc.source]
        if new_rank > existing_rank:
            loser = existing.descriptor
            self._available[desc.plugin_id] = record
            winner = desc
        else:
            loser = desc
            winner = existing.descriptor

        collision_msg = (
            f"Duplicate plugin_id '{desc.plugin_id}': kept {winner.source} "
            f"({winner.source_location}), skipped {loser.source} ({loser.source_location})."
        )
        logger.warning("plugin_id_collision", plugin_id=desc.plugin_id, detail=collision_msg)
        self._diagnostics.append(
            loser.model_copy(
                update={
                    "load_status": "collision",
                    "load_error": collision_msg,
                }
            )
        )

    def get_plugin_class(self, plugin_id: str) -> type[BasePlugin[Any]] | None:
        rec = self._available.get(plugin_id)
        return rec.plugin_cls if rec is not None else None

    def get_descriptor(self, plugin_id: str) -> PluginDescriptorDTO | None:
        rec = self._available.get(plugin_id)
        if rec is not None:
            return rec.descriptor
        for diag in self._diagnostics:
            if diag.plugin_id == plugin_id:
                return diag
        return None

    def is_available(self, plugin_id: str) -> bool:
        return plugin_id in self._available

    def list_descriptors(
        self,
        *,
        category: PluginCategory | None = None,
        include_failed: bool = True,
    ) -> list[PluginDescriptorDTO]:
        items = [rec.descriptor for rec in self._available.values()]
        if include_failed:
            items.extend(self._diagnostics)
        if category is not None:
            items = [d for d in items if d.category == category]
        items.sort(key=lambda d: (d.category, d.plugin_id, d.load_status))
        return items

    def list_available_by_category(
        self, category: PluginCategory
    ) -> list[tuple[PluginDescriptorDTO, type[BasePlugin[Any]]]]:
        out: list[tuple[PluginDescriptorDTO, type[BasePlugin[Any]]]] = []
        for rec in self._available.values():
            if rec.descriptor.category == category and rec.plugin_cls is not None:
                out.append((rec.descriptor, rec.plugin_cls))
        out.sort(key=lambda pair: pair[0].plugin_id)
        return out

    def diagnostics(self) -> list[PluginDescriptorDTO]:
        return list(self._diagnostics)

    def get_schema(self, plugin_id: str) -> PluginSchemaDTO | None:
        rec = self._available.get(plugin_id)
        if rec is None or rec.plugin_cls is None:
            return None
        return extract_plugin_schema(
            plugin_id=rec.descriptor.plugin_id,
            category=rec.descriptor.category,
            api_version=rec.descriptor.api_version,
            config_cls=rec.plugin_cls.config_schema,
        )
