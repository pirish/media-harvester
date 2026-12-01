"""Protocol-aware Torrent, Usenet & custom website indexer framework (Feature 003)."""

from __future__ import annotations

from media_harvester.core.indexers.bencode import (
    TorrentMetadataSummary,
    normalize_info_hash,
    parse_torrent_metadata,
    validate_magnet_uri,
)
from media_harvester.core.indexers.cache import IndexerSearchCache
from media_harvester.core.indexers.models import (
    DEFAULT_MEDIA_CATEGORIES,
    BaseIndexerConfig,
    DescriptorValidationError,
    IndexerQuotaExceededError,
    IndexerQuotaStateDTO,
    IndexerSearchWarning,
    IndexerSummaryDTO,
    IndexerSyncStateDTO,
    MediaSearchResult,
    NabProtocolError,
)
from media_harvester.core.indexers.nab import NabBaseConfig, NabIndexerBase, NabQuotaExceededError
from media_harvester.core.indexers.newznab import NewznabConfig, NewznabIndexerPlugin
from media_harvester.core.indexers.payload import (
    DEFAULT_MAX_DESCRIPTOR_BYTES,
    fetch_and_validate_descriptor,
    validate_nzb_bytes,
    validate_release_payload,
    validate_torrent_bytes,
)
from media_harvester.core.indexers.quotas import IndexerQuotaService, next_utc_midnight
from media_harvester.core.indexers.rss import IndexerRssSyncService, RssSyncSummary
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.indexers.torznab import TorznabConfig, TorznabIndexerPlugin

__all__ = [
    "DEFAULT_MAX_DESCRIPTOR_BYTES",
    "DEFAULT_MEDIA_CATEGORIES",
    "BaseIndexerConfig",
    "DescriptorValidationError",
    "IndexerOrchestrationService",
    "IndexerQuotaExceededError",
    "IndexerQuotaService",
    "IndexerQuotaStateDTO",
    "IndexerRssSyncService",
    "IndexerSearchCache",
    "IndexerSearchWarning",
    "IndexerSummaryDTO",
    "IndexerSyncStateDTO",
    "MediaSearchResult",
    "NabBaseConfig",
    "NabIndexerBase",
    "NabProtocolError",
    "NabQuotaExceededError",
    "NewznabConfig",
    "NewznabIndexerPlugin",
    "RssSyncSummary",
    "TorrentMetadataSummary",
    "TorznabConfig",
    "TorznabIndexerPlugin",
    "fetch_and_validate_descriptor",
    "next_utc_midnight",
    "normalize_info_hash",
    "parse_torrent_metadata",
    "validate_magnet_uri",
    "validate_nzb_bytes",
    "validate_release_payload",
    "validate_torrent_bytes",
]
