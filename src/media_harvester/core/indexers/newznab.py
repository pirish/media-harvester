"""Built-in Newznab (Usenet) IndexerPlugin."""

from __future__ import annotations

from typing import ClassVar

from media_harvester.core.indexers.nab import NabBaseConfig, NabIndexerBase
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    IndexerProtocol,
    PluginConfigSchema,
    PluginMetadata,
)


class NewznabConfig(NabBaseConfig):
    """Declarative configuration schema for built-in Newznab Usenet indexers."""


class NewznabIndexerPlugin(NabIndexerBase[NewznabConfig]):
    """Built-in Newznab XML plugin dogfooding the public IndexerPlugin contract."""

    protocol: ClassVar[IndexerProtocol] = "usenet"
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="newznab",
        name="Newznab (Usenet)",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="indexers",
        author="Media Harvester Core",
        description=(
            "Built-in Newznab XML indexer for Usenet providers with capability discovery, "
            "retention & password flags, quota handling, and validated .nzb descriptor fetching."
        ),
        capabilities={
            "protocol": "usenet",
            "supports_caps": True,
            "supports_search": True,
            "supports_rss": True,
        },
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = NewznabConfig
