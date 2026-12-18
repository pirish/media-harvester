from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime
from typing import Any, cast

import httpx
import structlog
from pydantic import BaseModel, SecretStr, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.auth.contracts import AuthorizationService, Principal
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.crypto import PLAINTEXT_PREFIX, SecretCipher
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginHealthState, PluginInstance, SharedSyncBinding
from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.plugins.contracts import (
    BasePlugin,
    ConnectionTestResult,
    PluginCategory,
    PluginConfigSchema,
    PluginContext,
    PluginExecutionPolicy,
    PluginInstanceStatus,
)
from media_harvester.core.plugins.guard import (
    PluginHealthStateDTO,
    health_row_to_dto,
    is_circuit_currently_open,
)
from media_harvester.core.plugins.http import create_plugin_http_client
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.schema import (
    SECRET_MASK,
    format_validation_errors,
    get_secret_field_names,
)

logger = structlog.get_logger(__name__)


class PluginNotFoundError(LookupError):
    """Raised when a plugin_id or instance_id does not exist."""


class ManagedResourceConflictError(RuntimeError):
    """Raised when attempting to overwrite or delete a Shared Sync locked field/resource (409)."""

    def __init__(self, message: str, *, locked_fields: list[str] | None = None) -> None:
        super().__init__(message)
        self.locked_fields = locked_fields or []


class PluginConfigValidationError(ValueError):
    """Raised when plugin settings fail Pydantic v2 schema validation."""

    def __init__(
        self, field_errors: dict[str, list[str]], message: str = "Invalid plugin configuration"
    ) -> None:
        super().__init__(message)
        self.field_errors = field_errors


class PluginInstanceDTO(BaseModel):
    instance_id: str
    plugin_id: str
    category: PluginCategory
    display_name: str
    enabled: bool
    priority: int
    media_types: list[MediaType]
    tags: list[str]
    settings: dict[str, Any]
    secret_fields_set: list[str]
    execution_policy: PluginExecutionPolicy | None = None
    status: PluginInstanceStatus
    health: PluginHealthStateDTO
    managed_by: str | None = None
    sync_id: str | None = None
    locked_fields: list[str] = []
    created_at: datetime
    updated_at: datetime


class ResolvedPluginInstance:
    """Active, decrypted, priority-resolved plugin instance ready for execution."""

    def __init__(
        self,
        *,
        dto: PluginInstanceDTO,
        plugin_cls: type[BasePlugin[Any]],
        validated_config: PluginConfigSchema,
        execution_policy: PluginExecutionPolicy | None,
    ) -> None:
        self.dto = dto
        self.plugin_cls = plugin_cls
        self.validated_config = validated_config
        self.execution_policy = execution_policy


class PluginAuthorizationHelper:
    """Enforces Clarification Q5 RBAC matrix for plugin instances and draft tests."""

    def __init__(self, authz: AuthorizationService) -> None:
        self._authz = authz

    def can_view_instance(
        self,
        principal: Principal,
        instance_media_types: list[MediaType],
    ) -> bool:
        if not principal.authenticated:
            return False
        if self._authz.can_access_admin(principal):
            return True
        permitted = set(self._authz.effective_media_types(principal))
        if not permitted:
            return False
        # Global instance ([]) serves all enabled media types -> visible read-only
        if not instance_media_types:
            return True
        return bool(permitted.intersection(instance_media_types))

    def can_mutate_instance(
        self,
        principal: Principal,
        instance_media_types: list[MediaType],
    ) -> bool:
        if not principal.authenticated:
            return False
        if self._authz.can_access_admin(principal):
            return True
        if principal.role != "curator":
            return False
        # Curators cannot mutate global ([]) or multi-domain disallowed instances
        if not instance_media_types:
            return False
        permitted = set(self._authz.effective_media_types(principal))
        return set(instance_media_types).issubset(permitted)

    def can_test_draft(
        self,
        principal: Principal,
        *,
        draft_media_types: list[MediaType] | None,
        existing_media_types: list[MediaType] | None,
    ) -> bool:
        if not principal.authenticated:
            return False
        if self._authz.can_access_admin(principal):
            return True
        if principal.role != "curator":
            return False
        if existing_media_types is not None and not self.can_mutate_instance(
            principal, existing_media_types
        ):
            return False
        if draft_media_types is not None:
            return self.can_mutate_instance(principal, draft_media_types)
        return existing_media_types is not None


class PluginInstanceService:
    """Manages plugin instance persistence, secret encryption/masking, testing, and resolution."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        registry: PluginRegistry,
        cipher: SecretCipher,
        authz: AuthorizationService,
    ) -> None:
        self._config = config
        self._db = db
        self._registry = registry
        self._cipher = cipher
        self.rbac = PluginAuthorizationHelper(authz)

    def _compute_status(self, row: PluginInstance) -> PluginInstanceStatus:
        if not self._registry.is_available(row.plugin_id):
            return "missing_plugin"
        if not row.enabled:
            return "disabled"
        return "active"

    def _stored_settings_dict(self, row: PluginInstance) -> dict[str, Any]:
        loaded = json.loads(row.settings_json or "{}")
        return loaded if isinstance(loaded, dict) else {}

    def _decrypt_stored_settings(
        self,
        stored: dict[str, Any],
        secret_fields: frozenset[str],
    ) -> dict[str, Any]:
        decrypted: dict[str, Any] = {}
        registry = get_secret_registry()
        for key, val in stored.items():
            if key in secret_fields and isinstance(val, str):
                raw_json = self._cipher.unprotect(val)
                try:
                    decoded = json.loads(raw_json)
                except json.JSONDecodeError:
                    decoded = raw_json
                if isinstance(decoded, str):
                    registry.register(decoded)
                decrypted[key] = decoded
            else:
                decrypted[key] = val
        return decrypted

    def decrypt_settings_for_runtime(self, row: PluginInstance) -> dict[str, Any]:
        """Decrypt stored settings for an enabled plugin instance for internal runtime use."""
        plugin_cls = self._registry.get_plugin_class(row.plugin_id)
        secret_fields = (
            get_secret_field_names(plugin_cls.config_schema)
            if plugin_cls is not None
            else frozenset()
        )
        return self._decrypt_stored_settings(self._stored_settings_dict(row), secret_fields)

    def _encrypt_validated_settings(
        self,
        validated: PluginConfigSchema,
        secret_fields: frozenset[str],
    ) -> dict[str, Any]:
        # Dump raw values (unwrapping SecretStr) then protect secret fields via SecretCipher
        registry = get_secret_registry()
        dumped: dict[str, Any] = {}
        for field_name in type(validated).model_fields:
            raw_val = getattr(validated, field_name)
            if isinstance(raw_val, SecretStr):
                secret_plain = raw_val.get_secret_value()
                registry.register(secret_plain)
                dumped[field_name] = self._cipher.protect(json.dumps(secret_plain))
            elif field_name in secret_fields and raw_val is not None:
                if isinstance(raw_val, str):
                    registry.register(raw_val)
                dumped[field_name] = self._cipher.protect(json.dumps(raw_val))
            else:
                dumped[field_name] = json.loads(json.dumps(raw_val, default=str))
        return dumped

    def _mask_settings_for_api(
        self,
        stored: dict[str, Any],
        secret_fields: frozenset[str],
    ) -> tuple[dict[str, Any], list[str]]:
        masked: dict[str, Any] = {}
        secret_set: list[str] = []
        for key, val in stored.items():
            is_protected_blob = isinstance(val, str) and (
                val.startswith("enc:v1:") or val.startswith(PLAINTEXT_PREFIX)
            )
            if key in secret_fields or is_protected_blob:
                if val not in (None, ""):
                    masked[key] = SECRET_MASK
                    secret_set.append(key)
                else:
                    masked[key] = None
            else:
                masked[key] = val
        secret_set.sort()
        return masked, secret_set

    def _merge_and_validate(
        self,
        plugin_cls: type[BasePlugin[Any]],
        incoming_settings: dict[str, Any],
        *,
        existing_stored: dict[str, Any] | None = None,
    ) -> PluginConfigSchema:
        secret_fields = get_secret_field_names(plugin_cls.config_schema)
        existing_plain = (
            self._decrypt_stored_settings(existing_stored, secret_fields)
            if existing_stored is not None
            else {}
        )

        merged: dict[str, Any] = dict(incoming_settings)
        # Hydrate unchanged / masked / omitted secrets from existing instance
        for field_name in secret_fields:
            incoming_val = merged.get(field_name)
            if incoming_val in (None, "", SECRET_MASK) and field_name in existing_plain:
                merged[field_name] = existing_plain[field_name]

        try:
            return plugin_cls.config_schema.model_validate(merged)
        except ValidationError as exc:
            raise PluginConfigValidationError(format_validation_errors(exc)) from exc

    def _row_to_dto(
        self,
        row: PluginInstance,
        health_row: PluginHealthState | None,
        sync_binding: SharedSyncBinding | None = None,
    ) -> PluginInstanceDTO:
        plugin_cls = self._registry.get_plugin_class(row.plugin_id)
        secret_fields = (
            get_secret_field_names(plugin_cls.config_schema)
            if plugin_cls is not None
            else frozenset()
        )
        stored = self._stored_settings_dict(row)
        masked, secret_set = self._mask_settings_for_api(stored, secret_fields)

        policy = (
            PluginExecutionPolicy.model_validate_json(row.execution_policy_json)
            if row.execution_policy_json
            else None
        )
        media_types = cast(list[MediaType], json.loads(row.media_types_json or "[]"))
        tags = [str(t) for t in json.loads(row.tags_json or "[]")]
        managed_by: str | None = None
        sync_id: str | None = None
        locked_fields: list[str] = []
        if sync_binding is not None and sync_binding.status == "active":
            managed_by = sync_binding.managed_by
            sync_id = sync_binding.sync_id
            raw_locked = json.loads(sync_binding.locked_fields_json or "[]")
            if isinstance(raw_locked, list):
                locked_fields = [str(f) for f in raw_locked]
        return PluginInstanceDTO(
            instance_id=row.instance_id,
            plugin_id=row.plugin_id,
            category=cast(PluginCategory, row.category),
            display_name=row.display_name,
            enabled=row.enabled,
            priority=row.priority,
            media_types=media_types,
            tags=tags,
            settings=masked,
            secret_fields_set=secret_set,
            execution_policy=policy,
            status=self._compute_status(row),
            health=health_row_to_dto(health_row, row.instance_id),
            managed_by=managed_by,
            sync_id=sync_id,
            locked_fields=locked_fields,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def verify_encrypted_plugin_settings_readable(self, session: AsyncSession) -> None:
        """Fail fast if encrypted plugin secrets cannot be decrypted and register live secrets."""
        rows = (await session.execute(select(PluginInstance))).scalars().all()
        registry = get_secret_registry()
        for row in rows:
            stored = self._stored_settings_dict(row)
            for val in stored.values():
                if isinstance(val, str) and (
                    val.startswith("enc:v1:") or val.startswith(PLAINTEXT_PREFIX)
                ):
                    raw_json = self._cipher.unprotect(val)
                    try:
                        decoded = json.loads(raw_json)
                    except json.JSONDecodeError:
                        decoded = raw_json
                    if isinstance(decoded, str):
                        registry.register(decoded)

    async def has_unencrypted_secrets(self, session: AsyncSession) -> bool:
        rows = (await session.execute(select(PluginInstance))).scalars().all()
        for row in rows:
            stored = self._stored_settings_dict(row)
            for val in stored.values():
                if isinstance(val, str) and val.startswith(PLAINTEXT_PREFIX):
                    return True
        return False

    async def create_instance(
        self,
        session: AsyncSession,
        *,
        plugin_id: str,
        display_name: str,
        settings: dict[str, Any],
        enabled: bool = True,
        priority: int = 25,
        media_types: list[MediaType] | None = None,
        tags: list[str] | None = None,
        execution_policy: PluginExecutionPolicy | None = None,
    ) -> PluginInstanceDTO:
        plugin_cls = self._registry.get_plugin_class(plugin_id)
        if plugin_cls is None:
            raise PluginNotFoundError(f"Plugin '{plugin_id}' is not installed or available")

        validated = self._merge_and_validate(plugin_cls, settings)
        secret_fields = get_secret_field_names(plugin_cls.config_schema)
        protected = self._encrypt_validated_settings(validated, secret_fields)
        now = utcnow()
        row = PluginInstance(
            plugin_id=plugin_id,
            category=plugin_cls.metadata.category,
            display_name=display_name.strip(),
            enabled=enabled,
            priority=priority,
            media_types_json=json.dumps(list(media_types or [])),
            tags_json=json.dumps(list(tags or [])),
            settings_json=json.dumps(protected),
            execution_policy_json=(
                execution_policy.model_dump_json() if execution_policy is not None else None
            ),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.flush()

        health = PluginHealthState(instance_id=row.instance_id, updated_at=now)
        session.add(health)
        await session.commit()
        return self._row_to_dto(row, health)

    async def _get_active_sync_binding(
        self, session: AsyncSession, instance_id: str
    ) -> SharedSyncBinding | None:
        stmt = select(SharedSyncBinding).where(
            SharedSyncBinding.target_id == instance_id,
            SharedSyncBinding.resource_type != "remote_path_mapping",
            SharedSyncBinding.status == "active",
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_instance(
        self, session: AsyncSession, instance_id: str
    ) -> PluginInstanceDTO | None:
        row = await session.get(PluginInstance, instance_id)
        if row is None:
            return None
        health = await session.get(PluginHealthState, instance_id)
        binding = await self._get_active_sync_binding(session, instance_id)
        return self._row_to_dto(row, health, binding)

    async def list_instances(
        self,
        session: AsyncSession,
        *,
        category: PluginCategory | None = None,
        media_type: MediaType | None = None,
        principal: Principal | None = None,
    ) -> list[PluginInstanceDTO]:
        stmt = select(PluginInstance).order_by(
            PluginInstance.priority.asc(),
            PluginInstance.display_name.asc(),
        )
        if category is not None:
            stmt = stmt.where(PluginInstance.category == category)
        rows = (await session.execute(stmt)).scalars().all()

        health_rows = (await session.execute(select(PluginHealthState))).scalars().all()
        health_map = {h.instance_id: h for h in health_rows}

        binding_rows = (
            await session.execute(
                select(SharedSyncBinding).where(
                    SharedSyncBinding.resource_type != "remote_path_mapping",
                    SharedSyncBinding.status == "active",
                )
            )
        ).scalars().all()
        binding_map = {b.target_id: b for b in binding_rows}

        result: list[PluginInstanceDTO] = []
        for row in rows:
            dto = self._row_to_dto(
                row, health_map.get(row.instance_id), binding_map.get(row.instance_id)
            )
            if media_type is not None and dto.media_types and media_type not in dto.media_types:
                continue
            if principal is not None and not self.rbac.can_view_instance(
                principal, dto.media_types
            ):
                continue
            result.append(dto)
        return result

    async def update_instance(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        display_name: str | None = None,
        enabled: bool | None = None,
        priority: int | None = None,
        media_types: list[MediaType] | None = None,
        tags: list[str] | None = None,
        settings: dict[str, Any] | None = None,
        execution_policy: PluginExecutionPolicy | None = None,
        update_execution_policy: bool = False,
        allow_managed_mutation: bool = False,
    ) -> PluginInstanceDTO | None:
        row = await session.get(PluginInstance, instance_id)
        if row is None:
            return None

        binding = await self._get_active_sync_binding(session, instance_id)
        if binding is not None and not allow_managed_mutation and settings is not None:
            raw_locked = json.loads(binding.locked_fields_json or "[]")
            locked_keys = {
                str(f).removeprefix("settings.")
                for f in (raw_locked if isinstance(raw_locked, list) else [])
                if str(f).startswith("settings.")
            }
            plugin_cls_chk = self._registry.get_plugin_class(row.plugin_id)
            secret_fields_chk = (
                get_secret_field_names(plugin_cls_chk.config_schema)
                if plugin_cls_chk is not None
                else frozenset()
            )
            existing_plain_chk = self._decrypt_stored_settings(
                self._stored_settings_dict(row), secret_fields_chk
            )
            violated: list[str] = []
            for key, incoming_val in settings.items():
                if key not in locked_keys:
                    continue
                if key in secret_fields_chk and incoming_val in (None, "", SECRET_MASK):
                    continue
                existing_val = existing_plain_chk.get(key)
                if str(incoming_val) != str(existing_val):
                    violated.append(f"settings.{key}")
            if violated:
                raise ManagedResourceConflictError(
                    "Resource is managed by Shared Sync; modify centrally managed connection "
                    f"fields in the shared manifest instead (locked: {', '.join(violated)}). "
                    "Local overrides (enabled, priority, tags, media_types, category) remain "
                    "editable.",
                    locked_fields=violated,
                )

        if settings is not None:
            plugin_cls = self._registry.get_plugin_class(row.plugin_id)
            if plugin_cls is None:
                raise PluginNotFoundError(
                    f"Cannot update settings for missing plugin '{row.plugin_id}'"
                )
            existing_stored = self._stored_settings_dict(row)
            validated = self._merge_and_validate(
                plugin_cls, settings, existing_stored=existing_stored
            )
            secret_fields = get_secret_field_names(plugin_cls.config_schema)
            protected = self._encrypt_validated_settings(validated, secret_fields)
            row.settings_json = json.dumps(protected)

        if display_name is not None:
            row.display_name = display_name.strip()
        if enabled is not None:
            row.enabled = enabled
        if priority is not None:
            row.priority = priority
        if media_types is not None:
            row.media_types_json = json.dumps(list(media_types))
        if tags is not None:
            row.tags_json = json.dumps(list(tags))
        if update_execution_policy:
            row.execution_policy_json = (
                execution_policy.model_dump_json() if execution_policy is not None else None
            )

        row.updated_at = utcnow()
        await session.commit()
        health = await session.get(PluginHealthState, instance_id)
        return self._row_to_dto(row, health, binding)

    async def delete_instance(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        allow_managed_mutation: bool = False,
    ) -> bool:
        row = await session.get(PluginInstance, instance_id)
        if row is None:
            return False
        if not allow_managed_mutation:
            binding = await self._get_active_sync_binding(session, instance_id)
            if binding is not None:
                raise ManagedResourceConflictError(
                    f"Resource '{row.display_name}' is managed by Shared Sync "
                    f"(sync_id='{binding.sync_id}'); remove it from the shared manifest instead.",
                )
        await session.delete(row)
        await session.commit()
        return True

    async def resolve_instances(
        self,
        session: AsyncSession,
        *,
        category: PluginCategory,
        media_type: MediaType,
        include_open_circuits: bool = False,
    ) -> list[ResolvedPluginInstance]:
        """Resolve active scope-matching instances in priority ASC, display_name ASC."""
        stmt = (
            select(PluginInstance)
            .where(PluginInstance.category == category, PluginInstance.enabled.is_(True))
            .order_by(PluginInstance.priority.asc(), PluginInstance.display_name.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        health_rows = (await session.execute(select(PluginHealthState))).scalars().all()
        health_map = {h.instance_id: h for h in health_rows}
        now = utcnow()

        resolved: list[ResolvedPluginInstance] = []
        for row in rows:
            plugin_cls = self._registry.get_plugin_class(row.plugin_id)
            if plugin_cls is None:
                continue
            dto = self._row_to_dto(row, health_map.get(row.instance_id))
            if dto.media_types and media_type not in dto.media_types:
                continue
            if not include_open_circuits and is_circuit_currently_open(dto.health, now):
                continue

            secret_fields = get_secret_field_names(plugin_cls.config_schema)
            plain_settings = self._decrypt_stored_settings(
                self._stored_settings_dict(row), secret_fields
            )
            validated = plugin_cls.config_schema.model_validate(plain_settings)
            resolved.append(
                ResolvedPluginInstance(
                    dto=dto,
                    plugin_cls=plugin_cls,
                    validated_config=validated,
                    execution_policy=dto.execution_policy,
                )
            )
        return resolved

    async def _run_connection_test(
        self,
        *,
        plugin_cls: type[BasePlugin[Any]],
        validated_config: PluginConfigSchema,
        instance_id: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ConnectionTestResult:
        plugin = plugin_cls()
        started = time.monotonic()
        async with create_plugin_http_client(
            self._config,
            timeout_seconds=timeout_seconds,
            transport=transport,
        ) as http_client:
            ctx = PluginContext(
                instance_id=instance_id,
                plugin_id=plugin_cls.metadata.plugin_id,
                http_client=http_client,
                logger=structlog.get_logger(f"plugin.{plugin_cls.metadata.plugin_id}"),
            )
            try:
                result = await asyncio.wait_for(
                    plugin.test_connection(validated_config, ctx),
                    timeout=timeout_seconds,
                )
            except TimeoutError:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                return ConnectionTestResult(
                    ok=False,
                    message=f"Connection test timed out after {timeout_seconds:.1f}s.",
                    details={"code": "TIMEOUT"},
                    latency_ms=elapsed_ms,
                )
            except Exception as exc:
                elapsed_ms = int((time.monotonic() - started) * 1000)
                return ConnectionTestResult(
                    ok=False,
                    message=redact_string(f"Connection test failed: {exc}"),
                    details={"code": "CONNECTION_ERROR"},
                    latency_ms=elapsed_ms,
                )

        elapsed_ms = int((time.monotonic() - started) * 1000)
        return ConnectionTestResult(
            ok=result.ok,
            message=redact_string(result.message),
            details={
                k: redact_string(str(v)) if isinstance(v, str) else v
                for k, v in result.details.items()
            },
            latency_ms=result.latency_ms if result.latency_ms is not None else elapsed_ms,
        )

    async def test_draft(
        self,
        session: AsyncSession,
        *,
        plugin_id: str,
        settings: dict[str, Any],
        existing_instance_id: str | None = None,
        execution_policy: PluginExecutionPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ConnectionTestResult:
        plugin_cls = self._registry.get_plugin_class(plugin_id)
        if plugin_cls is None:
            raise PluginNotFoundError(f"Plugin '{plugin_id}' is not installed or available")

        existing_stored: dict[str, Any] | None = None
        if existing_instance_id is not None:
            existing_row = await session.get(PluginInstance, existing_instance_id)
            if existing_row is None or existing_row.plugin_id != plugin_id:
                raise PluginNotFoundError(
                    f"Existing plugin instance '{existing_instance_id}' not found for '{plugin_id}'"
                )
            existing_stored = self._stored_settings_dict(existing_row)

        validated = self._merge_and_validate(plugin_cls, settings, existing_stored=existing_stored)
        timeout = (
            execution_policy.timeout_seconds
            if execution_policy and execution_policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        return await self._run_connection_test(
            plugin_cls=plugin_cls,
            validated_config=validated,
            instance_id=existing_instance_id or "draft",
            timeout_seconds=timeout,
            transport=transport,
        )

    async def test_saved_instance(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ConnectionTestResult:
        row = await session.get(PluginInstance, instance_id)
        if row is None:
            raise PluginNotFoundError(f"Plugin instance '{instance_id}' not found")
        plugin_cls = self._registry.get_plugin_class(row.plugin_id)
        if plugin_cls is None:
            raise PluginNotFoundError(
                f"Plugin '{row.plugin_id}' for instance '{instance_id}' is missing or unavailable"
            )
        secret_fields = get_secret_field_names(plugin_cls.config_schema)
        plain_settings = self._decrypt_stored_settings(
            self._stored_settings_dict(row), secret_fields
        )
        validated = plugin_cls.config_schema.model_validate(plain_settings)
        policy = (
            PluginExecutionPolicy.model_validate_json(row.execution_policy_json)
            if row.execution_policy_json
            else None
        )
        timeout = (
            policy.timeout_seconds
            if policy and policy.timeout_seconds is not None
            else self._config.plugin_default_timeout_seconds
        )
        return await self._run_connection_test(
            plugin_cls=plugin_cls,
            validated_config=validated,
            instance_id=instance_id,
            timeout_seconds=timeout,
            transport=transport,
        )
