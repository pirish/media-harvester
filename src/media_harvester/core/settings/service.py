from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import VALID_MEDIA_TYPE_SET
from media_harvester.core.crypto import SecretCipher
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import ScopedSetting
from media_harvester.core.logging import REDACTED, get_secret_registry


class ScopeNotFoundError(LookupError):
    """Raised when a settings scope is invalid or refers to a disabled media type."""


class ScopedSettingDTO(BaseModel):
    scope: str
    key: str
    value: Any = None
    is_secret: bool
    has_value: bool
    updated_at: datetime


class ScopedSettingUpsertDTO(BaseModel):
    key: str
    value: Any
    is_secret: bool = False


class ScopedSettingService:
    """Manages strictly partitioned settings (core vs media:{media_type}) with secret masking."""

    def __init__(
        self,
        *,
        enabled_media_types: tuple[str, ...],
        cipher: SecretCipher,
    ) -> None:
        self._enabled = set(enabled_media_types)
        self._cipher = cipher

    def validate_active_scope(self, scope: str) -> str:
        if scope == "core":
            return scope
        if scope.startswith("media:"):
            media_type = scope[len("media:") :]
            if media_type in VALID_MEDIA_TYPE_SET and media_type in self._enabled:
                return scope
        raise ScopeNotFoundError(
            f"Settings scope '{scope}' is invalid or belongs to a disabled media type"
        )

    async def verify_encrypted_rows_readable(self, session: AsyncSession) -> None:
        """Fail fast at startup if encrypted secret rows exist without a matching secret key."""
        stmt = select(ScopedSetting).where(ScopedSetting.is_secret.is_(True))
        result = await session.execute(stmt)
        registry = get_secret_registry()
        for row in result.scalars().all():
            raw_json = self._cipher.unprotect(row.value_json)
            try:
                val = json.loads(raw_json)
            except json.JSONDecodeError:
                val = raw_json
            if isinstance(val, str):
                registry.register(val)

    async def list_scope(self, session: AsyncSession, scope: str) -> list[ScopedSettingDTO]:
        self.validate_active_scope(scope)
        stmt = (
            select(ScopedSetting)
            .where(ScopedSetting.scope == scope)
            .order_by(ScopedSetting.key.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        items: list[ScopedSettingDTO] = []
        for row in rows:
            if row.is_secret:
                items.append(
                    ScopedSettingDTO(
                        scope=row.scope,
                        key=row.key,
                        value=None,
                        is_secret=True,
                        has_value=bool(row.value_json),
                        updated_at=row.updated_at,
                    )
                )
            else:
                decoded = json.loads(row.value_json)
                items.append(
                    ScopedSettingDTO(
                        scope=row.scope,
                        key=row.key,
                        value=decoded,
                        is_secret=False,
                        has_value=decoded is not None,
                        updated_at=row.updated_at,
                    )
                )
        return items

    async def get_raw_value(
        self,
        session: AsyncSession,
        scope: str,
        key: str,
    ) -> Any:
        self.validate_active_scope(scope)
        row = await session.get(ScopedSetting, (scope, key))
        if row is None:
            return None
        raw_json = self._cipher.unprotect(row.value_json) if row.is_secret else row.value_json
        return json.loads(raw_json)

    async def upsert_scope(
        self,
        session: AsyncSession,
        scope: str,
        updates: list[ScopedSettingUpsertDTO],
    ) -> list[ScopedSettingDTO]:
        self.validate_active_scope(scope)
        registry = get_secret_registry()
        now = utcnow()

        for item in updates:
            existing = await session.get(ScopedSetting, (scope, item.key))
            is_secret = item.is_secret or (existing.is_secret if existing is not None else False)

            # Preserve existing secret if caller sends null or masked placeholder
            if is_secret and existing is not None and item.value in (None, "", REDACTED):
                continue

            encoded_json = json.dumps(item.value)
            stored_value = self._cipher.protect(encoded_json) if is_secret else encoded_json

            if is_secret and isinstance(item.value, str):
                registry.register(item.value)

            if existing is None:
                session.add(
                    ScopedSetting(
                        scope=scope,
                        key=item.key,
                        value_json=stored_value,
                        is_secret=is_secret,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                existing.value_json = stored_value
                existing.is_secret = is_secret
                existing.updated_at = now

        await session.commit()
        return await self.list_scope(session, scope)
