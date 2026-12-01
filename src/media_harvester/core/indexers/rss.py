"""Per-media-type scheduled RSS Sync service with persisted cursor & Feature 005 listener seam."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, cast

import httpx
import structlog
from pydantic import BaseModel, Field

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import IndexerSyncState
from media_harvester.core.events import EventBus
from media_harvester.core.indexers.models import (
    BaseIndexerConfig,
    IndexerQuotaExceededError,
    IndexerSearchWarning,
)
from media_harvester.core.indexers.nab import NabQuotaExceededError
from media_harvester.core.indexers.quotas import IndexerQuotaService
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    IndexerPlugin,
    PluginContext,
    ReleaseCandidate,
    RssQuery,
)
from media_harvester.core.plugins.guard import (
    PluginCircuitOpenError,
    PluginExecutionError,
    PluginExecutionGuard,
)
from media_harvester.core.plugins.http import PluginRateLimitError, create_plugin_http_client
from media_harvester.core.plugins.service import PluginInstanceService, ResolvedPluginInstance

logger = structlog.get_logger(__name__)

RssDiscoveryListener = Callable[[MediaType, list[ReleaseCandidate]], Awaitable[None]]


class RssSyncSummary(BaseModel):
    media_type: MediaType
    indexers_polled: int = 0
    indexers_skipped: int = 0
    new_candidates: list[ReleaseCandidate] = Field(default_factory=list)
    warnings: list[IndexerSearchWarning] = Field(default_factory=list)


class IndexerRssSyncService:
    """Polls RSS-enabled indexers per enabled media domain with persisted cursor tracking."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        quota_service: IndexerQuotaService,
        indexer_service: IndexerOrchestrationService,
        event_bus: EventBus,
    ) -> None:
        self._config = config
        self._db = db
        self._plugin_service = plugin_service
        self._guard = plugin_guard
        self._quota_service = quota_service
        self._indexer_service = indexer_service
        self._event_bus = event_bus
        self._listeners: list[RssDiscoveryListener] = []

    def register_listener(self, listener: RssDiscoveryListener) -> None:
        """Register an in-process async listener (used by Feature 005 Decision Engine)."""
        if listener not in self._listeners:
            self._listeners.append(listener)

    async def sync_media_type(
        self,
        media_type: MediaType,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        page_size: int | None = None,
        max_pages: int | None = None,
    ) -> RssSyncSummary:
        """Poll all RSS-enabled indexers for a single enabled media type."""
        async with self._db.session() as session:
            all_resolved = await self._plugin_service.resolve_instances(
                session,
                category="indexers",
                media_type=media_type,
                include_open_circuits=True,
            )
            media_retention_default = (
                await self._indexer_service._get_media_default_retention_days(session, media_type)
            )

        summary = RssSyncSummary(media_type=media_type)
        effective_max_pages = max(1, max_pages or self._config.indexer_rss_max_pages)

        for resolved in all_resolved:
            if not issubclass(resolved.plugin_cls, IndexerPlugin):
                summary.indexers_skipped += 1
                continue
            if not bool(getattr(resolved.validated_config, "enable_rss", True)):
                summary.indexers_skipped += 1
                continue

            new_items, warning = await self._sync_single_indexer(
                resolved,
                media_type=media_type,
                media_retention_default=media_retention_default,
                transport=transport,
                page_size=page_size,
                max_pages=effective_max_pages,
            )
            summary.indexers_polled += 1
            if warning is not None:
                summary.warnings.append(warning)
            if new_items:
                summary.new_candidates.extend(new_items)
                await self._event_bus.publish(
                    "indexer.rss.discovered",
                    {
                        "media_type": media_type,
                        "indexer_id": resolved.dto.instance_id,
                        "indexer_name": resolved.dto.display_name,
                        "candidate_count": len(new_items),
                        "candidates": [c.model_dump(mode="json") for c in new_items],
                    },
                    media_type=media_type,
                )

        if summary.new_candidates:
            for listener in list(self._listeners):
                try:
                    await listener(media_type, list(summary.new_candidates))
                except Exception as exc:
                    logger.warning(
                        "indexer_rss_listener_failed",
                        media_type=media_type,
                        error=redact_string(str(exc)),
                    )

        return summary

    async def _sync_single_indexer(
        self,
        resolved: ResolvedPluginInstance,
        *,
        media_type: MediaType,
        media_retention_default: int | None,
        transport: httpx.AsyncBaseTransport | None,
        page_size: int | None,
        max_pages: int,
    ) -> tuple[list[ReleaseCandidate], IndexerSearchWarning | None]:
        inst_id = resolved.dto.instance_id
        inst_name = resolved.dto.display_name
        cfg = resolved.validated_config
        plugin = cast(IndexerPlugin[Any], resolved.plugin_cls())

        async with self._db.session() as session:
            sync_row = await session.get(IndexerSyncState, (inst_id, media_type))
            previous_cursor = sync_row.last_seen_guid if sync_row is not None else None
            cached_caps = await self._indexer_service.get_cached_capabilities(session, inst_id)

        eff_page_size = page_size or (
            min(cached_caps.default_limit, 100) if cached_caps is not None else 100
        )
        eff_categories = (
            cfg.categories_for_media_type(media_type) if isinstance(cfg, BaseIndexerConfig) else []
        )

        # Clarification Q4: initial sync (no cursor) fetches 1 page ONLY; catch-up caps at max_pages
        pages_allowed = 1 if previous_cursor is None else max_pages
        timeout = (
            resolved.execution_policy.timeout_seconds
            if resolved.execution_policy and resolved.execution_policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        max_daily_queries = getattr(cfg, "max_daily_queries", None)

        unseen: list[ReleaseCandidate] = []
        seen_in_cycle: set[str] = set()
        now = utcnow()
        hit_cursor = False

        for page_idx in range(pages_allowed):
            try:
                await self._quota_service.check_and_consume_query(
                    inst_id,
                    max_daily_queries=max_daily_queries,
                )
            except IndexerQuotaExceededError as exc:
                return (
                    [],
                    IndexerSearchWarning(
                        indexer_id=inst_id,
                        indexer_name=inst_name,
                        code=exc.code,
                        message=str(exc),
                    ),
                )

            rss_query = RssQuery(
                media_type=media_type,
                categories=eff_categories,
                limit=eff_page_size,
                offset=page_idx * eff_page_size,
            )

            async def _fetch_page(q: RssQuery = rss_query) -> list[ReleaseCandidate]:
                async with create_plugin_http_client(
                    self._config, timeout_seconds=timeout, transport=transport
                ) as http_client:
                    ctx = PluginContext(
                        instance_id=inst_id,
                        plugin_id=resolved.dto.plugin_id,
                        http_client=http_client,
                        logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                    )
                    return await plugin.fetch_rss(cfg, ctx, q)

            try:
                raw_page = await self._guard.execute(
                    instance_id=inst_id,
                    operation=_fetch_page,
                    policy=resolved.execution_policy,
                    media_type=media_type,
                )
            except (NabQuotaExceededError, PluginRateLimitError) as exc:
                await self._quota_service.record_upstream_pause(
                    inst_id,
                    reason=str(exc),
                    retry_after_seconds=exc.retry_after_seconds,
                )
                return (
                    [],
                    IndexerSearchWarning(
                        indexer_id=inst_id,
                        indexer_name=inst_name,
                        code="INDEXER_QUOTA_EXCEEDED",
                        message=redact_string(str(exc)),
                    ),
                )
            except (PluginCircuitOpenError, PluginExecutionError) as exc:
                return (
                    [],
                    IndexerSearchWarning(
                        indexer_id=inst_id,
                        indexer_name=inst_name,
                        code=exc.code,
                        message=str(exc),
                    ),
                )
            except Exception as exc:
                return (
                    [],
                    IndexerSearchWarning(
                        indexer_id=inst_id,
                        indexer_name=inst_name,
                        code="INDEXER_RSS_ERROR",
                        message=redact_string(f"{type(exc).__name__}: {exc}"),
                    ),
                )

            if not raw_page:
                break

            decorated = self._indexer_service._decorate_candidates(
                raw_page,
                resolved=resolved,
                media_retention_default=media_retention_default,
                now=now,
            )
            for item in decorated:
                if previous_cursor is not None and item.guid == previous_cursor:
                    hit_cursor = True
                    break
                if item.guid in seen_in_cycle:
                    continue
                seen_in_cycle.add(item.guid)
                unseen.append(item)

            if hit_cursor or len(raw_page) < eff_page_size:
                break

        # Persist updated cursor state per (instance_id, media_type)
        async with self._db.session() as session:
            row = await session.get(IndexerSyncState, (inst_id, media_type))
            if row is None:
                row = IndexerSyncState(
                    instance_id=inst_id,
                    media_type=media_type,
                    last_seen_guid=None,
                    last_seen_published_at=None,
                    last_synced_at=now,
                    last_item_count=0,
                    updated_at=now,
                )
                session.add(row)
            if unseen:
                row.last_seen_guid = unseen[0].guid
                row.last_seen_published_at = unseen[0].published_at
            row.last_synced_at = now
            row.last_item_count = len(unseen)
            row.updated_at = now
            await session.commit()

        return unseen, None
