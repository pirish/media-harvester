"""Catalog of built-in Media Harvester plugins dogfooding the public plugin API."""

from __future__ import annotations

from typing import Any

from media_harvester.core.indexers.newznab import NewznabIndexerPlugin
from media_harvester.core.indexers.torznab import TorznabIndexerPlugin
from media_harvester.core.plugins.contracts import BasePlugin

BUILTIN_PLUGINS: tuple[type[BasePlugin[Any]], ...] = (
    TorznabIndexerPlugin,
    NewznabIndexerPlugin,
)

BUILTIN_INDEXER_PLUGIN_IDS: frozenset[str] = frozenset(
    {
        TorznabIndexerPlugin.metadata.plugin_id,
        NewznabIndexerPlugin.metadata.plugin_id,
    }
)
