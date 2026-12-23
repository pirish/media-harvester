"""Notification routing, burst coalescing, out-of-band delivery, and retry orchestration."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any, cast

import httpx
import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    NotificationDelivery,
    NotificationTargetConfig,
    PluginInstance,
)
from media_harvester.core.events import SystemEvent
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.debouncer import (
    NotificationDebouncer,
    translate_event_paths,
)
from media_harvester.core.notifications.models import (
    DeliveryStatus,
    NotificationCatalogEntryDTO,
    NotificationDeliveryDTO,
    NotificationDraftTestRequest,
    NotificationEvent,
    NotificationTargetCreate,
    NotificationTargetDTO,
    NotificationTargetUpdate,
    NotificationTestResponse,
    PathMappingDTO,
)
from media_harvester.core.plugins.contracts import (
    ALL_NOTIFICATION_TRIGGERS,
    NotificationPlugin,
    NotificationTrigger,
    PluginContext,
)
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.schema import extract_plugin_schema, get_secret_field_names
from media_harvester.core.plugins.service import (
    PluginConfigValidationError,
    PluginInstanceDTO,
    PluginInstanceService,
    PluginNotFoundError,
)

logger = structlog.get_logger(__name__)

RETRY_BACKOFF_SECONDS: tuple[int, ...] = (30, 120, 300)
CUSTOM_SCRIPT_PLUGIN_ID = "notifications.custom_script"


class NotificationValidationError(ValueError):
    """Raised when notification target config, triggers, or media scopes are invalid (HTTP 422)."""

    def __init__(
        self,
        message: str,
        *,
        field_errors: dict[str, list[str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.field_errors = field_errors or {}


class NotificationForbiddenError(PermissionError):
    """Raised on RBAC or boot-opt-in Custom Script security violations (HTTP 403)."""


class NotificationNotFoundError(LookupError):
    """Raised when a notification target or delivery record does not exist (HTTP 404)."""


def _normalize_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    return sorted({t.strip().lower() for t in tags if t and t.strip()})


def _parse_triggers(raw_json: str) -> list[NotificationTrigger]:
    loaded = json.loads(raw_json or "[]")
    if not isinstance(loaded, list):
        return []
    valid = set(ALL_NOTIFICATION_TRIGGERS)
    return [cast(NotificationTrigger, t) for t in loaded if t in valid]


def _parse_path_mappings(raw_json: str) -> list[PathMappingDTO]:
    loaded = json.loads(raw_json or "[]")
    if not isinstance(loaded, list):
        return []
    out: list[PathMappingDTO] = []
    for item in loaded:
        if isinstance(item, dict):
            with contextlib.suppress(Exception):
                out.append(PathMappingDTO.model_validate(item))
    return out


def _delivery_row_to_dto(row: NotificationDelivery) -> NotificationDeliveryDTO:
    return NotificationDeliveryDTO(
        delivery_id=row.delivery_id,
        instance_id=row.instance_id,
        target_name=row.target_name,
        plugin_id=row.plugin_id,
        event_id=row.event_id,
        trigger=cast(NotificationTrigger, row.trigger),
        media_type=row.media_type,
        coalesce_key=row.coalesce_key,
        coalesced_count=row.coalesced_count,
        status=cast(DeliveryStatus, row.status),
        attempt_count=row.attempt_count,
        max_attempts=row.max_attempts,
        next_retry_at=row.next_retry_at,
        latency_ms=row.latency_ms,
        error_message=row.error_message,
        created_at=row.created_at,
        completed_at=row.completed_at,
    )


class NotificationService:
    """Manages notification targets, non-blocking event routing, debouncing, and retries."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        registry: PluginRegistry,
        plugin_service: PluginInstanceService,
        plugin_guard: PluginExecutionGuard,
        authz: AuthorizationService,
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._registry = registry
        self._plugin_service = plugin_service
        self._plugin_guard = plugin_guard
        self._authz = authz
        self._transport_provider = transport_provider
        self._debouncer = NotificationDebouncer(on_flush=self._on_debounced_flush)
        self._in_flight_tasks: set[asyncio.Task[Any]] = set()

    def _get_transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport_provider() if self._transport_provider is not None else None

    def _track_task(self, coro: Any) -> asyncio.Task[Any]:
        task: asyncio.Task[Any] = asyncio.create_task(coro)
        self._in_flight_tasks.add(task)
        task.add_done_callback(self._in_flight_tasks.discard)
        return task

    def _get_notification_plugin_class(
        self, plugin_id: str
    ) -> type[NotificationPlugin[Any]]:
        plugin_cls = self._registry.get_plugin_class(plugin_id)
        if plugin_cls is None or not issubclass(plugin_cls, NotificationPlugin):
            raise NotificationNotFoundError(
                f"Notification plugin '{plugin_id}' is not installed or available."
            )
        return plugin_cls

    def _validate_media_types(self, media_types: list[str]) -> list[MediaType]:
        enabled = set(self._config.enabled_media_types_tuple)
        disabled = [mt for mt in media_types if mt not in enabled]
        if disabled:
            raise NotificationValidationError(
                f"Disabled media type(s) cannot be bound to notification targets: "
                f"{', '.join(disabled)}",
                field_errors={"media_types": [f"Disabled media type: {mt}" for mt in disabled]},
            )
        return [cast(MediaType, mt) for mt in dict.fromkeys(media_types)]

    def _validate_triggers(
        self,
        plugin_cls: type[NotificationPlugin[Any]],
        triggers: list[NotificationTrigger],
    ) -> list[NotificationTrigger]:
        supported = set(plugin_cls.supported_triggers)
        invalid = [t for t in triggers if t not in supported]
        if invalid:
            raise NotificationValidationError(
                f"Unsupported trigger(s) for '{plugin_cls.metadata.plugin_id}': "
                f"{', '.join(invalid)}",
                field_errors={"triggers": [f"Unsupported trigger: {t}" for t in invalid]},
            )
        return list(dict.fromkeys(triggers))

    def _enforce_plugin_security(
        self,
        plugin_cls: type[NotificationPlugin[Any]],
        principal: Principal,
        settings: dict[str, Any] | None = None,
    ) -> None:
        plugin_id = plugin_cls.metadata.plugin_id
        is_media_cron_cli = (
            plugin_id == "notifications.media_cron"
            and isinstance(settings, dict)
            and settings.get("transport") == "local_cli"
        )
        requires_admin = (
            bool(getattr(plugin_cls, "requires_admin", False))
            or plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
            or is_media_cron_cli
        )
        if requires_admin and not self._authz.can_access_admin(principal):
            raise NotificationForbiddenError(
                f"Plugin '{plugin_id}' requires administrator privileges."
            )
        if (
            plugin_id == CUSTOM_SCRIPT_PLUGIN_ID or is_media_cron_cli
        ) and not self._config.allow_custom_scripts:
            raise NotificationForbiddenError(
                "Local script/CLI execution notifications are disabled on this instance "
                "(set HARVESTER_ALLOW_CUSTOM_SCRIPTS=true to enable)."
            )

    def _compose_target_dto(
        self,
        inst: PluginInstanceDTO,
        cfg: NotificationTargetConfig | None,
    ) -> NotificationTargetDTO:
        plugin_cls = self._registry.get_plugin_class(inst.plugin_id)
        notif_cls: type[NotificationPlugin[Any]] | None = (
            plugin_cls
            if plugin_cls is not None and issubclass(plugin_cls, NotificationPlugin)
            else None
        )
        default_triggers = (
            list(notif_cls.default_triggers)
            if notif_cls is not None
            else list(ALL_NOTIFICATION_TRIGGERS)
        )
        default_debounce = (
            float(notif_cls.default_debounce_seconds)
            if notif_cls is not None
            else self._config.notification_default_debounce_seconds
        )
        plugin_name = plugin_cls.metadata.name if plugin_cls is not None else inst.plugin_id
        supports_pm = bool(notif_cls.supports_path_mapping) if notif_cls is not None else False
        req_admin = (
            bool(getattr(notif_cls, "requires_admin", False))
            or inst.plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
        )
        triggers = _parse_triggers(cfg.triggers_json) if cfg is not None else default_triggers
        tags = (
            _normalize_tags(json.loads(cfg.tags_json or "[]"))
            if cfg is not None
            else _normalize_tags(inst.tags)
        )
        path_mappings = (
            _parse_path_mappings(cfg.path_mappings_json) if cfg is not None else []
        )
        debounce = cfg.debounce_seconds if cfg is not None else default_debounce
        return NotificationTargetDTO(
            instance_id=inst.instance_id,
            plugin_id=inst.plugin_id,
            plugin_name=plugin_name,
            display_name=inst.display_name,
            enabled=inst.enabled,
            media_types=list(inst.media_types),
            triggers=triggers,
            tags=tags,
            path_mappings=path_mappings,
            debounce_seconds=debounce,
            supports_path_mapping=supports_pm,
            requires_admin=req_admin,
            settings=inst.settings,
            secret_fields_set=inst.secret_fields_set,
            circuit_state=inst.health.circuit_state,
            last_error=inst.health.last_error,
            managed_by=inst.managed_by,
            sync_id=inst.sync_id,
            locked_fields=list(inst.locked_fields),
            created_at=inst.created_at,
            updated_at=inst.updated_at,
        )

    # ------------------------------------------------------------------
    # Catalog & CRUD API
    # ------------------------------------------------------------------

    def list_catalog(self, principal: Principal) -> list[NotificationCatalogEntryDTO]:
        entries: list[NotificationCatalogEntryDTO] = []
        is_admin = self._authz.can_access_admin(principal)
        for desc, plugin_cls in self._registry.list_available_by_category("notifications"):
            if not issubclass(plugin_cls, NotificationPlugin):
                continue
            plugin_id = desc.plugin_id
            requires_admin = bool(getattr(plugin_cls, "requires_admin", False)) or (
                plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
            )
            available = True
            reason: str | None = None
            if plugin_id == CUSTOM_SCRIPT_PLUGIN_ID and not self._config.allow_custom_scripts:
                available = False
                reason = (
                    "Disabled by default. Start instance with "
                    "HARVESTER_ALLOW_CUSTOM_SCRIPTS=true to enable."
                )
            elif requires_admin and not is_admin:
                available = False
                reason = "Administrator role required."

            schema_dto = extract_plugin_schema(
                plugin_id=plugin_id,
                category="notifications",
                api_version=desc.api_version,
                config_cls=plugin_cls.config_schema,
            )
            entries.append(
                NotificationCatalogEntryDTO(
                    plugin_id=plugin_id,
                    name=desc.name,
                    version=desc.version,
                    author=desc.author,
                    description=desc.description,
                    source=desc.source,
                    api_version=desc.api_version,
                    config_schema=schema_dto.json_schema,
                    ui_fields=[h.model_dump(mode="json") for h in schema_dto.ui_fields],
                    supported_triggers=list(plugin_cls.supported_triggers),
                    default_triggers=list(plugin_cls.default_triggers),
                    default_debounce_seconds=float(plugin_cls.default_debounce_seconds),
                    supports_path_mapping=bool(plugin_cls.supports_path_mapping),
                    requires_admin=requires_admin,
                    available=available,
                    unavailable_reason=reason,
                )
            )
        entries.sort(key=lambda e: (not e.supports_path_mapping, e.name.lower()))
        return entries

    async def list_targets(
        self,
        session: AsyncSession,
        *,
        principal: Principal,
        media_type: MediaType | None = None,
    ) -> list[NotificationTargetDTO]:
        if media_type is not None:
            self._validate_media_types([media_type])
        instances = await self._plugin_service.list_instances(
            session,
            category="notifications",
            media_type=media_type,
            principal=principal,
        )
        cfg_rows = (await session.execute(select(NotificationTargetConfig))).scalars().all()
        cfg_map = {c.instance_id: c for c in cfg_rows}
        return [self._compose_target_dto(inst, cfg_map.get(inst.instance_id)) for inst in instances]

    async def get_target(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        principal: Principal,
    ) -> NotificationTargetDTO:
        inst = await self._plugin_service.get_instance(session, instance_id)
        if inst is None or inst.category != "notifications":
            raise NotificationNotFoundError(f"Notification target '{instance_id}' not found.")
        if not self._plugin_service.rbac.can_view_instance(principal, inst.media_types):
            raise NotificationForbiddenError("Not permitted to view this notification target.")
        cfg = await session.get(NotificationTargetConfig, instance_id)
        return self._compose_target_dto(inst, cfg)

    async def create_target(
        self,
        session: AsyncSession,
        payload: NotificationTargetCreate,
        *,
        principal: Principal,
    ) -> NotificationTargetDTO:
        plugin_cls = self._get_notification_plugin_class(payload.plugin_id)
        self._enforce_plugin_security(plugin_cls, principal, payload.settings)
        media_types = self._validate_media_types(payload.media_types)
        if not self._plugin_service.rbac.can_mutate_instance(principal, media_types):
            raise NotificationForbiddenError(
                "Insufficient permissions to create a notification target with this media scope."
            )

        triggers = (
            self._validate_triggers(plugin_cls, payload.triggers)
            if payload.triggers is not None
            else list(plugin_cls.default_triggers)
        )
        tags = _normalize_tags(payload.tags)
        debounce = (
            float(payload.debounce_seconds)
            if payload.debounce_seconds is not None
            else float(plugin_cls.default_debounce_seconds)
        )
        mappings_json = json.dumps([m.model_dump(mode="json") for m in payload.path_mappings])

        try:
            inst = await self._plugin_service.create_instance(
                session,
                plugin_id=payload.plugin_id,
                display_name=payload.display_name,
                settings=payload.settings,
                enabled=payload.enabled,
                priority=payload.priority,
                media_types=media_types,
                tags=tags,
            )
        except PluginConfigValidationError as exc:
            raise NotificationValidationError(str(exc), field_errors=exc.field_errors) from exc
        except PluginNotFoundError as exc:
            raise NotificationNotFoundError(str(exc)) from exc

        now = utcnow()
        cfg = NotificationTargetConfig(
            instance_id=inst.instance_id,
            triggers_json=json.dumps(triggers),
            tags_json=json.dumps(tags),
            path_mappings_json=mappings_json,
            debounce_seconds=debounce,
            created_at=now,
            updated_at=now,
        )
        session.add(cfg)
        await session.commit()
        return self._compose_target_dto(inst, cfg)

    async def update_target(
        self,
        session: AsyncSession,
        instance_id: str,
        payload: NotificationTargetUpdate,
        *,
        principal: Principal,
    ) -> NotificationTargetDTO:
        existing = await self._plugin_service.get_instance(session, instance_id)
        if existing is None or existing.category != "notifications":
            raise NotificationNotFoundError(f"Notification target '{instance_id}' not found.")

        plugin_cls = self._get_notification_plugin_class(existing.plugin_id)
        effective_settings = (
            payload.settings if payload.settings is not None else existing.settings
        )
        self._enforce_plugin_security(plugin_cls, principal, effective_settings)
        if not self._plugin_service.rbac.can_mutate_instance(principal, existing.media_types):
            raise NotificationForbiddenError("Not permitted to update this notification target.")

        new_media_types: list[MediaType] | None = None
        if payload.media_types is not None:
            new_media_types = self._validate_media_types(payload.media_types)
            if not self._plugin_service.rbac.can_mutate_instance(principal, new_media_types):
                raise NotificationForbiddenError(
                    "Not permitted to expand notification target to requested media scope."
                )

        new_triggers: list[NotificationTrigger] | None = None
        if payload.triggers is not None:
            new_triggers = self._validate_triggers(plugin_cls, payload.triggers)

        new_tags = _normalize_tags(payload.tags) if payload.tags is not None else None

        try:
            updated = await self._plugin_service.update_instance(
                session,
                instance_id,
                display_name=payload.display_name,
                enabled=payload.enabled,
                priority=payload.priority,
                media_types=new_media_types,
                tags=new_tags,
                settings=payload.settings,
            )
        except PluginConfigValidationError as exc:
            raise NotificationValidationError(str(exc), field_errors=exc.field_errors) from exc
        except PluginNotFoundError as exc:
            raise NotificationNotFoundError(str(exc)) from exc

        if updated is None:
            raise NotificationNotFoundError(f"Notification target '{instance_id}' not found.")

        cfg = await session.get(NotificationTargetConfig, instance_id)
        now = utcnow()
        if cfg is None:
            cfg = NotificationTargetConfig(
                instance_id=instance_id,
                triggers_json=json.dumps(
                    new_triggers if new_triggers is not None else list(plugin_cls.default_triggers)
                ),
                tags_json=json.dumps(new_tags if new_tags is not None else updated.tags),
                path_mappings_json=json.dumps(
                    [m.model_dump(mode="json") for m in (payload.path_mappings or [])]
                ),
                debounce_seconds=(
                    float(payload.debounce_seconds)
                    if payload.debounce_seconds is not None
                    else float(plugin_cls.default_debounce_seconds)
                ),
                created_at=now,
                updated_at=now,
            )
            session.add(cfg)
        else:
            if new_triggers is not None:
                cfg.triggers_json = json.dumps(new_triggers)
            if new_tags is not None:
                cfg.tags_json = json.dumps(new_tags)
            if payload.path_mappings is not None:
                cfg.path_mappings_json = json.dumps(
                    [m.model_dump(mode="json") for m in payload.path_mappings]
                )
            if payload.debounce_seconds is not None:
                cfg.debounce_seconds = float(payload.debounce_seconds)
            cfg.updated_at = now

        await session.commit()
        return self._compose_target_dto(updated, cfg)

    async def delete_target(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        principal: Principal,
    ) -> None:
        existing = await self._plugin_service.get_instance(session, instance_id)
        if existing is None or existing.category != "notifications":
            raise NotificationNotFoundError(f"Notification target '{instance_id}' not found.")
        if not self._plugin_service.rbac.can_mutate_instance(principal, existing.media_types):
            raise NotificationForbiddenError("Not permitted to delete this notification target.")
        plugin_cls = self._get_notification_plugin_class(existing.plugin_id)
        if (
            existing.plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
            or bool(getattr(plugin_cls, "requires_admin", False))
        ) and not self._authz.can_access_admin(principal):
            raise NotificationForbiddenError(
                f"Admin privileges required to delete '{existing.plugin_id}'."
            )
        await self._plugin_service.delete_instance(session, instance_id)

    async def test_draft(
        self,
        session: AsyncSession,
        payload: NotificationDraftTestRequest,
        *,
        principal: Principal,
    ) -> NotificationTestResponse:
        plugin_cls = self._get_notification_plugin_class(payload.plugin_id)
        self._enforce_plugin_security(plugin_cls, principal, payload.settings)

        draft_media: list[MediaType] | None = None
        if payload.media_types is not None:
            draft_media = self._validate_media_types(payload.media_types)
        existing_media: list[MediaType] | None = None
        if payload.existing_instance_id is not None:
            existing = await self._plugin_service.get_instance(
                session, payload.existing_instance_id
            )
            if existing is None or existing.category != "notifications":
                raise NotificationNotFoundError(
                    f"Existing notification target '{payload.existing_instance_id}' not found."
                )
            existing_media = existing.media_types

        if not self._plugin_service.rbac.can_test_draft(
            principal,
            draft_media_types=draft_media,
            existing_media_types=existing_media,
        ):
            raise NotificationForbiddenError(
                "Not permitted to test a draft notification target for this scope."
            )

        try:
            res = await self._plugin_service.test_draft(
                session,
                plugin_id=payload.plugin_id,
                settings=payload.settings,
                existing_instance_id=payload.existing_instance_id,
                transport=self._get_transport(),
            )
        except PluginConfigValidationError as exc:
            raise NotificationValidationError(str(exc), field_errors=exc.field_errors) from exc
        except PluginNotFoundError as exc:
            raise NotificationNotFoundError(str(exc)) from exc

        return NotificationTestResponse(
            ok=res.ok,
            message=redact_string(res.message),
            latency_ms=res.latency_ms,
            details=res.details,
        )

    async def test_saved(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        principal: Principal,
    ) -> NotificationTestResponse:
        existing = await self._plugin_service.get_instance(session, instance_id)
        if existing is None or existing.category != "notifications":
            raise NotificationNotFoundError(f"Notification target '{instance_id}' not found.")
        plugin_cls = self._get_notification_plugin_class(existing.plugin_id)
        self._enforce_plugin_security(plugin_cls, principal, existing.settings)
        if not self._plugin_service.rbac.can_mutate_instance(principal, existing.media_types):
            raise NotificationForbiddenError("Not permitted to test this notification target.")
        try:
            res = await self._plugin_service.test_saved_instance(
                session,
                instance_id,
                transport=self._get_transport(),
            )
        except PluginNotFoundError as exc:
            raise NotificationNotFoundError(str(exc)) from exc

        return NotificationTestResponse(
            ok=res.ok,
            message=redact_string(res.message),
            latency_ms=res.latency_ms,
            details=res.details,
        )

    # ------------------------------------------------------------------
    # Delivery History & Manual Retry API
    # ------------------------------------------------------------------

    async def list_deliveries(
        self,
        session: AsyncSession,
        *,
        principal: Principal,
        instance_id: str | None = None,
        status: DeliveryStatus | None = None,
        media_type: str | None = None,
        trigger: NotificationTrigger | None = None,
        limit: int = 100,
    ) -> list[NotificationDeliveryDTO]:
        stmt = select(NotificationDelivery).order_by(NotificationDelivery.created_at.desc())
        if instance_id:
            stmt = stmt.where(NotificationDelivery.instance_id == instance_id)
        if status:
            stmt = stmt.where(NotificationDelivery.status == status)
        if media_type:
            stmt = stmt.where(NotificationDelivery.media_type == media_type)
        if trigger:
            stmt = stmt.where(NotificationDelivery.trigger == trigger)
        stmt = stmt.limit(max(1, min(limit, 500)))
        rows = (await session.execute(stmt)).scalars().all()

        if self._authz.can_access_admin(principal):
            return [_delivery_row_to_dto(r) for r in rows]

        permitted = set(self._authz.effective_media_types(principal))
        return [
            _delivery_row_to_dto(r)
            for r in rows
            if r.media_type in permitted or r.media_type == "core"
        ]

    async def retry_delivery(
        self,
        session: AsyncSession,
        delivery_id: str,
        *,
        principal: Principal,
    ) -> NotificationDeliveryDTO:
        row = await session.get(NotificationDelivery, delivery_id)
        if row is None:
            raise NotificationNotFoundError(f"Notification delivery '{delivery_id}' not found.")

        inst = await self._plugin_service.get_instance(session, row.instance_id)
        if inst is None:
            raise NotificationNotFoundError(
                f"Target '{row.instance_id}' for delivery '{delivery_id}' no longer exists."
            )
        plugin_cls = self._get_notification_plugin_class(inst.plugin_id)
        self._enforce_plugin_security(plugin_cls, principal)
        if not self._plugin_service.rbac.can_mutate_instance(principal, inst.media_types):
            raise NotificationForbiddenError("Not permitted to retry this notification delivery.")

        row.status = "pending"
        row.next_retry_at = None
        row.error_message = None
        row.completed_at = None
        row.max_attempts = max(row.max_attempts, row.attempt_count + 1)
        await session.commit()

        await self._execute_delivery(delivery_id)

        async with self._db.session() as fresh_session:
            refreshed = await fresh_session.get(NotificationDelivery, delivery_id)
            if refreshed is None:
                raise NotificationNotFoundError(f"Delivery '{delivery_id}' disappeared.")
            return _delivery_row_to_dto(refreshed)

    # ------------------------------------------------------------------
    # Non-Blocking Event Ingestion, Routing, Debouncing & Out-of-Band Delivery
    # ------------------------------------------------------------------

    async def handle_system_event(self, evt: SystemEvent) -> None:
        """EventBus listener bridging `lifecycle.notification` events non-blockingly."""
        if evt.event != "lifecycle.notification":
            return
        try:
            notification_event = NotificationEvent.model_validate(evt.payload)
        except Exception as exc:
            logger.warning(
                "notification_event_parse_failed",
                error=redact_string(str(exc)),
            )
            return
        await self.enqueue_event(notification_event)

    async def enqueue_event(self, event: NotificationEvent) -> None:
        """Strictly non-blocking entry point (< 10 ms) scheduling async routing & delivery."""
        self._track_task(self._route_event(event))

    def _matches_target(
        self,
        *,
        target_media_types: list[MediaType],
        target_triggers: list[NotificationTrigger],
        target_tags: list[str],
        event: NotificationEvent,
    ) -> bool:
        if event.trigger not in target_triggers:
            return False

        if event.media_type == "core":
            if target_media_types:
                return False
        else:
            if event.media_type not in self._config.enabled_media_types_tuple:
                return False
            if target_media_types and event.media_type not in target_media_types:
                return False

        if target_tags:
            event_tags = {t.strip().lower() for t in event.tags if t and t.strip()}
            if not event_tags.intersection(target_tags):
                return False

        return True

    async def _route_event(self, event: NotificationEvent) -> None:
        try:
            async with self._db.session() as session:
                stmt = select(PluginInstance).where(
                    PluginInstance.category == "notifications",
                    PluginInstance.enabled.is_(True),
                )
                instances = (await session.execute(stmt)).scalars().all()
                if not instances:
                    return
                cfg_rows = (await session.execute(select(NotificationTargetConfig))).scalars().all()
                cfg_map = {c.instance_id: c for c in cfg_rows}

            for row in instances:
                plugin_cls = self._registry.get_plugin_class(row.plugin_id)
                if plugin_cls is None or not issubclass(plugin_cls, NotificationPlugin):
                    continue
                if (
                    row.plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
                    and not self._config.allow_custom_scripts
                ):
                    continue

                cfg = cfg_map.get(row.instance_id)
                target_media_types = cast(list[MediaType], json.loads(row.media_types_json or "[]"))
                triggers = (
                    _parse_triggers(cfg.triggers_json)
                    if cfg is not None
                    else list(plugin_cls.default_triggers)
                )
                tags = (
                    _normalize_tags(json.loads(cfg.tags_json or "[]"))
                    if cfg is not None
                    else _normalize_tags(json.loads(row.tags_json or "[]"))
                )
                debounce = (
                    float(cfg.debounce_seconds)
                    if cfg is not None
                    else float(plugin_cls.default_debounce_seconds)
                )

                if not self._matches_target(
                    target_media_types=target_media_types,
                    target_triggers=triggers,
                    target_tags=tags,
                    event=event,
                ):
                    continue

                await self._debouncer.submit(
                    instance_id=row.instance_id,
                    event=event,
                    debounce_seconds=debounce,
                )
        except Exception as exc:
            logger.warning(
                "notification_routing_error",
                trigger=event.trigger,
                media_type=event.media_type,
                error=redact_string(str(exc)),
            )

    async def _on_debounced_flush(
        self,
        target_id: str,
        coalesce_key: str,
        event: NotificationEvent,
    ) -> None:
        try:
            async with self._db.session() as session:
                row = await session.get(PluginInstance, target_id)
                if row is None or not row.enabled:
                    return
                cfg = await session.get(NotificationTargetConfig, target_id)
                mappings = _parse_path_mappings(cfg.path_mappings_json) if cfg is not None else []
                translated = translate_event_paths(event, mappings) if mappings else event

                delivery = NotificationDelivery(
                    instance_id=row.instance_id,
                    target_name=row.display_name,
                    plugin_id=row.plugin_id,
                    event_id=translated.event_id,
                    trigger=translated.trigger,
                    media_type=translated.media_type,
                    coalesce_key=coalesce_key,
                    coalesced_count=translated.coalesced_count,
                    payload_json=translated.model_dump_json(),
                    status="pending",
                    attempt_count=0,
                    max_attempts=self._config.notification_max_retry_attempts,
                    created_at=utcnow(),
                )
                session.add(delivery)
                await session.commit()
                delivery_id = delivery.delivery_id

            self._track_task(self._execute_delivery(delivery_id))
        except Exception as exc:
            logger.warning(
                "notification_flush_persist_failed",
                target_id=target_id,
                error=redact_string(str(exc)),
            )

    async def _execute_delivery(self, delivery_id: str) -> None:
        async with self._db.session() as session:
            delivery = await session.get(NotificationDelivery, delivery_id)
            if delivery is None:
                return
            inst_row = await session.get(PluginInstance, delivery.instance_id)
            if inst_row is None:
                delivery.status = "failed"
                delivery.error_message = "Notification target no longer exists."
                delivery.completed_at = utcnow()
                await session.commit()
                return

            plugin_cls = self._registry.get_plugin_class(inst_row.plugin_id)
            if plugin_cls is None or not issubclass(plugin_cls, NotificationPlugin):
                delivery.status = "failed"
                delivery.error_message = f"Plugin '{inst_row.plugin_id}' is unavailable."
                delivery.completed_at = utcnow()
                await session.commit()
                return

            if (
                inst_row.plugin_id == CUSTOM_SCRIPT_PLUGIN_ID
                and not self._config.allow_custom_scripts
            ):
                delivery.status = "failed"
                delivery.error_message = "Custom Script execution is disabled."
                delivery.completed_at = utcnow()
                await session.commit()
                return

            secret_fields = get_secret_field_names(plugin_cls.config_schema)
            plain_settings = self._plugin_service._decrypt_stored_settings(
                self._plugin_service._stored_settings_dict(inst_row),
                secret_fields,
            )
            validated_config = plugin_cls.config_schema.model_validate(plain_settings)
            event = NotificationEvent.model_validate_json(delivery.payload_json)
            instance_id = inst_row.instance_id
            plugin_id = inst_row.plugin_id
            media_type = delivery.media_type

        plugin = plugin_cls()
        started = time.monotonic()
        error_msg: str | None = None
        try:
            async with create_plugin_http_client(
                self._config,
                timeout_seconds=self._config.plugin_default_timeout_seconds,
                transport=self._get_transport(),
            ) as http_client:
                ctx = PluginContext(
                    instance_id=instance_id,
                    plugin_id=plugin_id,
                    http_client=http_client,
                    logger=structlog.get_logger(f"plugin.{plugin_id}"),
                )

                async def _invoke() -> Any:
                    return await plugin.send_event(validated_config, ctx, event)

                await self._plugin_guard.execute(
                    instance_id=instance_id,
                    operation=_invoke,
                    media_type=media_type,
                )
        except Exception as exc:
            error_msg = redact_string(str(exc))

        elapsed_ms = int((time.monotonic() - started) * 1000)
        now = utcnow()
        async with self._db.session() as session:
            delivery = await session.get(NotificationDelivery, delivery_id)
            if delivery is None:
                return
            delivery.attempt_count += 1
            delivery.latency_ms = elapsed_ms
            if error_msg is None:
                delivery.status = "delivered"
                delivery.error_message = None
                delivery.next_retry_at = None
                delivery.completed_at = now
            else:
                delivery.error_message = error_msg
                if delivery.attempt_count < delivery.max_attempts:
                    idx = min(delivery.attempt_count - 1, len(RETRY_BACKOFF_SECONDS) - 1)
                    delay = RETRY_BACKOFF_SECONDS[idx]
                    delivery.status = "retrying"
                    delivery.next_retry_at = now + timedelta(seconds=delay)
                else:
                    delivery.status = "failed"
                    delivery.next_retry_at = None
                    delivery.completed_at = now
            await session.commit()

    async def process_due_retries(self) -> int:
        """Process persisted `retrying` deliveries whose `next_retry_at` has elapsed."""
        now = utcnow()
        async with self._db.session() as session:
            stmt = (
                select(NotificationDelivery.delivery_id)
                .where(
                    NotificationDelivery.status == "retrying",
                    NotificationDelivery.next_retry_at.is_not(None),
                    NotificationDelivery.next_retry_at <= now,
                )
                .order_by(NotificationDelivery.next_retry_at.asc())
                .limit(50)
            )
            due_ids = list((await session.execute(stmt)).scalars().all())

        for delivery_id in due_ids:
            await self._execute_delivery(delivery_id)
        return len(due_ids)

    async def prune_old_deliveries(self) -> int:
        """Remove historical completed delivery rows older than retention policy."""
        cutoff = utcnow() - timedelta(days=self._config.notification_delivery_retention_days)
        async with self._db.session() as session:
            stmt = delete(NotificationDelivery).where(
                NotificationDelivery.created_at < cutoff,
                NotificationDelivery.status.in_(["delivered", "failed"]),
            )
            result = await session.execute(stmt)
            await session.commit()
            return int(getattr(result, "rowcount", 0) or 0)

    async def flush_pending(self) -> None:
        """Drain all queued routing tasks, debouncer timers, and in-flight deliveries."""
        for _ in range(10):
            pending_tasks = list(self._in_flight_tasks)
            if pending_tasks:
                await asyncio.gather(*pending_tasks, return_exceptions=True)
            if self._debouncer.pending_count > 0:
                await self._debouncer.flush_all()
            if not self._in_flight_tasks and self._debouncer.pending_count == 0:
                break

    async def shutdown(self) -> None:
        """Cancel pending timers and finish in-flight deliveries cleanly on app shutdown."""
        self._debouncer.cancel_all()
        if self._in_flight_tasks:
            await asyncio.gather(*list(self._in_flight_tasks), return_exceptions=True)
