"""Indexer orchestration: capabilities cache, concurrent fan-out search & payload guard."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from typing import Any, Literal, cast

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    IndexerCapabilitiesCache,
    IndexerQuotaState,
    IndexerSyncState,
    ScopedSetting,
)
from media_harvester.core.indexers.cache import IndexerSearchCache
from media_harvester.core.indexers.models import (
    BaseIndexerConfig,
    DescriptorValidationError,
    IndexerSearchWarning,
    IndexerSummaryDTO,
    IndexerSyncStateDTO,
    MediaSearchResult,
)
from media_harvester.core.indexers.nab import NabQuotaExceededError
from media_harvester.core.indexers.payload import validate_release_payload
from media_harvester.core.indexers.quotas import IndexerQuotaService, quota_row_to_dto
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.builtins import BUILTIN_INDEXER_PLUGIN_IDS
from media_harvester.core.plugins.contracts import (
    ConnectionTestResult,
    IndexerCapabilities,
    IndexerPlugin,
    IndexerProtocol,
    PluginContext,
    ReleaseCandidate,
    ReleasePayload,
    SearchQuery,
)
from media_harvester.core.plugins.guard import (
    PluginCircuitOpenError,
    PluginExecutionError,
    PluginExecutionGuard,
)
from media_harvester.core.plugins.http import PluginRateLimitError, create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import (
    PluginInstanceDTO,
    PluginInstanceService,
    PluginNotFoundError,
    ResolvedPluginInstance,
)

logger = structlog.get_logger(__name__)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _sync_row_to_dto(row: IndexerSyncState) -> IndexerSyncStateDTO:
    return IndexerSyncStateDTO(
        instance_id=row.instance_id,
        media_type=cast(MediaType, row.media_type),
        last_seen_guid=row.last_seen_guid,
        last_seen_published_at=_ensure_utc(row.last_seen_published_at),
        last_synced_at=_ensure_utc(row.last_synced_at),
        last_item_count=row.last_item_count,
    )


def _caps_row_to_model(row: IndexerCapabilitiesCache | None) -> IndexerCapabilities | None:
    if row is None:
        return None
    try:
        caps = IndexerCapabilities.model_validate_json(row.capabilities_json)
    except Exception:
        return None
    if caps.cached_at is None:
        caps = caps.model_copy(update={"cached_at": _ensure_utc(row.cached_at)})
    return caps


def _resolve_protocol(
    registry: PluginRegistry,
    dto: PluginInstanceDTO,
) -> IndexerProtocol:
    plugin_cls = registry.get_plugin_class(dto.plugin_id)
    if plugin_cls is not None and issubclass(plugin_cls, IndexerPlugin):
        configured = dto.settings.get("protocol")
        if configured in ("torrent", "usenet"):
            return cast(IndexerProtocol, configured)
        return plugin_cls.protocol
    configured = dto.settings.get("protocol")
    if configured in ("torrent", "usenet"):
        return cast(IndexerProtocol, configured)
    return "torrent"


def _int_setting(settings: dict[str, Any], key: str) -> int | None:
    raw = settings.get(key)
    if isinstance(raw, bool) or raw is None or raw == "":
        return None
    try:
        val = int(raw)
        return val if val >= 0 else None
    except (TypeError, ValueError):
        return None


def _bool_setting(settings: dict[str, Any], key: str, default: bool = True) -> bool:
    raw = settings.get(key)
    return default if raw is None else bool(raw)


def normalize_and_sort_candidates(
    candidates: list[ReleaseCandidate],
    *,
    now: datetime | None = None,
) -> list[ReleaseCandidate]:
    """Deduplicate intra-indexer (indexer_id, guid) and sort by priority ASC, published DESC."""
    current = _ensure_utc(now) or utcnow()
    seen: set[tuple[str, str]] = set()
    deduped: list[ReleaseCandidate] = []

    for item in candidates:
        key = (item.indexer_id, item.guid)
        if key in seen:
            continue
        seen.add(key)

        pub = _ensure_utc(item.published_at)
        age = item.age_hours
        if age is None and pub is not None:
            age = round(max(0.0, (current - pub).total_seconds() / 3600.0), 2)
        flags = sorted(set(item.flags))
        deduped.append(
            item.model_copy(
                update={
                    "published_at": pub,
                    "age_hours": age,
                    "flags": flags,
                }
            )
        )

    deduped.sort(
        key=lambda c: (
            c.indexer_priority,
            -(c.published_at.timestamp()) if c.published_at is not None else float("inf"),
            c.title.lower(),
            c.guid,
        )
    )
    return deduped


class IndexerOrchestrationService:
    """Manages indexer capabilities, concurrent fan-out search, and host-boundary payload fetch."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        registry: PluginRegistry,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        quota_service: IndexerQuotaService,
        search_cache: IndexerSearchCache | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._registry = registry
        self._plugin_service = plugin_service
        self._guard = plugin_guard
        self._quota_service = quota_service
        self.search_cache = search_cache or IndexerSearchCache(
            ttl_seconds=float(config.indexer_search_cache_ttl_seconds),
            max_entries=config.indexer_search_cache_max_entries,
        )

    async def _build_summary(
        self,
        session: AsyncSession,
        dto: PluginInstanceDTO,
    ) -> IndexerSummaryDTO:
        caps_row = await session.get(IndexerCapabilitiesCache, dto.instance_id)
        quota_row = await session.get(IndexerQuotaState, dto.instance_id)
        sync_rows = (
            await session.execute(
                select(IndexerSyncState)
                .where(IndexerSyncState.instance_id == dto.instance_id)
                .order_by(IndexerSyncState.media_type.asc())
            )
        ).scalars().all()

        return IndexerSummaryDTO(
            instance_id=dto.instance_id,
            plugin_id=dto.plugin_id,
            display_name=dto.display_name,
            protocol=_resolve_protocol(self._registry, dto),
            enabled=dto.enabled,
            priority=dto.priority,
            status=dto.status,
            media_types=dto.media_types,
            enable_rss=_bool_setting(dto.settings, "enable_rss", True),
            enable_automatic_search=_bool_setting(dto.settings, "enable_automatic_search", True),
            enable_interactive_search=_bool_setting(
                dto.settings, "enable_interactive_search", True
            ),
            capabilities=_caps_row_to_model(caps_row),
            quota=quota_row_to_dto(
                quota_row,
                dto.instance_id,
                max_daily_queries=_int_setting(dto.settings, "max_daily_queries"),
                max_daily_grabs=_int_setting(dto.settings, "max_daily_grabs"),
            ),
            sync_states=[_sync_row_to_dto(r) for r in sync_rows],
        )

    async def list_indexer_summaries(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType | None = None,
        principal: Principal | None = None,
    ) -> list[IndexerSummaryDTO]:
        instances = await self._plugin_service.list_instances(
            session,
            category="indexers",
            media_type=media_type,
            principal=principal,
        )
        return [await self._build_summary(session, inst) for inst in instances]

    async def get_indexer_summary(
        self,
        session: AsyncSession,
        instance_id: str,
    ) -> IndexerSummaryDTO | None:
        inst = await self._plugin_service.get_instance(session, instance_id)
        if inst is None or inst.category != "indexers":
            return None
        return await self._build_summary(session, inst)

    async def get_cached_capabilities(
        self,
        session: AsyncSession,
        instance_id: str,
    ) -> IndexerCapabilities | None:
        row = await session.get(IndexerCapabilitiesCache, instance_id)
        return _caps_row_to_model(row)

    async def _save_capabilities(
        self,
        instance_id: str,
        capabilities: IndexerCapabilities,
    ) -> IndexerCapabilities:
        now = utcnow()
        stamped = capabilities.model_copy(update={"cached_at": now})
        async with self._db.session() as session:
            row = await session.get(IndexerCapabilitiesCache, instance_id)
            if row is None:
                row = IndexerCapabilitiesCache(
                    instance_id=instance_id,
                    capabilities_json=stamped.model_dump_json(),
                    cached_at=now,
                    updated_at=now,
                )
                session.add(row)
            else:
                row.capabilities_json = stamped.model_dump_json()
                row.cached_at = now
                row.updated_at = now
            await session.commit()
        return stamped

    async def _resolve_single_indexer(
        self,
        session: AsyncSession,
        instance_id: str,
    ) -> ResolvedPluginInstance:
        dto = await self._plugin_service.get_instance(session, instance_id)
        if dto is None or dto.category != "indexers":
            raise PluginNotFoundError(f"Indexer instance '{instance_id}' not found")
        plugin_cls = self._registry.get_plugin_class(dto.plugin_id)
        if plugin_cls is None or not issubclass(plugin_cls, IndexerPlugin):
            raise PluginNotFoundError(
                f"Indexer plugin '{dto.plugin_id}' for instance '{instance_id}' is unavailable"
            )
        from media_harvester.core.db.models import PluginInstance
        from media_harvester.core.plugins.schema import get_secret_field_names

        row = await session.get(PluginInstance, instance_id)
        if row is None:
            raise PluginNotFoundError(f"Indexer instance '{instance_id}' not found")
        stored = json.loads(row.settings_json or "{}")
        secret_fields = get_secret_field_names(plugin_cls.config_schema)
        plain = self._plugin_service._decrypt_stored_settings(
            stored if isinstance(stored, dict) else {}, secret_fields
        )
        validated = plugin_cls.config_schema.model_validate(plain)
        return ResolvedPluginInstance(
            dto=dto,
            plugin_cls=plugin_cls,
            validated_config=validated,
            execution_policy=dto.execution_policy,
        )

    async def refresh_capabilities(
        self,
        instance_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> IndexerCapabilities:
        async with self._db.session() as session:
            resolved = await self._resolve_single_indexer(session, instance_id)

        plugin = cast(IndexerPlugin[Any], resolved.plugin_cls())
        timeout = (
            resolved.execution_policy.timeout_seconds
            if resolved.execution_policy and resolved.execution_policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        media_scope = (
            resolved.dto.media_types[0] if len(resolved.dto.media_types) == 1 else "core"
        )

        async def _op() -> IndexerCapabilities:
            async with create_plugin_http_client(
                self._config, timeout_seconds=timeout, transport=transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id=resolved.dto.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                )
                return await plugin.get_capabilities(resolved.validated_config, ctx)

        try:
            caps = await self._guard.execute(
                instance_id=instance_id,
                operation=_op,
                policy=resolved.execution_policy,
                media_type=media_scope,
            )
        except NabQuotaExceededError as exc:
            await self._quota_service.record_upstream_pause(
                instance_id,
                reason=str(exc),
                retry_after_seconds=exc.retry_after_seconds,
            )
            raise
        except PluginRateLimitError as exc:
            await self._quota_service.record_upstream_pause(
                instance_id,
                reason=str(exc),
                retry_after_seconds=exc.retry_after_seconds,
            )
            raise

        self.search_cache.invalidate_instance(instance_id)
        return await self._save_capabilities(instance_id, caps)

    async def test_and_refresh_capabilities(
        self,
        instance_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[ConnectionTestResult, IndexerCapabilities | None]:
        async with self._db.session() as session:
            dto = await self._plugin_service.get_instance(session, instance_id)
            if dto is None or dto.category != "indexers":
                raise PluginNotFoundError(f"Indexer instance '{instance_id}' not found")
            result = await self._plugin_service.test_saved_instance(
                session, instance_id, transport=transport
            )

        if not result.ok:
            if result.details.get("is_quota_error"):
                await self._quota_service.record_upstream_pause(
                    instance_id,
                    reason=result.message,
                )
            async with self._db.session() as session:
                cached = await self.get_cached_capabilities(session, instance_id)
            return result, cached

        caps: IndexerCapabilities | None
        try:
            caps = await self.refresh_capabilities(instance_id, transport=transport)
        except Exception as exc:
            logger.warning(
                "indexer_caps_refresh_after_test_failed",
                instance_id=instance_id,
                error=redact_string(str(exc)),
            )
            async with self._db.session() as session:
                caps = await self.get_cached_capabilities(session, instance_id)
        return result, caps

    async def _get_media_default_retention_days(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> int | None:
        row = await session.get(ScopedSetting, (f"media:{media_type}", "retention_days"))
        if row is None or row.is_secret:
            return None
        try:
            decoded = json.loads(row.value_json)
            if isinstance(decoded, bool) or decoded is None or decoded == "":
                return None
            val = int(decoded)
            return val if val >= 1 else None
        except (ValueError, TypeError, json.JSONDecodeError):
            return None

    async def search(
        self,
        media_type: MediaType,
        query: SearchQuery,
        *,
        mode: Literal["interactive", "automatic"] = "interactive",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> MediaSearchResult:
        """Concurrently fan out a search across all eligible indexers for media_type."""
        started = time.monotonic()
        effective_query = query.model_copy(update={"media_type": media_type, "mode": mode})

        async with self._db.session() as session:
            all_resolved = await self._plugin_service.resolve_instances(
                session,
                category="indexers",
                media_type=media_type,
                include_open_circuits=True,
            )
            media_retention_default = await self._get_media_default_retention_days(
                session, media_type
            )
            caps_map: dict[str, IndexerCapabilities | None] = {}
            for res in all_resolved:
                caps_map[res.dto.instance_id] = await self.get_cached_capabilities(
                    session, res.dto.instance_id
                )

        toggle_key = (
            "enable_automatic_search" if mode == "automatic" else "enable_interactive_search"
        )
        eligible: list[ResolvedPluginInstance] = [
            res
            for res in all_resolved
            if issubclass(res.plugin_cls, IndexerPlugin)
            and bool(getattr(res.validated_config, toggle_key, True))
        ]

        if not eligible:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return MediaSearchResult(
                media_type=media_type,
                mode=mode,
                candidates=[],
                warnings=[],
                notice=f"No active indexers are enabled for {media_type} ({mode} search).",
                indexers_queried=0,
                indexers_succeeded=0,
                cache_hits=0,
                elapsed_ms=elapsed_ms,
            )

        semaphore = asyncio.Semaphore(self._config.indexer_max_concurrency)
        now = utcnow()

        prepared: list[
            tuple[
                ResolvedPluginInstance,
                list[str],
                str,
                list[ReleaseCandidate] | None,
            ]
        ] = []
        quota_batch_reqs: list[tuple[str, int | None]] = []
        for res in eligible:
            cfg = res.validated_config
            eff_cats = (
                list(effective_query.categories) or cfg.categories_for_media_type(media_type)
                if isinstance(cfg, BaseIndexerConfig)
                else list(effective_query.categories)
            )
            cache_key = IndexerSearchCache.build_key(
                instance_id=res.dto.instance_id,
                media_type=media_type,
                query=effective_query,
                effective_categories=eff_cats,
            )
            cached_items = (
                None if effective_query.bypass_cache else self.search_cache.get(cache_key)
            )
            prepared.append((res, eff_cats, cache_key, cached_items))
            if cached_items is None:
                quota_batch_reqs.append(
                    (res.dto.instance_id, getattr(cfg, "max_daily_queries", None))
                )

        quota_errors = await self._quota_service.check_and_consume_queries_batch(
            quota_batch_reqs, now=now
        )

        async def _query_one(
            entry: tuple[
                ResolvedPluginInstance,
                list[str],
                str,
                list[ReleaseCandidate] | None,
            ],
        ) -> tuple[list[ReleaseCandidate], IndexerSearchWarning | None, bool, bool]:
            resolved, eff_cats, cache_key, cached_items = entry
            inst_id = resolved.dto.instance_id
            inst_name = resolved.dto.display_name
            cfg = resolved.validated_config
            plugin = cast(IndexerPlugin[Any], resolved.plugin_cls())

            if cached_items is not None:
                enriched = self._decorate_candidates(
                    cached_items,
                    resolved=resolved,
                    media_retention_default=media_retention_default,
                    now=now,
                )
                return enriched, None, True, True

            quota_exc = quota_errors.get(inst_id)
            if quota_exc is not None:
                return (
                    [],
                    IndexerSearchWarning(
                        indexer_id=inst_id,
                        indexer_name=inst_name,
                        code=quota_exc.code,
                        message=str(quota_exc),
                    ),
                    False,
                    False,
                )

            timeout = (
                resolved.execution_policy.timeout_seconds
                if resolved.execution_policy
                and resolved.execution_policy.timeout_seconds is not None
                else self._config.plugin_default_timeout_seconds
            )
            per_indexer_query = effective_query.model_copy(update={"categories": eff_cats})
            cached_caps = caps_map.get(inst_id)

            async def _run_plugin() -> list[ReleaseCandidate]:
                async with create_plugin_http_client(
                    self._config, timeout_seconds=timeout, transport=transport
                ) as http_client:
                    ctx = PluginContext(
                        instance_id=inst_id,
                        plugin_id=resolved.dto.plugin_id,
                        http_client=http_client,
                        logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                    )
                    return await plugin.search(
                        cfg, ctx, per_indexer_query, capabilities=cached_caps
                    )

            async with semaphore:
                try:
                    raw_items = await self._guard.execute(
                        instance_id=inst_id,
                        operation=_run_plugin,
                        policy=resolved.execution_policy,
                        media_type=media_type,
                    )
                except NabQuotaExceededError as exc:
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
                            message=str(exc),
                        ),
                        False,
                        False,
                    )
                except PluginRateLimitError as exc:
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
                            code="PLUGIN_RATE_LIMITED",
                            message=redact_string(str(exc)),
                        ),
                        False,
                        False,
                    )
                except PluginCircuitOpenError as exc:
                    return (
                        [],
                        IndexerSearchWarning(
                            indexer_id=inst_id,
                            indexer_name=inst_name,
                            code=exc.code,
                            message=str(exc),
                        ),
                        False,
                        False,
                    )
                except PluginExecutionError as exc:
                    return (
                        [],
                        IndexerSearchWarning(
                            indexer_id=inst_id,
                            indexer_name=inst_name,
                            code=exc.code,
                            message=str(exc),
                        ),
                        False,
                        False,
                    )
                except Exception as exc:
                    return (
                        [],
                        IndexerSearchWarning(
                            indexer_id=inst_id,
                            indexer_name=inst_name,
                            code="INDEXER_SEARCH_ERROR",
                            message=redact_string(f"{type(exc).__name__}: {exc}"),
                        ),
                        False,
                        False,
                    )

            self.search_cache.set(cache_key, raw_items)
            enriched = self._decorate_candidates(
                raw_items,
                resolved=resolved,
                media_retention_default=media_retention_default,
                now=now,
            )
            return enriched, None, True, False

        outcomes = await asyncio.gather(*(_query_one(entry) for entry in prepared))

        all_candidates: list[ReleaseCandidate] = []
        warnings: list[IndexerSearchWarning] = []
        succeeded = 0
        cache_hits = 0

        for items, warning, ok, from_cache in outcomes:
            if ok:
                succeeded += 1
                all_candidates.extend(items)
            if from_cache:
                cache_hits += 1
            if warning is not None:
                warnings.append(warning)

        normalized = normalize_and_sort_candidates(all_candidates, now=now)
        elapsed_ms = int((time.monotonic() - started) * 1000)

        return MediaSearchResult(
            media_type=media_type,
            mode=mode,
            candidates=normalized,
            warnings=warnings,
            notice=None,
            indexers_queried=len(eligible),
            indexers_succeeded=succeeded,
            cache_hits=cache_hits,
            elapsed_ms=elapsed_ms,
        )

    def _decorate_candidates(
        self,
        items: list[ReleaseCandidate],
        *,
        resolved: ResolvedPluginInstance,
        media_retention_default: int | None,
        now: datetime,
    ) -> list[ReleaseCandidate]:
        cfg = resolved.validated_config
        min_seeders: int | None = getattr(cfg, "minimum_seeders", None)
        seed_ratio: float | None = getattr(cfg, "seed_ratio", None)
        seed_time: int | None = getattr(cfg, "seed_time_minutes", None)
        cfg_retention: int | None = getattr(cfg, "retention_days", None)
        effective_retention = (
            cfg_retention if cfg_retention is not None else media_retention_default
        )

        decorated: list[ReleaseCandidate] = []
        for item in items:
            pub = _ensure_utc(item.published_at)
            age = item.age_hours
            if age is None and pub is not None:
                age = round(max(0.0, (now - pub).total_seconds() / 3600.0), 2)

            flags = set(item.flags)
            if (
                item.protocol == "torrent"
                and min_seeders is not None
                and (item.seeders if item.seeders is not None else 0) < min_seeders
            ):
                flags.add("below_minimum_seeders")
            if (
                item.protocol == "usenet"
                and effective_retention is not None
                and age is not None
                and age > float(effective_retention) * 24.0
            ):
                flags.add("exceeds_retention")

            decorated.append(
                item.model_copy(
                    update={
                        "indexer_id": resolved.dto.instance_id,
                        "indexer_name": resolved.dto.display_name,
                        "indexer_priority": resolved.dto.priority,
                        "published_at": pub,
                        "age_hours": age,
                        "minimum_seeders": (
                            item.minimum_seeders
                            if item.minimum_seeders is not None
                            else min_seeders
                        ),
                        "seed_ratio": (
                            item.seed_ratio if item.seed_ratio is not None else seed_ratio
                        ),
                        "seed_time_minutes": (
                            item.seed_time_minutes
                            if item.seed_time_minutes is not None
                            else seed_time
                        ),
                        "flags": sorted(flags),
                    }
                )
            )
        return decorated

    async def fetch_release_payload(
        self,
        instance_id: str,
        candidate: ReleaseCandidate,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ReleasePayload:
        """Fetch and host-boundary validate a descriptor payload (Constitution Principle I)."""
        async with self._db.session() as session:
            resolved = await self._resolve_single_indexer(session, instance_id)

        cfg = resolved.validated_config
        plugin = cast(IndexerPlugin[Any], resolved.plugin_cls())
        expected_protocol = plugin.get_protocol(cfg)
        max_bytes = self._config.indexer_max_descriptor_bytes
        max_daily_grabs = getattr(cfg, "max_daily_grabs", None)

        await self._quota_service.check_and_consume_grab(
            instance_id,
            max_daily_grabs=max_daily_grabs,
        )

        timeout = (
            resolved.execution_policy.timeout_seconds
            if resolved.execution_policy and resolved.execution_policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        media_scope = (
            resolved.dto.media_types[0] if len(resolved.dto.media_types) == 1 else "core"
        )

        async def _op() -> ReleasePayload:
            async with create_plugin_http_client(
                self._config, timeout_seconds=timeout, transport=transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id=resolved.dto.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                )
                return await plugin.fetch_release_payload(
                    cfg,
                    ctx,
                    candidate,
                    max_descriptor_bytes=max_bytes,
                )

        try:
            payload = await self._guard.execute(
                instance_id=instance_id,
                operation=_op,
                policy=resolved.execution_policy,
                media_type=media_scope,
            )
        except PluginExecutionError as exc:
            if isinstance(exc.__cause__, DescriptorValidationError):
                raise exc.__cause__ from exc
            raise

        # Host-boundary re-validation guarantees Principle I even for custom third-party plugins
        allow_remote = resolved.dto.plugin_id not in BUILTIN_INDEXER_PLUGIN_IDS
        try:
            return validate_release_payload(
                payload,
                expected_protocol=expected_protocol,
                max_descriptor_bytes=max_bytes,
                allow_remote_url=allow_remote,
            )
        except DescriptorValidationError as exc:
            logger.warning(
                "indexer_host_boundary_payload_rejected",
                instance_id=instance_id,
                plugin_id=resolved.dto.plugin_id,
                code=exc.code,
                error=redact_string(str(exc)),
            )
            raise
