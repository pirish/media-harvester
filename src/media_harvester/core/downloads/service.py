"""Download client orchestration: grab routing, failover, adaptive Queue Sync & recovery."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    DownloadHistoryEvent,
    PluginInstance,
    RemotePathMapping,
    SharedSyncBinding,
    TrackedDownload,
)
from media_harvester.core.downloads.blocklist import BlocklistService
from media_harvester.core.downloads.delay import DelayProfileService
from media_harvester.core.downloads.models import (
    DEFAULT_DOWNLOAD_CATEGORIES,
    BaseDownloadClientConfig,
    DownloadBlocklistedError,
    DownloadClientSummaryDTO,
    DownloadClientUnavailableError,
    DownloadHistoryEventDTO,
    DownloadHistoryEventType,
    QueueSyncResultDTO,
    RemotePathMappingDTO,
    TrackedDownloadDTO,
    TrackedDownloadStatus,
)
from media_harvester.core.downloads.paths import RemotePathMapper
from media_harvester.core.events import EventBus
from media_harvester.core.indexers.bencode import normalize_info_hash
from media_harvester.core.indexers.payload import (
    fetch_and_validate_descriptor,
    validate_release_payload,
)
from media_harvester.core.indexers.service import IndexerOrchestrationService
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import (
    ConnectionTestResult,
    DownloadClientCapabilities,
    DownloadClientPlugin,
    DownloadHistoryItem,
    DownloadOptions,
    DownloadPriority,
    DownloadProtocol,
    DownloadQueueItem,
    DownloadSubmissionResult,
    PluginContext,
    ReleaseCandidate,
    ReleasePayload,
)
from media_harvester.core.plugins.guard import PluginExecutionError, PluginExecutionGuard
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.schema import get_secret_field_names
from media_harvester.core.plugins.service import (
    ManagedResourceConflictError,
    PluginInstanceDTO,
    PluginInstanceService,
    PluginNotFoundError,
    ResolvedPluginInstance,
)

logger = structlog.get_logger(__name__)

CompletionListener = Callable[[TrackedDownloadDTO], Awaitable[None]]
FallbackSearchListener = Callable[[MediaType, TrackedDownloadDTO], Awaitable[None]]

_ACTIVE_STATUSES = frozenset(
    {
        "pending_delay",
        "queued",
        "downloading",
        "paused",
        "completed_pending_import",
        "importing",
        "import_blocked",
    }
)
_FINISHED_STATUSES = frozenset({"imported", "failed", "removed"})


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _mapping_row_to_dto(
    row: RemotePathMapping,
    sync_binding: SharedSyncBinding | None = None,
) -> RemotePathMappingDTO:
    managed_by: str | None = None
    sync_id: str | None = None
    locked_fields: list[str] = []
    if sync_binding is not None and sync_binding.status == "active":
        managed_by = sync_binding.managed_by
        sync_id = sync_binding.sync_id
        raw_locked = json.loads(sync_binding.locked_fields_json or "[]")
        if isinstance(raw_locked, list):
            locked_fields = [str(f) for f in raw_locked]
    return RemotePathMappingDTO(
        mapping_id=row.mapping_id,
        host=row.host,
        remote_path=row.remote_path,
        local_path=row.local_path,
        managed_by=managed_by,
        sync_id=sync_id,
        locked_fields=locked_fields,
        created_at=_ensure_utc(row.created_at) or utcnow(),
        updated_at=_ensure_utc(row.updated_at) or utcnow(),
    )


def _tracked_row_to_dto(row: TrackedDownload) -> TrackedDownloadDTO:
    raw_warn = json.loads(row.warnings_json or "[]")
    warnings = [str(w) for w in raw_warn] if isinstance(raw_warn, list) else []
    return TrackedDownloadDTO(
        download_id=row.download_id,
        media_type=cast(MediaType, row.media_type),
        media_item_id=row.media_item_id,
        client_instance_id=row.client_instance_id,
        client_name=row.client_name,
        external_download_id=row.external_download_id,
        protocol=cast(DownloadProtocol, row.protocol),
        indexer_id=row.indexer_id,
        release_guid=row.release_guid,
        info_hash=row.info_hash,
        release_title=row.release_title,
        category=row.category,
        size_bytes=row.size_bytes,
        remaining_bytes=row.remaining_bytes,
        progress_percent=row.progress_percent,
        eta_seconds=row.eta_seconds,
        status=cast(TrackedDownloadStatus, row.status),
        remote_output_path=row.remote_output_path,
        mapped_local_path=row.mapped_local_path,
        seeding_complete=row.seeding_complete,
        is_orphan=row.is_orphan,
        delay_until=_ensure_utc(row.delay_until),
        warnings=warnings,
        failure_reason=row.failure_reason,
        created_at=_ensure_utc(row.created_at) or utcnow(),
        updated_at=_ensure_utc(row.updated_at) or utcnow(),
    )


def _history_row_to_dto(row: DownloadHistoryEvent) -> DownloadHistoryEventDTO:
    raw_details = json.loads(row.details_json or "{}")
    details = raw_details if isinstance(raw_details, dict) else {}
    return DownloadHistoryEventDTO(
        event_id=row.event_id,
        media_type=cast(MediaType, row.media_type),
        download_id=row.download_id,
        client_instance_id=row.client_instance_id,
        event_type=cast(DownloadHistoryEventType, row.event_type),
        release_title=row.release_title,
        protocol=cast(DownloadProtocol, row.protocol),
        details=details,
        created_at=_ensure_utc(row.created_at) or utcnow(),
    )


def _extract_host_from_settings(settings: dict[str, Any]) -> str:
    raw_url = settings.get("base_url") or settings.get("host_url")
    if not raw_url:
        return ""
    return (urlsplit(str(raw_url)).hostname or "").lower()


def _extract_categories_from_settings(settings: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for mt, default_cat in DEFAULT_DOWNLOAD_CATEGORIES.items():
        val = settings.get(f"category_{mt}")
        if isinstance(val, str) and val.strip():
            out[mt] = val.strip()
        elif isinstance(settings.get("default_category"), str) and settings["default_category"]:
            out[mt] = str(settings["default_category"]).strip()
        else:
            out[mt] = default_cat
    return out


class DownloadOrchestrationService:
    """Coordinates download client delegation, failover, Remote Path Mapping & Queue Sync."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        registry: PluginRegistry,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        indexer_service: IndexerOrchestrationService,
        event_bus: EventBus,
        delay_service: DelayProfileService | None = None,
        blocklist_service: BlocklistService | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._registry = registry
        self._plugin_service = plugin_service
        self._guard = plugin_guard
        self._indexer_service = indexer_service
        self._event_bus = event_bus
        self.delay_service = delay_service or DelayProfileService()
        self.blocklist_service = blocklist_service or BlocklistService()
        self._completion_listeners: list[CompletionListener] = []
        self._fallback_listeners: list[FallbackSearchListener] = []
        self._last_poll_mono: dict[MediaType, float] = {}

    def register_completion_listener(self, listener: CompletionListener) -> None:
        if listener not in self._completion_listeners:
            self._completion_listeners.append(listener)

    def register_fallback_search_listener(self, listener: FallbackSearchListener) -> None:
        if listener not in self._fallback_listeners:
            self._fallback_listeners.append(listener)

    def _build_client_summary(self, dto: PluginInstanceDTO) -> DownloadClientSummaryDTO:
        plugin_cls = self._registry.get_plugin_class(dto.plugin_id)
        protocol: DownloadProtocol = "torrent"
        caps = DownloadClientCapabilities()
        if plugin_cls is not None and issubclass(plugin_cls, DownloadClientPlugin):
            protocol = plugin_cls.protocol
            caps = plugin_cls.client_capabilities
        configured_proto = dto.settings.get("protocol")
        if configured_proto in ("torrent", "usenet"):
            protocol = cast(DownloadProtocol, configured_proto)

        return DownloadClientSummaryDTO(
            instance_id=dto.instance_id,
            plugin_id=dto.plugin_id,
            display_name=dto.display_name,
            protocol=protocol,
            host=_extract_host_from_settings(dto.settings),
            enabled=dto.enabled,
            priority=dto.priority,
            status=dto.status,
            media_types=dto.media_types,
            remove_completed=bool(dto.settings.get("remove_completed", False)),
            remove_failed=bool(dto.settings.get("remove_failed", False)),
            remove_data=bool(dto.settings.get("remove_data", True)),
            categories_by_media_type=_extract_categories_from_settings(dto.settings),
            capabilities=caps,
        )

    async def list_clients(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType | None = None,
        principal: Principal | None = None,
    ) -> list[DownloadClientSummaryDTO]:
        instances = await self._plugin_service.list_instances(
            session,
            category="download_clients",
            media_type=media_type,
            principal=principal,
        )
        return [self._build_client_summary(i) for i in instances]

    async def get_client_summary(
        self,
        session: AsyncSession,
        instance_id: str,
    ) -> DownloadClientSummaryDTO | None:
        inst = await self._plugin_service.get_instance(session, instance_id)
        if inst is None or inst.category != "download_clients":
            return None
        return self._build_client_summary(inst)

    async def _resolve_single_client(
        self,
        session: AsyncSession,
        instance_id: str,
    ) -> ResolvedPluginInstance:
        dto = await self._plugin_service.get_instance(session, instance_id)
        if dto is None or dto.category != "download_clients":
            raise PluginNotFoundError(f"Download client instance '{instance_id}' not found")
        plugin_cls = self._registry.get_plugin_class(dto.plugin_id)
        if plugin_cls is None or not issubclass(plugin_cls, DownloadClientPlugin):
            raise PluginNotFoundError(
                f"Download client plugin '{dto.plugin_id}' for '{instance_id}' is unavailable"
            )
        row = await session.get(PluginInstance, instance_id)
        if row is None:
            raise PluginNotFoundError(f"Download client instance '{instance_id}' not found")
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

    async def test_client(
        self,
        instance_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> tuple[ConnectionTestResult, list[str]]:
        async with self._db.session() as session:
            dto = await self._plugin_service.get_instance(session, instance_id)
            if dto is None or dto.category != "download_clients":
                raise PluginNotFoundError(f"Download client instance '{instance_id}' not found")
            result = await self._plugin_service.test_saved_instance(
                session, instance_id, transport=transport
            )

        categories: list[str] = []
        raw_cats = result.details.get("categories")
        if isinstance(raw_cats, list):
            categories = [str(c) for c in raw_cats]
        elif result.ok:
            try:
                categories = await self.get_client_categories(instance_id, transport=transport)
            except Exception:
                categories = []
        return result, categories

    async def get_client_categories(
        self,
        instance_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> list[str]:
        async with self._db.session() as session:
            resolved = await self._resolve_single_client(session, instance_id)
        plugin = cast(DownloadClientPlugin[Any], resolved.plugin_cls())
        timeout = self._effective_timeout(resolved)

        async def _op() -> list[str]:
            async with create_plugin_http_client(
                self._config, timeout_seconds=timeout, transport=transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id=resolved.dto.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                )
                return await plugin.get_categories(resolved.validated_config, ctx)

        return await self._guard.execute(
            instance_id=instance_id,
            operation=_op,
            policy=resolved.execution_policy,
        )

    # --- Remote Path Mappings ---

    async def list_remote_path_mappings(
        self, session: AsyncSession
    ) -> list[RemotePathMappingDTO]:
        rows = (
            await session.execute(
                select(RemotePathMapping).order_by(
                    RemotePathMapping.host.asc(), RemotePathMapping.remote_path.asc()
                )
            )
        ).scalars().all()
        bindings = (
            await session.execute(
                select(SharedSyncBinding).where(
                    SharedSyncBinding.resource_type == "remote_path_mapping",
                    SharedSyncBinding.status == "active",
                )
            )
        ).scalars().all()
        binding_map = {b.target_id: b for b in bindings}
        return [_mapping_row_to_dto(r, binding_map.get(r.mapping_id)) for r in rows]

    async def create_remote_path_mapping(
        self,
        session: AsyncSession,
        *,
        host: str,
        remote_path: str,
        local_path: str,
    ) -> RemotePathMappingDTO:
        now = utcnow()
        row = RemotePathMapping(
            host=host.strip().lower(),
            remote_path=remote_path.strip(),
            local_path=local_path.strip(),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        return _mapping_row_to_dto(row)

    async def delete_remote_path_mapping(
        self,
        session: AsyncSession,
        mapping_id: str,
        *,
        allow_managed_mutation: bool = False,
    ) -> bool:
        row = await session.get(RemotePathMapping, mapping_id)
        if row is None:
            return False
        if not allow_managed_mutation:
            binding = (
                await session.execute(
                    select(SharedSyncBinding).where(
                        SharedSyncBinding.resource_type == "remote_path_mapping",
                        SharedSyncBinding.target_id == mapping_id,
                        SharedSyncBinding.status == "active",
                    )
                )
            ).scalar_one_or_none()
            if binding is not None:
                raise ManagedResourceConflictError(
                    f"Remote path mapping '{row.host}:{row.remote_path}' is managed by Shared Sync "
                    f"(sync_id='{binding.sync_id}'); remove it from the shared manifest instead."
                )
        await session.delete(row)
        await session.commit()
        return True

    # --- History helper ---

    async def _record_history(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType,
        download_id: str | None,
        client_instance_id: str | None,
        event_type: DownloadHistoryEventType,
        release_title: str,
        protocol: DownloadProtocol,
        details: dict[str, Any] | None = None,
    ) -> None:
        safe_details = {
            k: redact_string(str(v)) if isinstance(v, str) else v
            for k, v in (details or {}).items()
        }
        session.add(
            DownloadHistoryEvent(
                media_type=media_type,
                download_id=download_id,
                client_instance_id=client_instance_id,
                event_type=event_type,
                release_title=release_title,
                protocol=protocol,
                details_json=json.dumps(safe_details),
                created_at=utcnow(),
            )
        )

    async def list_history(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        limit: int = 100,
    ) -> list[DownloadHistoryEventDTO]:
        stmt = (
            select(DownloadHistoryEvent)
            .where(DownloadHistoryEvent.media_type == media_type)
            .order_by(DownloadHistoryEvent.created_at.desc())
            .limit(max(1, min(limit, 500)))
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [_history_row_to_dto(r) for r in rows]

    # --- Grab Delegation & Failover ---

    def _effective_timeout(self, resolved: ResolvedPluginInstance) -> float:
        if resolved.execution_policy and resolved.execution_policy.timeout_seconds is not None:
            return resolved.execution_policy.timeout_seconds
        return self._config.plugin_default_timeout_seconds

    def _client_category(self, resolved: ResolvedPluginInstance, media_type: MediaType) -> str:
        cfg = resolved.validated_config
        if isinstance(cfg, BaseDownloadClientConfig):
            return cfg.category_for_media_type(media_type)
        default_cat = getattr(cfg, "default_category", None)
        if isinstance(default_cat, str) and default_cat.strip():
            return default_cat.strip()
        return DEFAULT_DOWNLOAD_CATEGORIES[media_type]

    def _client_host(self, resolved: ResolvedPluginInstance) -> str:
        cfg = resolved.validated_config
        if isinstance(cfg, BaseDownloadClientConfig):
            return cfg.configured_host()
        return _extract_host_from_settings(resolved.dto.settings)

    async def _resolve_payload_for_grab(
        self,
        *,
        candidate: ReleaseCandidate,
        direct_payload: ReleasePayload | None,
        transport: httpx.AsyncBaseTransport | None,
    ) -> ReleasePayload:
        max_bytes = self._config.indexer_max_descriptor_bytes
        if direct_payload is not None:
            return validate_release_payload(
                direct_payload,
                expected_protocol=candidate.protocol,
                max_descriptor_bytes=max_bytes,
            )

        # If indexer_id corresponds to a saved indexer instance, delegate to Feature 003
        # (enforcing grabs_today quota, custom site auth, and Principle I validation).
        if candidate.indexer_id:
            async with self._db.session() as session:
                idx_inst = await self._plugin_service.get_instance(session, candidate.indexer_id)
            if idx_inst is not None and idx_inst.category == "indexers":
                return await self._indexer_service.fetch_release_payload(
                    candidate.indexer_id,
                    candidate,
                    transport=transport,
                )

        if candidate.protocol == "torrent" and candidate.magnet_uri and not candidate.download_url:
            return validate_release_payload(
                ReleasePayload(kind="magnet_uri", magnet_uri=candidate.magnet_uri),
                expected_protocol="torrent",
                max_descriptor_bytes=max_bytes,
            )

        async with create_plugin_http_client(
            self._config, transport=transport
        ) as http_client:
            return await fetch_and_validate_descriptor(
                http_client=http_client,
                candidate=candidate,
                max_descriptor_bytes=max_bytes,
            )

    async def _submit_to_best_client(
        self,
        *,
        media_type: MediaType,
        candidate: ReleaseCandidate,
        payload: ReleasePayload,
        tags: list[str],
        transport: httpx.AsyncBaseTransport | None,
    ) -> tuple[ResolvedPluginInstance, str, DownloadSubmissionResult]:
        async with self._db.session() as session:
            clients = await self._plugin_service.resolve_instances(
                session,
                category="download_clients",
                media_type=media_type,
                include_open_circuits=False,
            )

        matching: list[ResolvedPluginInstance] = []
        for res in clients:
            if not issubclass(res.plugin_cls, DownloadClientPlugin):
                continue
            plugin_inst = res.plugin_cls()
            if plugin_inst.get_protocol(res.validated_config) == candidate.protocol:
                matching.append(res)

        if not matching:
            raise DownloadClientUnavailableError(
                f"No healthy enabled {candidate.protocol} download client is configured for "
                f"{media_type}."
            )

        errors: list[str] = []
        for res in matching:
            plugin = cast(DownloadClientPlugin[Any], res.plugin_cls())
            caps = plugin.client_capabilities
            category = self._client_category(res, media_type)
            default_pri = cast(
                DownloadPriority, getattr(res.validated_config, "default_priority", "normal")
            )
            add_paused = bool(getattr(res.validated_config, "add_paused", False))
            options = DownloadOptions(
                title=candidate.title,
                category=category if caps.supports_categories else None,
                tags=list(tags) if caps.supports_tags else [],
                priority=default_pri if caps.supports_priority else "normal",
                paused=add_paused if caps.supports_paused_start else False,
                ratio_limit=candidate.seed_ratio if caps.supports_seed_limits else None,
                seeding_time_limit_minutes=(
                    candidate.seed_time_minutes if caps.supports_seed_limits else None
                ),
            )
            timeout = self._effective_timeout(res)

            async def _submit(
                p: DownloadClientPlugin[Any] = plugin,
                cfg: Any = res.validated_config,
                r: ResolvedPluginInstance = res,
                opts: DownloadOptions = options,
                t: float = timeout,
            ) -> DownloadSubmissionResult:
                async with create_plugin_http_client(
                    self._config, timeout_seconds=t, transport=transport
                ) as http_client:
                    ctx = PluginContext(
                        instance_id=r.dto.instance_id,
                        plugin_id=r.dto.plugin_id,
                        http_client=http_client,
                        logger=structlog.get_logger(f"plugin.{r.dto.plugin_id}"),
                    )
                    return await p.add_download(cfg, ctx, payload, opts)

            try:
                submission = await self._guard.execute(
                    instance_id=res.dto.instance_id,
                    operation=_submit,
                    policy=res.execution_policy,
                    media_type=media_type,
                )
                return res, category, submission
            except Exception as exc:
                safe_msg = redact_string(f"{res.dto.display_name}: {exc}")
                errors.append(safe_msg)
                logger.warning(
                    "download_client_submit_failover",
                    media_type=media_type,
                    client_id=res.dto.instance_id,
                    error=safe_msg,
                )

        raise DownloadClientUnavailableError(
            f"All {candidate.protocol} download clients failed for {media_type}: "
            + "; ".join(errors)
        )

    async def _cancel_superseded_pending(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType,
        media_item_id: str | None,
        reason: str,
    ) -> int:
        if not media_item_id:
            return 0
        stmt = select(TrackedDownload).where(
            TrackedDownload.media_type == media_type,
            TrackedDownload.media_item_id == media_item_id,
            TrackedDownload.status == "pending_delay",
        )
        rows = (await session.execute(stmt)).scalars().all()
        now = utcnow()
        for row in rows:
            row.status = "removed"
            row.pending_payload_json = None
            row.failure_reason = reason
            row.updated_at = now
            await self._record_history(
                session,
                media_type=media_type,
                download_id=row.download_id,
                client_instance_id=None,
                event_type="removed",
                release_title=row.release_title,
                protocol=cast(DownloadProtocol, row.protocol),
                details={"reason": reason},
            )
        return len(rows)

    async def grab_release(
        self,
        media_type: MediaType,
        candidate: ReleaseCandidate,
        *,
        media_item_id: str | None = None,
        is_interactive: bool = True,
        is_highest_quality: bool = False,
        custom_format_score: int | None = None,
        tags: list[str] | None = None,
        force_bypass_blocklist: bool = False,
        direct_payload: ReleasePayload | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        now: datetime | None = None,
    ) -> TrackedDownloadDTO:
        """Validate blocklist & Delay Profile, fetch descriptor, delegate with failover & track."""
        current = _ensure_utc(now) or utcnow()
        tag_list = list(tags or [])
        norm_hash = normalize_info_hash(candidate.info_hash)

        async with self._db.session() as session:
            if not force_bypass_blocklist:
                blocked = await self.blocklist_service.find_match(
                    session,
                    media_type=media_type,
                    protocol=candidate.protocol,
                    release_title=candidate.title,
                    indexer_id=candidate.indexer_id or None,
                    release_guid=candidate.guid or None,
                    info_hash=norm_hash,
                    size_bytes=candidate.size_bytes,
                )
                if blocked is not None:
                    raise DownloadBlocklistedError(
                        f"Release '{candidate.title}' is blocklisted for {media_type}: "
                        f"{blocked.reason or 'previously rejected'}.",
                        entry_id=blocked.entry_id,
                    )

            profiles = await self.delay_service.list_profiles(session, media_type)
            decision = self.delay_service.evaluate(
                profiles,
                protocol=candidate.protocol,
                is_interactive=is_interactive,
                is_highest_quality=is_highest_quality,
                custom_format_score=custom_format_score,
                tags=tag_list,
                now=current,
            )

            if decision.should_delay and decision.delay_until is not None:
                pending_meta = {
                    "candidate": candidate.model_dump(mode="json"),
                    "tags": tag_list,
                }
                row = TrackedDownload(
                    media_type=media_type,
                    media_item_id=media_item_id,
                    client_instance_id=None,
                    client_name="Pending Delay",
                    external_download_id=None,
                    protocol=candidate.protocol,
                    indexer_id=candidate.indexer_id or None,
                    release_guid=candidate.guid or None,
                    info_hash=norm_hash,
                    release_title=candidate.title,
                    category="",
                    size_bytes=candidate.size_bytes,
                    remaining_bytes=candidate.size_bytes,
                    progress_percent=0.0,
                    status="pending_delay",
                    delay_until=decision.delay_until,
                    pending_payload_json=json.dumps(pending_meta),
                    warnings_json=json.dumps([decision.reason]),
                    created_at=current,
                    updated_at=current,
                )
                session.add(row)
                await session.commit()
                return _tracked_row_to_dto(row)

        payload = await self._resolve_payload_for_grab(
            candidate=candidate,
            direct_payload=direct_payload,
            transport=transport,
        )
        effective_hash = normalize_info_hash(payload.info_hash or candidate.info_hash)

        resolved_client, category, submission = await self._submit_to_best_client(
            media_type=media_type,
            candidate=candidate,
            payload=payload,
            tags=tag_list,
            transport=transport,
        )

        async with self._db.session() as session:
            # Clarification Q3: preferred-protocol or manual grab cancels pending_delay items
            await self._cancel_superseded_pending(
                session,
                media_type=media_type,
                media_item_id=media_item_id,
                reason="Superseded by immediate or preferred-protocol grab.",
            )

            # Duplicate tracking check (e.g., qBittorrent attached_existing)
            existing_row = (
                await session.execute(
                    select(TrackedDownload)
                    .where(
                        TrackedDownload.client_instance_id == resolved_client.dto.instance_id,
                        TrackedDownload.external_download_id == submission.external_id,
                        TrackedDownload.media_type == media_type,
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()

            if existing_row is not None:
                existing_row.status = "queued"
                existing_row.updated_at = current
                await session.commit()
                dto = _tracked_row_to_dto(existing_row)
            else:
                row = TrackedDownload(
                    media_type=media_type,
                    media_item_id=media_item_id,
                    client_instance_id=resolved_client.dto.instance_id,
                    client_name=resolved_client.dto.display_name,
                    external_download_id=submission.external_id,
                    protocol=candidate.protocol,
                    indexer_id=candidate.indexer_id or None,
                    release_guid=candidate.guid or None,
                    info_hash=effective_hash,
                    release_title=candidate.title,
                    category=category,
                    size_bytes=candidate.size_bytes,
                    remaining_bytes=candidate.size_bytes,
                    progress_percent=0.0,
                    status="queued",
                    created_at=current,
                    updated_at=current,
                )
                session.add(row)
                await session.flush()
                await self._record_history(
                    session,
                    media_type=media_type,
                    download_id=row.download_id,
                    client_instance_id=resolved_client.dto.instance_id,
                    event_type="grabbed",
                    release_title=candidate.title,
                    protocol=candidate.protocol,
                    details={
                        "client_name": resolved_client.dto.display_name,
                        "external_id": submission.external_id,
                        "category": category,
                        "info_hash": effective_hash,
                        "status": submission.status,
                    },
                )
                await session.commit()
                dto = _tracked_row_to_dto(row)

        await self._event_bus.publish(
            "download.queue.updated",
            {"media_type": media_type, "download_id": dto.download_id, "status": dto.status},
            media_type=media_type,
        )
        return dto

    # --- Queue Listing, Removal & Import Handoff ---

    async def list_queue(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        include_finished: bool = False,
    ) -> list[TrackedDownloadDTO]:
        stmt = select(TrackedDownload).where(TrackedDownload.media_type == media_type)
        if not include_finished:
            stmt = stmt.where(TrackedDownload.status.in_(list(_ACTIVE_STATUSES)))
        stmt = stmt.order_by(TrackedDownload.created_at.desc())
        rows = (await session.execute(stmt)).scalars().all()
        return [_tracked_row_to_dto(r) for r in rows]

    async def remove_queue_item(
        self,
        media_type: MediaType,
        download_id: str,
        *,
        remove_from_client: bool = True,
        delete_files: bool = False,
        blocklist: bool = False,
        search_for_replacement: bool = False,
        reason: str = "Removed by operator",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> bool:
        async with self._db.session() as session:
            row = await session.get(TrackedDownload, download_id)
            if row is None or row.media_type != media_type:
                return False
            client_id = row.client_instance_id
            ext_id = row.external_download_id

        if remove_from_client and client_id and ext_id:
            await self._remove_from_external_client(
                client_id,
                ext_id,
                delete_files=delete_files,
                media_type=media_type,
                transport=transport,
            )

        dto_for_event: TrackedDownloadDTO | None = None
        async with self._db.session() as session:
            row = await session.get(TrackedDownload, download_id)
            if row is None:
                return False
            row.status = "removed"
            row.pending_payload_json = None
            row.updated_at = utcnow()

            if blocklist:
                await self.blocklist_service.add_entry(
                    session,
                    media_type=media_type,
                    protocol=cast(DownloadProtocol, row.protocol),
                    release_title=row.release_title,
                    reason=reason,
                    source="manual",
                    indexer_id=row.indexer_id,
                    release_guid=row.release_guid,
                    info_hash=row.info_hash,
                    size_bytes=row.size_bytes,
                )
                await self._record_history(
                    session,
                    media_type=media_type,
                    download_id=row.download_id,
                    client_instance_id=row.client_instance_id,
                    event_type="blocklisted",
                    release_title=row.release_title,
                    protocol=cast(DownloadProtocol, row.protocol),
                    details={"reason": reason, "source": "manual"},
                )

            await self._record_history(
                session,
                media_type=media_type,
                download_id=row.download_id,
                client_instance_id=row.client_instance_id,
                event_type="removed",
                release_title=row.release_title,
                protocol=cast(DownloadProtocol, row.protocol),
                details={
                    "remove_from_client": remove_from_client,
                    "delete_files": delete_files,
                    "blocklist": blocklist,
                    "search_for_replacement": search_for_replacement,
                },
            )
            await session.commit()
            dto_for_event = _tracked_row_to_dto(row)

        if search_for_replacement and dto_for_event is not None:
            await self._emit_fallback_search(media_type, dto_for_event)
        await self._event_bus.publish(
            "download.queue.updated",
            {"media_type": media_type, "download_id": download_id, "status": "removed"},
            media_type=media_type,
        )
        return True

    async def mark_importing(self, download_id: str) -> TrackedDownloadDTO | None:
        async with self._db.session() as session:
            row = await session.get(TrackedDownload, download_id)
            if row is None:
                return None
            row.status = "importing"
            row.updated_at = utcnow()
            await session.commit()
            return _tracked_row_to_dto(row)

    async def mark_imported(
        self,
        download_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> TrackedDownloadDTO | None:
        """Mark download imported; execute opt-in removal immediately if Usenet or seeding done."""
        should_remove = False
        remove_data = True
        client_id: str | None = None
        ext_id: str | None = None
        media_type_val: MediaType = "movies"

        async with self._db.session() as session:
            row = await session.get(TrackedDownload, download_id)
            if row is None:
                return None
            row.status = "imported"
            row.updated_at = utcnow()
            media_type_val = cast(MediaType, row.media_type)
            client_id = row.client_instance_id
            ext_id = row.external_download_id
            seeding_done = row.seeding_complete
            protocol = cast(DownloadProtocol, row.protocol)

            if client_id and ext_id:
                inst = await self._plugin_service.get_instance(session, client_id)
                if inst is not None and bool(inst.settings.get("remove_completed", False)):
                    remove_data = bool(inst.settings.get("remove_data", True))
                    if protocol == "usenet" or seeding_done:
                        should_remove = True

            await session.commit()
            dto = _tracked_row_to_dto(row)

        if should_remove and client_id and ext_id:
            removed = await self._remove_from_external_client(
                client_id,
                ext_id,
                delete_files=remove_data,
                media_type=media_type_val,
                transport=transport,
            )
            if removed:
                async with self._db.session() as session:
                    row = await session.get(TrackedDownload, download_id)
                    if row is not None:
                        row.status = "removed"
                        row.updated_at = utcnow()
                        await self._record_history(
                            session,
                            media_type=media_type_val,
                            download_id=row.download_id,
                            client_instance_id=client_id,
                            event_type="removed",
                            release_title=row.release_title,
                            protocol=cast(DownloadProtocol, row.protocol),
                            details={"reason": "Opt-in completed download cleanup"},
                        )
                        await session.commit()
                        dto = _tracked_row_to_dto(row)
        return dto

    async def _remove_from_external_client(
        self,
        client_instance_id: str,
        external_id: str,
        *,
        delete_files: bool,
        media_type: MediaType,
        transport: httpx.AsyncBaseTransport | None,
    ) -> bool:
        try:
            async with self._db.session() as session:
                resolved = await self._resolve_single_client(session, client_instance_id)
        except PluginNotFoundError:
            return False
        plugin = cast(DownloadClientPlugin[Any], resolved.plugin_cls())
        eff_delete = delete_files if plugin.client_capabilities.supports_remove_with_data else False
        timeout = self._effective_timeout(resolved)

        async def _op() -> bool:
            async with create_plugin_http_client(
                self._config, timeout_seconds=timeout, transport=transport
            ) as http_client:
                ctx = PluginContext(
                    instance_id=client_instance_id,
                    plugin_id=resolved.dto.plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{resolved.dto.plugin_id}"),
                )
                return await plugin.remove_download(
                    resolved.validated_config, ctx, external_id, delete_files=eff_delete
                )

        try:
            return await self._guard.execute(
                instance_id=client_instance_id,
                operation=_op,
                policy=resolved.execution_policy,
                media_type=media_type,
            )
        except Exception as exc:
            logger.warning(
                "download_client_remove_failed",
                client_id=client_instance_id,
                external_id=external_id,
                error=redact_string(str(exc)),
            )
            return False

    # --- Adaptive Queue Sync, Orphan Detection, Path Mapping & Failed Recovery ---

    async def sync_queue(
        self,
        media_type: MediaType,
        *,
        force: bool = True,
        transport: httpx.AsyncBaseTransport | None = None,
        now: datetime | None = None,
    ) -> QueueSyncResultDTO:
        """Promote expired delayed grabs, poll clients for media_type, and reconcile state."""
        current = _ensure_utc(now) or utcnow()
        result = QueueSyncResultDTO(media_type=media_type)

        # Adaptive idle backoff for background scheduler ticks
        if not force:
            async with self._db.session() as session:
                has_active = (
                    await session.execute(
                        select(TrackedDownload.download_id)
                        .where(
                            TrackedDownload.media_type == media_type,
                            TrackedDownload.status.in_(list(_ACTIVE_STATUSES)),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
            last_mono = self._last_poll_mono.get(media_type, 0.0)
            elapsed = time.monotonic() - last_mono
            idle_sec = self._config.download_queue_idle_poll_seconds
            if has_active is None and last_mono > 0.0 and elapsed < idle_sec:
                return result

        self._last_poll_mono[media_type] = time.monotonic()

        # 1. Promote expired pending_delay downloads
        result.promoted_from_delay = await self._promote_expired_delays(
            media_type=media_type,
            now=current,
            transport=transport,
        )

        # 2. Load enabled download clients for media_type and Remote Path Mappings
        async with self._db.session() as session:
            clients = await self._plugin_service.resolve_instances(
                session,
                category="download_clients",
                media_type=media_type,
                include_open_circuits=False,
            )
            mappings = await self.list_remote_path_mappings(session)

        completed_events: list[TrackedDownloadDTO] = []
        failed_events: list[TrackedDownloadDTO] = []

        for resolved in clients:
            if not issubclass(resolved.plugin_cls, DownloadClientPlugin):
                continue
            plugin = resolved.plugin_cls()
            category = self._client_category(resolved, media_type)
            host = self._client_host(resolved)
            timeout = self._effective_timeout(resolved)

            async def _poll_client(
                p: DownloadClientPlugin[Any] = plugin,
                cfg: Any = resolved.validated_config,
                r: ResolvedPluginInstance = resolved,
                cat: str = category,
                t: float = timeout,
            ) -> tuple[list[DownloadQueueItem], list[DownloadHistoryItem]]:
                async with create_plugin_http_client(
                    self._config, timeout_seconds=t, transport=transport
                ) as http_client:
                    ctx = PluginContext(
                        instance_id=r.dto.instance_id,
                        plugin_id=r.dto.plugin_id,
                        http_client=http_client,
                        logger=structlog.get_logger(f"plugin.{r.dto.plugin_id}"),
                    )
                    q_items = await p.get_queue(cfg, ctx, categories=(cat,))
                    h_items = (
                        await p.get_history(cfg, ctx, categories=(cat,))
                        if p.client_capabilities.supports_history
                        else []
                    )
                    return q_items, h_items

            try:
                queue_items, history_items = await self._guard.execute(
                    instance_id=resolved.dto.instance_id,
                    operation=_poll_client,
                    policy=resolved.execution_policy,
                    media_type=media_type,
                )
            except (PluginExecutionError, Exception) as exc:
                result.warnings.append(
                    redact_string(f"{resolved.dto.display_name}: {exc}")
                )
                continue

            result.clients_polled += 1
            remove_completed = bool(getattr(resolved.validated_config, "remove_completed", False))
            remove_failed = bool(getattr(resolved.validated_config, "remove_failed", False))
            remove_data = bool(getattr(resolved.validated_config, "remove_data", True))

            # Merge queue + history items (queue takes precedence if still active)
            merged: list[
                tuple[
                    str,
                    str,
                    DownloadProtocol,
                    str,
                    float,
                    int | None,
                    int | None,
                    int | None,
                    str | None,
                    bool,
                    str | None,
                    list[str],
                ]
            ] = []
            seen_ext: set[str] = set()
            for q in queue_items:
                if q.category and q.category.strip().lower() != category.strip().lower():
                    continue
                seen_ext.add(q.external_id)
                merged.append(
                    (
                        q.external_id,
                        q.title,
                        q.protocol,
                        q.status,
                        q.progress_percent,
                        q.size_bytes,
                        q.remaining_bytes,
                        q.eta_seconds,
                        q.output_path,
                        q.seeding_complete,
                        q.failure_reason,
                        list(q.warnings),
                    )
                )
            for h in history_items:
                if h.external_id in seen_ext:
                    continue
                if h.category and h.category.strip().lower() != category.strip().lower():
                    continue
                merged.append(
                    (
                        h.external_id,
                        h.title,
                        h.protocol,
                        h.status,
                        100.0 if h.status == "completed" else 0.0,
                        h.size_bytes,
                        0 if h.status == "completed" else h.size_bytes,
                        0 if h.status == "completed" else None,
                        h.output_path,
                        h.seeding_complete,
                        h.failure_reason,
                        [h.failure_reason] if h.failure_reason else [],
                    )
                )

            removals_to_run: list[tuple[str, str, str]] = []

            async with self._db.session() as session:
                for (
                    ext_id,
                    title,
                    proto,
                    client_status,
                    pct,
                    size_b,
                    rem_b,
                    eta_s,
                    remote_path,
                    seeding_done,
                    fail_reason,
                    item_warnings,
                ) in merged:
                    row = (
                        await session.execute(
                            select(TrackedDownload)
                            .where(
                                TrackedDownload.media_type == media_type,
                                TrackedDownload.client_instance_id == resolved.dto.instance_id,
                                TrackedDownload.external_download_id == ext_id,
                            )
                            .limit(1)
                        )
                    ).scalar_one_or_none()

                    if row is None:
                        # Skip already-removed history items unless still active
                        if client_status == "removed":
                            continue
                        row = TrackedDownload(
                            media_type=media_type,
                            media_item_id=None,
                            client_instance_id=resolved.dto.instance_id,
                            client_name=resolved.dto.display_name,
                            external_download_id=ext_id,
                            protocol=proto,
                            release_title=title,
                            category=category,
                            size_bytes=size_b,
                            remaining_bytes=rem_b,
                            progress_percent=pct,
                            eta_seconds=eta_s,
                            status="queued",
                            seeding_complete=seeding_done,
                            is_orphan=True,
                            created_at=current,
                            updated_at=current,
                        )
                        session.add(row)
                        await session.flush()
                        result.orphans_detected += 1

                    if row.status == "removed":
                        continue

                    row.progress_percent = pct
                    if size_b is not None:
                        row.size_bytes = size_b
                    if rem_b is not None:
                        row.remaining_bytes = rem_b
                    row.eta_seconds = eta_s
                    row.seeding_complete = seeding_done
                    if remote_path:
                        row.remote_output_path = remote_path
                    row.updated_at = current

                    warnings_out = list(item_warnings)
                    if row.is_orphan:
                        warnings_out.append(
                            "Unknown / Manual Import Required — download was not grabbed by "
                            "Media Harvester."
                        )

                    # Already imported -> check opt-in seeding-safe completed cleanup
                    if row.status == "imported":
                        if remove_completed and (proto == "usenet" or seeding_done):
                            removals_to_run.append(
                                (row.download_id, ext_id, "Opt-in completed download cleanup")
                            )
                        row.warnings_json = json.dumps(warnings_out)
                        continue

                    if client_status == "failed":
                        already_failed = row.status == "failed"
                        row.status = "failed"
                        row.failure_reason = redact_string(
                            fail_reason or "Download client reported failure."
                        )
                        if row.failure_reason not in warnings_out:
                            warnings_out.append(row.failure_reason)
                        row.warnings_json = json.dumps(warnings_out)

                        if not already_failed:
                            result.failed_handled += 1
                            await self._record_history(
                                session,
                                media_type=media_type,
                                download_id=row.download_id,
                                client_instance_id=resolved.dto.instance_id,
                                event_type="failed",
                                release_title=row.release_title,
                                protocol=proto,
                                details={"reason": row.failure_reason},
                            )
                            await self.blocklist_service.add_entry(
                                session,
                                media_type=media_type,
                                protocol=proto,
                                release_title=row.release_title,
                                reason=row.failure_reason,
                                source="automatic",
                                indexer_id=row.indexer_id,
                                release_guid=row.release_guid,
                                info_hash=row.info_hash,
                                size_bytes=row.size_bytes,
                            )
                            await self._record_history(
                                session,
                                media_type=media_type,
                                download_id=row.download_id,
                                client_instance_id=resolved.dto.instance_id,
                                event_type="blocklisted",
                                release_title=row.release_title,
                                protocol=proto,
                                details={"reason": row.failure_reason, "source": "automatic"},
                            )
                            failed_events.append(_tracked_row_to_dto(row))
                            if remove_failed:
                                removals_to_run.append(
                                    (row.download_id, ext_id, "Opt-in failed download cleanup")
                                )
                        continue

                    if client_status == "completed":
                        mapped = RemotePathMapper.translate(
                            client_host=host,
                            remote_path=remote_path,
                            mappings=mappings,
                        )
                        row.mapped_local_path = mapped
                        path_exists = (
                            await asyncio.to_thread(Path(mapped).exists)
                            if mapped is not None
                            else False
                        )
                        if not path_exists:
                            row.status = "import_blocked"
                            block_msg = (
                                f"Path '{mapped or remote_path or '<empty>'}' does not exist "
                                "locally — check Remote Path Mappings or volume mounts."
                            )
                            warnings_out.append(block_msg)
                            row.warnings_json = json.dumps(warnings_out)
                            result.import_blocked += 1
                        else:
                            was_ready = row.status in ("completed_pending_import", "importing")
                            if not was_ready:
                                row.status = "completed_pending_import"
                                await self._record_history(
                                    session,
                                    media_type=media_type,
                                    download_id=row.download_id,
                                    client_instance_id=resolved.dto.instance_id,
                                    event_type="completed",
                                    release_title=row.release_title,
                                    protocol=proto,
                                    details={"mapped_local_path": mapped},
                                )
                                completed_events.append(_tracked_row_to_dto(row))
                                result.completed_ready += 1
                            row.warnings_json = json.dumps(warnings_out)
                        continue

                    # Active non-terminal states
                    if client_status == "paused":
                        row.status = "paused"
                    elif client_status == "downloading":
                        row.status = "downloading"
                    else:
                        row.status = "queued"
                    row.warnings_json = json.dumps(warnings_out)

                await session.commit()

            # Execute opt-in external removals outside open DB transaction
            for dl_id, ext_id, rem_reason in removals_to_run:
                removed = await self._remove_from_external_client(
                    resolved.dto.instance_id,
                    ext_id,
                    delete_files=remove_data,
                    media_type=media_type,
                    transport=transport,
                )
                if removed:
                    async with self._db.session() as session:
                        row = await session.get(TrackedDownload, dl_id)
                        if row is not None:
                            row.status = "removed"
                            row.updated_at = utcnow()
                            await self._record_history(
                                session,
                                media_type=media_type,
                                download_id=row.download_id,
                                client_instance_id=resolved.dto.instance_id,
                                event_type="removed",
                                release_title=row.release_title,
                                protocol=cast(DownloadProtocol, row.protocol),
                                details={"reason": rem_reason},
                            )
                            await session.commit()

        # Publish events & invoke Feature 005 listeners
        for comp in completed_events:
            await self._event_bus.publish(
                "download.completed",
                comp.model_dump(mode="json"),
                media_type=media_type,
            )
            for listener in list(self._completion_listeners):
                try:
                    await listener(comp)
                except Exception as exc:
                    logger.warning(
                        "download_completion_listener_failed",
                        download_id=comp.download_id,
                        error=redact_string(str(exc)),
                    )

        for failed in failed_events:
            await self._event_bus.publish(
                "download.failed",
                failed.model_dump(mode="json"),
                media_type=media_type,
            )
            if self._config.download_auto_fallback_search:
                await self._emit_fallback_search(media_type, failed)

        await self._event_bus.publish(
            "download.queue.updated",
            result.model_dump(mode="json"),
            media_type=media_type,
        )
        return result

    async def _emit_fallback_search(
        self,
        media_type: MediaType,
        download: TrackedDownloadDTO,
    ) -> None:
        await self._event_bus.publish(
            "download.fallback_search_requested",
            {
                "media_type": media_type,
                "media_item_id": download.media_item_id,
                "failed_download_id": download.download_id,
                "release_title": download.release_title,
            },
            media_type=media_type,
        )
        for listener in list(self._fallback_listeners):
            try:
                await listener(media_type, download)
            except Exception as exc:
                logger.warning(
                    "download_fallback_listener_failed",
                    download_id=download.download_id,
                    error=redact_string(str(exc)),
                )

    async def _promote_expired_delays(
        self,
        *,
        media_type: MediaType,
        now: datetime,
        transport: httpx.AsyncBaseTransport | None,
    ) -> int:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(TrackedDownload).where(
                        TrackedDownload.media_type == media_type,
                        TrackedDownload.status == "pending_delay",
                    )
                )
            ).scalars().all()
            due: list[tuple[str, str | None, str | None]] = []
            for row in rows:
                delay_until = _ensure_utc(row.delay_until)
                if delay_until is not None and now >= delay_until:
                    due.append((row.download_id, row.media_item_id, row.pending_payload_json))

        promoted = 0
        for dl_id, media_item_id, raw_json in due:
            if not raw_json:
                continue
            try:
                meta = json.loads(raw_json)
                candidate = ReleaseCandidate.model_validate(meta["candidate"])
                tags = [str(t) for t in meta.get("tags", [])]
            except Exception:
                continue

            try:
                payload = await self._resolve_payload_for_grab(
                    candidate=candidate,
                    direct_payload=None,
                    transport=transport,
                )
                resolved_client, category, submission = await self._submit_to_best_client(
                    media_type=media_type,
                    candidate=candidate,
                    payload=payload,
                    tags=tags,
                    transport=transport,
                )
            except Exception as exc:
                async with self._db.session() as session:
                    failed_row = await session.get(TrackedDownload, dl_id)
                    if failed_row is not None:
                        failed_row.status = "failed"
                        failed_row.failure_reason = redact_string(
                            f"Delayed grab promotion failed: {exc}"
                        )
                        failed_row.pending_payload_json = None
                        failed_row.updated_at = now
                        await session.commit()
                continue

            async with self._db.session() as session:
                promoted_row = await session.get(TrackedDownload, dl_id)
                if promoted_row is not None and promoted_row.status == "pending_delay":
                    promoted_row.client_instance_id = resolved_client.dto.instance_id
                    promoted_row.client_name = resolved_client.dto.display_name
                    promoted_row.external_download_id = submission.external_id
                    promoted_row.category = category
                    promoted_row.info_hash = normalize_info_hash(
                        payload.info_hash or candidate.info_hash
                    )
                    promoted_row.status = "queued"
                    promoted_row.delay_until = None
                    promoted_row.pending_payload_json = None
                    promoted_row.warnings_json = "[]"
                    promoted_row.updated_at = now
                    await self._record_history(
                        session,
                        media_type=media_type,
                        download_id=promoted_row.download_id,
                        client_instance_id=resolved_client.dto.instance_id,
                        event_type="grabbed",
                        release_title=candidate.title,
                        protocol=candidate.protocol,
                        details={
                            "promoted_from_delay": True,
                            "media_item_id": media_item_id,
                            "external_id": submission.external_id,
                        },
                    )
                    await session.commit()
                    promoted += 1
        return promoted
