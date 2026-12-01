"""Strictly delegated download client orchestration package (Feature 004)."""

from __future__ import annotations

from media_harvester.core.downloads.blocklist import BlocklistService, normalize_release_title
from media_harvester.core.downloads.delay import DelayDecision, DelayProfileService
from media_harvester.core.downloads.health import DownloadPathsHealthCheck
from media_harvester.core.downloads.models import (
    DEFAULT_DOWNLOAD_CATEGORIES,
    BaseDownloadClientConfig,
    BlocklistEntryDTO,
    DelayProfileDTO,
    DownloadBlocklistedError,
    DownloadClientProtocolError,
    DownloadClientSummaryDTO,
    DownloadClientUnavailableError,
    DownloadHistoryEventDTO,
    DownloadHistoryEventType,
    QueueSyncResultDTO,
    RemotePathMappingDTO,
    TrackedDownloadDTO,
    TrackedDownloadStatus,
)
from media_harvester.core.downloads.paths import RemotePathMapper, normalize_path_separators

__all__ = [
    "DEFAULT_DOWNLOAD_CATEGORIES",
    "BaseDownloadClientConfig",
    "BlocklistEntryDTO",
    "BlocklistService",
    "DelayDecision",
    "DelayProfileDTO",
    "DelayProfileService",
    "DownloadBlocklistedError",
    "DownloadClientProtocolError",
    "DownloadClientSummaryDTO",
    "DownloadClientUnavailableError",
    "DownloadHistoryEventDTO",
    "DownloadHistoryEventType",
    "DownloadPathsHealthCheck",
    "QueueSyncResultDTO",
    "RemotePathMapper",
    "RemotePathMappingDTO",
    "TrackedDownloadDTO",
    "TrackedDownloadStatus",
    "normalize_path_separators",
    "normalize_release_title",
]
