"""Declarative Shared Infrastructure Config Sync engine and Health Check (FR-004 to FR-007)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import httpx
import structlog
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    NotificationTargetConfig,
    PluginInstance,
    RemotePathMapping,
    SharedSyncBinding,
    SharedSyncRun,
)
from media_harvester.core.events import EventBus
from media_harvester.core.fleet.models import (
    SharedInfraManifest,
    SharedNotificationResourceSpec,
    SharedPluginResourceSpec,
    SharedRemotePathMappingSpec,
    SharedSyncBindingDTO,
    SharedSyncRunDTO,
    SharedSyncStatusDTO,
    SyncBindingStatus,
    SyncMissingPolicy,
    SyncResourceType,
    SyncRunStatus,
    SyncRunTrigger,
)
from media_harvester.core.fleet.secrets import ManifestSecretResolver
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import NotificationPlugin
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.schema import get_secret_field_names
from media_harvester.core.plugins.service import PluginInstanceService

logger = structlog.get_logger(__name__)

# Settings keys treated as local per-instance overrides rather than locked central fields
_LOCAL_OVERRIDE_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "category",
        "categories",
        "categories_by_media",
        "category_movies",
        "category_audiobooks",
        "category_tv",
        "category_music",
        "category_books",
        "movies_category",
        "audiobooks_category",
        "tv_category",
        "music_category",
        "books_category",
        "default_category",
        "remove_completed",
        "remove_failed",
    }
)


def _is_local_override_key(key: str) -> bool:
    lower = key.lower()
    return (
        lower in _LOCAL_OVERRIDE_SETTING_KEYS
        or lower.startswith("category_")
        or lower.endswith("_category")
    )


def _canonical_hash(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _binding_to_dto(row: SharedSyncBinding) -> SharedSyncBindingDTO:
    locked_raw = json.loads(row.locked_fields_json or "[]")
    locked = [str(f) for f in locked_raw] if isinstance(locked_raw, list) else []
    return SharedSyncBindingDTO(
        binding_id=row.binding_id,
        sync_id=row.sync_id,
        resource_type=cast(SyncResourceType, row.resource_type),
        target_id=row.target_id,
        managed_by=row.managed_by,
        locked_fields=locked,
        status=cast(SyncBindingStatus, row.status),
        last_synced_at=row.last_synced_at,
    )


def _run_to_dto(row: SharedSyncRun) -> SharedSyncRunDTO:
    return SharedSyncRunDTO(
        run_id=row.run_id,
        source=row.source,
        trigger=cast(SyncRunTrigger, row.trigger),
        status=cast(SyncRunStatus, row.status),
        created_count=row.created_count,
        updated_count=row.updated_count,
        unchanged_count=row.unchanged_count,
        disabled_count=row.disabled_count,
        detached_count=row.detached_count,
        deleted_count=row.deleted_count,
        skipped_count=row.skipped_count,
        error_message=row.error_message,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


def _read_local_manifest_sync(path_str: str) -> str:
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"Shared config manifest file not found: {path_str}")
    return path.read_text(encoding="utf-8")


class SharedConfigSyncService:
    """Reconciles shared declarative fleet manifests while preserving local domain overrides."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        registry: PluginRegistry,
        plugin_service: PluginInstanceService,
        event_bus: EventBus,
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._registry = registry
        self._plugin_service = plugin_service
        self._event_bus = event_bus
        self._transport_provider = transport_provider
        self._sync_lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return bool(self._config.shared_config_source and self._config.shared_config_source.strip())

    def _get_transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport_provider() if self._transport_provider is not None else None

    async def _fetch_raw_manifest(self, source: str) -> str:
        if source.startswith(("http://", "https://")):
            async with create_plugin_http_client(
                self._config,
                timeout_seconds=15.0,
                transport=self._get_transport(),
            ) as client:
                resp = await client.get(
                    source,
                    headers={"Accept": "application/yaml, application/json"},
                )
                if resp.status_code >= 400:
                    raise RuntimeError(
                        f"Shared config endpoint returned HTTP {resp.status_code}: "
                        f"{redact_string(resp.text[:200])}"
                    )
                return resp.text
        return await asyncio.to_thread(_read_local_manifest_sync, source)

    def _parse_and_resolve_manifest(self, raw_text: str) -> SharedInfraManifest:
        parsed = yaml.safe_load(raw_text)
        if not isinstance(parsed, dict):
            raise ValueError("Shared infrastructure manifest must be a YAML/JSON mapping.")
        resolver = ManifestSecretResolver(self._config.effective_sync_secret_allowed_dirs)
        resolved = resolver.resolve_data(parsed)
        return SharedInfraManifest.model_validate(resolved)

    def _resolve_effective_media_types(self, declared: list[str]) -> list[MediaType] | None:
        """Intersect declared media_types with enabled domains; return None to skip entry."""
        if not declared:
            return []
        declared_set = set(declared)
        matched: list[MediaType] = [
            mt for mt in self._config.enabled_media_types_tuple if mt in declared_set
        ]
        if not matched:
            return None
        return matched

    async def _get_decrypted_existing_settings(
        self,
        row: PluginInstance,
    ) -> dict[str, Any]:
        plugin_cls = self._registry.get_plugin_class(row.plugin_id)
        if plugin_cls is None:
            return {}
        secret_fields = get_secret_field_names(plugin_cls.config_schema)
        stored = self._plugin_service._stored_settings_dict(row)
        return self._plugin_service._decrypt_stored_settings(stored, secret_fields)

    def _merge_preserving_local_overrides(
        self,
        incoming_settings: dict[str, Any],
        existing_plain: dict[str, Any],
    ) -> tuple[dict[str, Any], list[str]]:
        """Update centrally managed fields while preserving local category overrides."""
        merged = dict(existing_plain)
        locked_fields: list[str] = []
        for key, val in incoming_settings.items():
            if _is_local_override_key(key):
                if key not in existing_plain or existing_plain.get(key) in (None, ""):
                    merged[key] = val
            else:
                merged[key] = val
                locked_fields.append(f"settings.{key}")
        locked_fields.sort()
        return merged, locked_fields

    async def _reconcile_plugin_resource(
        self,
        session: AsyncSession,
        *,
        resource_type: SyncResourceType,
        expected_category: str,
        spec: SharedPluginResourceSpec | SharedNotificationResourceSpec,
        binding_map: dict[tuple[str, str], SharedSyncBinding],
        counts: dict[str, int],
    ) -> None:
        effective_mt = self._resolve_effective_media_types(spec.media_types)
        if effective_mt is None:
            counts["skipped"] += 1
            return

        plugin_cls = self._registry.get_plugin_class(spec.plugin_id)
        if plugin_cls is None or plugin_cls.metadata.category != expected_category:
            raise ValueError(
                f"Manifest entry '{spec.sync_id}' references unknown or mismatched "
                f"{expected_category} plugin '{spec.plugin_id}'."
            )
        if (
            spec.plugin_id == "notifications.custom_script"
            or (
                spec.plugin_id == "notifications.media_cron"
                and spec.settings.get("transport") == "local_cli"
            )
        ) and not self._config.allow_custom_scripts:
            raise ValueError(
                f"Manifest entry '{spec.sync_id}' references local script/CLI execution "
                "which is disabled on this instance (allow_custom_scripts=false)."
            )

        content_hash = _canonical_hash(spec.model_dump(mode="json"))
        binding = binding_map.get((resource_type, spec.sync_id))
        now = utcnow()

        if binding is not None:
            existing_row = await session.get(PluginInstance, binding.target_id)
            if existing_row is not None:
                if binding.content_hash == content_hash and binding.status == "active":
                    binding.last_synced_at = now
                    counts["unchanged"] += 1
                    return

                existing_plain = await self._get_decrypted_existing_settings(existing_row)
                merged_settings, locked_fields = self._merge_preserving_local_overrides(
                    spec.settings, existing_plain
                )
                re_enable = True if binding.status == "disabled_missing" else None
                await self._plugin_service.update_instance(
                    session,
                    existing_row.instance_id,
                    display_name=spec.display_name,
                    enabled=re_enable,
                    settings=merged_settings,
                    allow_managed_mutation=True,
                )
                if isinstance(spec, SharedNotificationResourceSpec):
                    await self._upsert_notification_config(
                        session,
                        existing_row.instance_id,
                        spec,
                        plugin_cls,
                        is_update=True,
                    )

                binding.content_hash = content_hash
                binding.locked_fields_json = json.dumps(locked_fields)
                binding.status = "active"
                binding.last_synced_at = now
                binding.updated_at = now
                await session.commit()
                counts["updated"] += 1
                return

            # Target row was externally gone -> recreate binding target cleanly
            await session.delete(binding)
            await session.flush()

        # Create new managed PluginInstance
        locked_fields = sorted(
            f"settings.{k}" for k in spec.settings if not _is_local_override_key(k)
        )
        created = await self._plugin_service.create_instance(
            session,
            plugin_id=spec.plugin_id,
            display_name=spec.display_name,
            settings=spec.settings,
            enabled=spec.enabled,
            priority=spec.priority,
            media_types=effective_mt,
            tags=spec.tags,
        )
        if isinstance(spec, SharedNotificationResourceSpec):
            await self._upsert_notification_config(
                session,
                created.instance_id,
                spec,
                plugin_cls,
                is_update=False,
            )

        new_binding = SharedSyncBinding(
            sync_id=spec.sync_id,
            resource_type=resource_type,
            target_id=created.instance_id,
            managed_by="shared_sync",
            content_hash=content_hash,
            locked_fields_json=json.dumps(locked_fields),
            status="active",
            last_synced_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(new_binding)
        await session.commit()
        counts["created"] += 1

    async def _upsert_notification_config(
        self,
        session: AsyncSession,
        instance_id: str,
        spec: SharedNotificationResourceSpec,
        plugin_cls: type[Any],
        *,
        is_update: bool,
    ) -> None:
        now = utcnow()
        default_triggers = (
            list(plugin_cls.default_triggers)
            if issubclass(plugin_cls, NotificationPlugin)
            else []
        )
        default_debounce = (
            float(plugin_cls.default_debounce_seconds)
            if issubclass(plugin_cls, NotificationPlugin)
            else self._config.notification_default_debounce_seconds
        )
        cfg = await session.get(NotificationTargetConfig, instance_id)
        if cfg is None:
            cfg = NotificationTargetConfig(
                instance_id=instance_id,
                triggers_json=json.dumps(
                    spec.triggers if spec.triggers is not None else default_triggers
                ),
                tags_json=json.dumps(spec.tags),
                path_mappings_json=json.dumps(
                    [m.model_dump(mode="json") for m in spec.path_mappings]
                ),
                debounce_seconds=(
                    float(spec.debounce_seconds)
                    if spec.debounce_seconds is not None
                    else default_debounce
                ),
                created_at=now,
                updated_at=now,
            )
            session.add(cfg)
        elif is_update:
            if spec.triggers is not None:
                cfg.triggers_json = json.dumps(spec.triggers)
            if spec.path_mappings:
                cfg.path_mappings_json = json.dumps(
                    [m.model_dump(mode="json") for m in spec.path_mappings]
                )
            if spec.debounce_seconds is not None:
                cfg.debounce_seconds = float(spec.debounce_seconds)
            cfg.updated_at = now

    async def _reconcile_remote_path_mapping(
        self,
        session: AsyncSession,
        *,
        spec: SharedRemotePathMappingSpec,
        binding_map: dict[tuple[str, str], SharedSyncBinding],
        counts: dict[str, int],
    ) -> None:
        content_hash = _canonical_hash(spec.model_dump(mode="json"))
        binding = binding_map.get(("remote_path_mapping", spec.sync_id))
        now = utcnow()
        locked = ["host", "remote_path", "local_path"]

        if binding is not None:
            existing = await session.get(RemotePathMapping, binding.target_id)
            if existing is not None:
                if binding.content_hash == content_hash and binding.status == "active":
                    binding.last_synced_at = now
                    counts["unchanged"] += 1
                    return
                existing.host = spec.host.strip().lower()
                existing.remote_path = spec.remote_path.strip()
                existing.local_path = spec.local_path.strip()
                existing.updated_at = now
                binding.content_hash = content_hash
                binding.locked_fields_json = json.dumps(locked)
                binding.status = "active"
                binding.last_synced_at = now
                binding.updated_at = now
                await session.commit()
                counts["updated"] += 1
                return
            await session.delete(binding)
            await session.flush()

        row = RemotePathMapping(
            host=spec.host.strip().lower(),
            remote_path=spec.remote_path.strip(),
            local_path=spec.local_path.strip(),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.flush()

        session.add(
            SharedSyncBinding(
                sync_id=spec.sync_id,
                resource_type="remote_path_mapping",
                target_id=row.mapping_id,
                managed_by="shared_sync",
                content_hash=content_hash,
                locked_fields_json=json.dumps(locked),
                status="active",
                last_synced_at=now,
                created_at=now,
                updated_at=now,
            )
        )
        await session.commit()
        counts["created"] += 1

    async def _handle_missing_bindings(
        self,
        session: AsyncSession,
        *,
        policy: SyncMissingPolicy,
        seen_keys: set[tuple[str, str]],
        binding_map: dict[tuple[str, str], SharedSyncBinding],
        counts: dict[str, int],
    ) -> None:
        now = utcnow()
        for key, binding in binding_map.items():
            if key in seen_keys or binding.status != "active":
                continue

            res_type = binding.resource_type
            if policy == "disable":
                if res_type != "remote_path_mapping":
                    inst = await session.get(PluginInstance, binding.target_id)
                    if inst is not None:
                        inst.enabled = False
                        inst.updated_at = now
                binding.status = "disabled_missing"
                binding.updated_at = now
                counts["disabled"] += 1
            elif policy == "detach":
                binding.status = "detached"
                binding.locked_fields_json = "[]"
                binding.updated_at = now
                counts["detached"] += 1
            elif policy == "delete":
                if res_type == "remote_path_mapping":
                    mapping = await session.get(RemotePathMapping, binding.target_id)
                    if mapping is not None:
                        await session.delete(mapping)
                else:
                    inst = await session.get(PluginInstance, binding.target_id)
                    if inst is not None:
                        await session.delete(inst)
                await session.delete(binding)
                counts["deleted"] += 1
        await session.commit()

    async def run_sync(self, *, trigger: SyncRunTrigger = "manual") -> SharedSyncRunDTO:
        """Fetch, validate, and apply the shared manifest atomically (FR-004 to FR-007)."""
        async with self._sync_lock:
            source = (self._config.shared_config_source or "").strip()
            started = utcnow()
            if not source:
                async with self._db.session() as session:
                    run = SharedSyncRun(
                        source="",
                        trigger=trigger,
                        status="skipped",
                        started_at=started,
                        finished_at=utcnow(),
                    )
                    session.add(run)
                    await session.commit()
                    return _run_to_dto(run)

            redacted_source = redact_string(source)
            counts: dict[str, int] = {
                "created": 0,
                "updated": 0,
                "unchanged": 0,
                "disabled": 0,
                "detached": 0,
                "deleted": 0,
                "skipped": 0,
            }
            error_msg: str | None = None
            status_val: SyncRunStatus = "succeeded"

            try:
                raw_text = await self._fetch_raw_manifest(source)
                manifest = self._parse_and_resolve_manifest(raw_text)

                async with self._db.session() as session:
                    existing_bindings = (
                        await session.execute(select(SharedSyncBinding))
                    ).scalars().all()
                    binding_map: dict[tuple[str, str], SharedSyncBinding] = {
                        (b.resource_type, b.sync_id): b for b in existing_bindings
                    }

                    seen_keys: set[tuple[str, str]] = set()
                    for dc in manifest.download_clients:
                        seen_keys.add(("download_client", dc.sync_id))
                        await self._reconcile_plugin_resource(
                            session,
                            resource_type="download_client",
                            expected_category="download_clients",
                            spec=dc,
                            binding_map=binding_map,
                            counts=counts,
                        )
                    for idx in manifest.indexers:
                        seen_keys.add(("indexer", idx.sync_id))
                        await self._reconcile_plugin_resource(
                            session,
                            resource_type="indexer",
                            expected_category="indexers",
                            spec=idx,
                            binding_map=binding_map,
                            counts=counts,
                        )
                    for rpm in manifest.remote_path_mappings:
                        seen_keys.add(("remote_path_mapping", rpm.sync_id))
                        await self._reconcile_remote_path_mapping(
                            session,
                            spec=rpm,
                            binding_map=binding_map,
                            counts=counts,
                        )
                    for notif in manifest.notifications:
                        seen_keys.add(("notification", notif.sync_id))
                        await self._reconcile_plugin_resource(
                            session,
                            resource_type="notification",
                            expected_category="notifications",
                            spec=notif,
                            binding_map=binding_map,
                            counts=counts,
                        )

                    await self._handle_missing_bindings(
                        session,
                        policy=manifest.on_missing,
                        seen_keys=seen_keys,
                        binding_map=binding_map,
                        counts=counts,
                    )
            except Exception as exc:
                status_val = "failed"
                error_msg = redact_string(str(exc))
                logger.warning(
                    "shared_config_sync_failed",
                    source=redacted_source,
                    trigger=trigger,
                    error=error_msg,
                )

            async with self._db.session() as session:
                run = SharedSyncRun(
                    source=redacted_source,
                    trigger=trigger,
                    status=status_val,
                    created_count=counts["created"],
                    updated_count=counts["updated"],
                    unchanged_count=counts["unchanged"],
                    disabled_count=counts["disabled"],
                    detached_count=counts["detached"],
                    deleted_count=counts["deleted"],
                    skipped_count=counts["skipped"],
                    error_message=error_msg,
                    started_at=started,
                    finished_at=utcnow(),
                )
                session.add(run)
                await session.commit()
                dto = _run_to_dto(run)

            await self._event_bus.publish(
                "fleet.sync.completed",
                dto.model_dump(mode="json"),
                media_type="core",
            )
            return dto

    async def get_status(self, session: AsyncSession) -> SharedSyncStatusDTO:
        bindings_rows = (
            await session.execute(
                select(SharedSyncBinding).order_by(
                    SharedSyncBinding.resource_type.asc(),
                    SharedSyncBinding.sync_id.asc(),
                )
            )
        ).scalars().all()
        last_run_row = (
            await session.execute(
                select(SharedSyncRun).order_by(SharedSyncRun.started_at.desc()).limit(1)
            )
        ).scalar_one_or_none()

        source = self._config.shared_config_source
        return SharedSyncStatusDTO(
            enabled=self.enabled,
            source=redact_string(source) if source else None,
            interval_seconds=self._config.shared_config_sync_interval_seconds,
            bindings_count=len(bindings_rows),
            last_run=_run_to_dto(last_run_row) if last_run_row is not None else None,
            bindings=[_binding_to_dto(b) for b in bindings_rows],
        )

    async def list_history(
        self,
        session: AsyncSession,
        *,
        limit: int = 50,
    ) -> list[SharedSyncRunDTO]:
        stmt = (
            select(SharedSyncRun)
            .order_by(SharedSyncRun.started_at.desc())
            .limit(max(1, min(limit, 200)))
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [_run_to_dto(r) for r in rows]


class SharedConfigSyncHealthCheck:
    """Reports Shared Infrastructure Config Sync status to System Health Checks."""

    check_key = "core.shared_config_sync"
    source = "core.fleet.sync"
    media_type = "core"

    def __init__(self, *, config: InstanceConfig, db: DatabaseManager) -> None:
        self._config = config
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        if not self._config.shared_config_source:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="SHARED_SYNC_DISABLED",
                message="Shared declarative config sync is not configured.",
                remediation="",
            )

        async with self._db.session() as session:
            last_run = (
                await session.execute(
                    select(SharedSyncRun).order_by(SharedSyncRun.started_at.desc()).limit(1)
                )
            ).scalar_one_or_none()

        if last_run is None:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="SHARED_SYNC_PENDING",
                message="Shared config sync has not executed yet.",
                remediation="Run manual sync or verify startup sync task execution.",
            )

        if last_run.status == "failed":
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="SHARED_SYNC_FAILED",
                message=f"Last shared config sync failed: {last_run.error_message or 'unknown'}",
                remediation=(
                    "Inspect manifest syntax, secret references, and source availability."
                ),
            )

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="SHARED_SYNC_OK",
            message=(
                f"Shared config sync succeeded (created={last_run.created_count}, "
                f"updated={last_run.updated_count}, unchanged={last_run.unchanged_count})."
            ),
            remediation="",
        )
