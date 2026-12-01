"""Built-in Torznab (Torrent, Prowlarr & Jackett compatible) IndexerPlugin."""

from __future__ import annotations

from typing import ClassVar

from media_harvester.core.indexers.nab import NabBaseConfig, NabIndexerBase
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    IndexerProtocol,
    PluginConfigSchema,
    PluginMetadata,
)


class TorznabConfig(NabBaseConfig):
    """Declarative configuration schema for built-in Torznab torrent indexers."""


class TorznabIndexerPlugin(NabIndexerBase[TorznabConfig]):
    """Built-in Torznab XML plugin dogfooding the public IndexerPlugin contract."""

    protocol: ClassVar[IndexerProtocol] = "torrent"
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="torznab",
        name="Torznab (Torrent / Prowlarr / Jackett)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="indexers",
        author="Media Harvester Core",
        description=(
            "Built-in Torznab XML indexer supporting Torrent trackers, Prowlarr, and Jackett "
            "with capability discovery, swarm stats, freeleech flags, and descriptor validation."
        ),
        capabilities={
            "protocol": "torrent",
            "supports_caps": True,
            "supports_search": True,
            "supports_rss": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = TorznabConfig
