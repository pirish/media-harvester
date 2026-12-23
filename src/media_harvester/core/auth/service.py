from __future__ import annotations

import json
import secrets
from collections.abc import Sequence
from datetime import UTC, timedelta
from typing import cast

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.auth.contracts import AuthSource, Principal
from media_harvester.core.config import InstanceConfig, MediaType, Role
from media_harvester.core.crypto import generate_api_key, generate_session_token, hash_token
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import ApiKey, AuthSession, RoleBinding, UserAccount
from media_harvester.core.logging import get_secret_registry


class SetupAlreadyCompletedError(PermissionError):
    """Raised when attempting first-run setup after an administrator already exists."""


class UserAlreadyExistsError(ValueError):
    """Raised when attempting to create a duplicate username."""


class AuthService:
    """Manages local/OIDC users, role bindings, rotatable API keys, and opaque sessions."""

    def __init__(self, config: InstanceConfig) -> None:
        self._config = config
        self._hasher = PasswordHasher()

    def hash_password(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify_password(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except VerifyMismatchError:
            return False

    async def has_any_admin(self, session: AsyncSession) -> bool:
        stmt = (
            select(func.count(UserAccount.user_id))
            .join(RoleBinding, RoleBinding.user_id == UserAccount.user_id)
            .where(UserAccount.is_active.is_(True), RoleBinding.role == "admin")
        )
        count = (await session.execute(stmt)).scalar_one()
        return int(count) > 0

    async def is_setup_required(self, session: AsyncSession) -> bool:
        if self._config.auth_mode not in {"forms", "basic"}:
            return False
        return not await self.has_any_admin(session)

    async def ensure_bootstrap_credentials(self, session: AsyncSession) -> str | None:
        """Seed headless admin (if configured) and ensure at least one active API key exists."""
        # 1. Headless admin bootstrap
        if (
            self._config.admin_username
            and self._config.admin_password
            and not await self.has_any_admin(session)
        ):
            await self.create_user(
                session,
                username=self._config.admin_username,
                password=self._config.admin_password.get_secret_value(),
                role="admin",
                allowed_media_types=None,
            )

        # 2. Ensure an initial rotatable API key exists on first boot
        key_count = (
            await session.execute(
                select(func.count(ApiKey.key_id)).where(ApiKey.is_revoked.is_(False))
            )
        ).scalar_one()
        if int(key_count) == 0:
            _key, raw_key = await self.create_api_key(
                session,
                label="Default System Key",
                role="admin",
                allowed_media_types=None,
            )
            return raw_key
        return None

    async def complete_first_run_setup(
        self,
        session: AsyncSession,
        *,
        username: str,
        password: str,
    ) -> UserAccount:
        """Atomically create the initial administrator; permanently locks once any admin exists."""
        if await self.has_any_admin(session):
            raise SetupAlreadyCompletedError(
                "Initial administrator setup has already been completed and is permanently locked."
            )
        return await self.create_user(
            session,
            username=username,
            password=password,
            role="admin",
            allowed_media_types=None,
        )

    async def create_user(
        self,
        session: AsyncSession,
        *,
        username: str,
        password: str | None,
        role: Role,
        allowed_media_types: list[MediaType] | None = None,
        auth_source: AuthSource = "local",
        external_subject: str | None = None,
    ) -> UserAccount:
        normalized = username.strip().lower()
        existing = (
            await session.execute(select(UserAccount).where(UserAccount.username == normalized))
        ).scalar_one_or_none()
        if existing is not None:
            raise UserAlreadyExistsError(f"User '{normalized}' already exists")

        now = utcnow()
        pw_hash = self.hash_password(password) if password is not None else None
        user = UserAccount(
            username=normalized,
            auth_source=auth_source,
            external_subject=external_subject,
            password_hash=pw_hash,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        session.add(user)
        await session.flush()

        binding = RoleBinding(
            user_id=user.user_id,
            api_key_id=None,
            role=role,
            allowed_media_types_json=(
                json.dumps(list(allowed_media_types)) if allowed_media_types is not None else None
            ),
            created_at=now,
        )
        session.add(binding)
        await session.commit()
        return user

    async def upsert_oidc_user(
        self,
        session: AsyncSession,
        *,
        external_subject: str,
        username: str,
        role: Role,
        allowed_media_types: list[MediaType] | None,
    ) -> UserAccount:
        user = (
            await session.execute(
                select(UserAccount).where(UserAccount.external_subject == external_subject)
            )
        ).scalar_one_or_none()

        now = utcnow()
        if user is None:
            normalized = username.strip().lower()
            collision = (
                await session.execute(select(UserAccount).where(UserAccount.username == normalized))
            ).scalar_one_or_none()
            if collision is not None:
                normalized = f"{normalized}-{secrets.token_hex(3)}"
            return await self.create_user(
                session,
                username=normalized,
                password=None,
                role=role,
                allowed_media_types=allowed_media_types,
                auth_source="oidc",
                external_subject=external_subject,
            )

        # Update role binding to reflect latest OIDC group mapping
        bindings = (
            (await session.execute(select(RoleBinding).where(RoleBinding.user_id == user.user_id)))
            .scalars()
            .all()
        )
        for b in bindings:
            await session.delete(b)
        session.add(
            RoleBinding(
                user_id=user.user_id,
                api_key_id=None,
                role=role,
                allowed_media_types_json=(
                    json.dumps(list(allowed_media_types))
                    if allowed_media_types is not None
                    else None
                ),
                created_at=now,
            )
        )
        user.updated_at = now
        await session.commit()
        return user

    async def authenticate_local(
        self,
        session: AsyncSession,
        *,
        username: str,
        password: str,
    ) -> Principal | None:
        normalized = username.strip().lower()
        user = (
            await session.execute(
                select(UserAccount).where(
                    UserAccount.username == normalized,
                    UserAccount.auth_source == "local",
                    UserAccount.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if user is None or not user.password_hash:
            return None
        if not self.verify_password(user.password_hash, password):
            return None
        return await self.build_principal_for_user(session, user)

    async def build_principal_for_user(
        self,
        session: AsyncSession,
        user: UserAccount,
    ) -> Principal:
        bindings = (
            (await session.execute(select(RoleBinding).where(RoleBinding.user_id == user.user_id)))
            .scalars()
            .all()
        )
        role, allowed = self._resolve_bindings(bindings)
        return Principal(
            authenticated=True,
            user_id=user.user_id,
            username=user.username,
            auth_source=cast(AuthSource, user.auth_source),
            role=role,
            allowed_media_types=allowed,
        )

    def _resolve_bindings(
        self,
        bindings: Sequence[RoleBinding],
    ) -> tuple[Role, tuple[MediaType, ...]]:
        binding_list = list(bindings)
        if not binding_list:
            return "readonly", ()

        role_priority = {"admin": 3, "curator": 2, "readonly": 1}
        best_role: Role = "readonly"
        allowed: list[MediaType] = []
        all_media = False
        for b in binding_list:
            r = cast(Role, b.role)
            if role_priority.get(r, 0) >= role_priority.get(best_role, 0):
                best_role = r
            if r == "admin" and b.allowed_media_types_json is None:
                all_media = True
            elif b.allowed_media_types_json:
                for m in json.loads(b.allowed_media_types_json):
                    if m in self._config.enabled_media_types_tuple and m not in allowed:
                        allowed.append(cast(MediaType, m))

        if all_media or best_role == "admin":
            return best_role, self._config.enabled_media_types_tuple
        return best_role, tuple(allowed)

    async def create_session(self, session: AsyncSession, user_id: str) -> str:
        raw_token, token_hash = generate_session_token()
        get_secret_registry().register(raw_token)
        now = utcnow()
        expires_at = now + timedelta(hours=self._config.auth_session_ttl_hours)
        session.add(
            AuthSession(
                user_id=user_id,
                token_hash=token_hash,
                expires_at=expires_at,
                created_at=now,
                last_seen_at=now,
            )
        )
        await session.commit()
        return raw_token

    async def authenticate_session_token(
        self,
        session: AsyncSession,
        raw_token: str,
    ) -> Principal | None:
        token_hash = hash_token(raw_token)
        row = (
            await session.execute(select(AuthSession).where(AuthSession.token_hash == token_hash))
        ).scalar_one_or_none()
        if row is None:
            return None
        now = utcnow()
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=now.tzinfo)
        if expires <= now:
            await session.delete(row)
            await session.commit()
            return None
        user = await session.get(UserAccount, row.user_id)
        if user is None or not user.is_active:
            return None
        row.last_seen_at = now
        await session.commit()
        return await self.build_principal_for_user(session, user)

    async def revoke_session_token(self, session: AsyncSession, raw_token: str) -> None:
        token_hash = hash_token(raw_token)
        row = (
            await session.execute(select(AuthSession).where(AuthSession.token_hash == token_hash))
        ).scalar_one_or_none()
        if row is not None:
            await session.delete(row)
            await session.commit()

    async def create_api_key(
        self,
        session: AsyncSession,
        *,
        label: str,
        role: Role = "admin",
        allowed_media_types: list[MediaType] | None = None,
    ) -> tuple[ApiKey, str]:
        raw_key, key_prefix, key_hash = generate_api_key()
        get_secret_registry().register(raw_key)
        now = utcnow()
        key = ApiKey(
            label=label,
            key_prefix=key_prefix,
            key_hash=key_hash,
            is_revoked=False,
            created_at=now,
        )
        session.add(key)
        await session.flush()
        session.add(
            RoleBinding(
                user_id=None,
                api_key_id=key.key_id,
                role=role,
                allowed_media_types_json=(
                    json.dumps(list(allowed_media_types))
                    if allowed_media_types is not None
                    else None
                ),
                created_at=now,
            )
        )
        await session.commit()
        return key, raw_key

    async def rotate_api_key(
        self,
        session: AsyncSession,
        key_id: str,
    ) -> tuple[ApiKey, str] | None:
        key = await session.get(ApiKey, key_id)
        if key is None or key.is_revoked:
            return None
        raw_key, key_prefix, key_hash = generate_api_key()
        get_secret_registry().register(raw_key)
        key.key_prefix = key_prefix
        key.key_hash = key_hash
        key.last_used_at = None
        await session.commit()
        return key, raw_key

    async def revoke_api_key(self, session: AsyncSession, key_id: str) -> bool:
        key = await session.get(ApiKey, key_id)
        if key is None:
            return False
        key.is_revoked = True
        key.revoked_at = utcnow()
        await session.commit()
        return True

    async def authenticate_api_key(
        self,
        session: AsyncSession,
        raw_key: str,
    ) -> Principal | None:
        key_hash = hash_token(raw_key)
        key = (
            await session.execute(
                select(ApiKey).where(ApiKey.key_hash == key_hash, ApiKey.is_revoked.is_(False))
            )
        ).scalar_one_or_none()
        if key is None:
            return None
        bindings = (
            (await session.execute(select(RoleBinding).where(RoleBinding.api_key_id == key.key_id)))
            .scalars()
            .all()
        )
        now = utcnow()
        last_used = key.last_used_at
        if last_used is not None and last_used.tzinfo is None:
            last_used = last_used.replace(tzinfo=UTC)
        if last_used is None or (now - last_used).total_seconds() >= 60.0:
            key.last_used_at = now
            await session.commit()
        role, allowed = self._resolve_bindings(bindings)
        return Principal(
            authenticated=True,
            user_id=None,
            username=f"api-key:{key.label}",
            auth_source="api_key",
            role=role,
            allowed_media_types=allowed,
        )

    async def list_users_with_roles(
        self,
        session: AsyncSession,
    ) -> list[tuple[UserAccount, Role, tuple[MediaType, ...]]]:
        users = (
            (await session.execute(select(UserAccount).order_by(UserAccount.created_at.asc())))
            .scalars()
            .all()
        )
        result: list[tuple[UserAccount, Role, tuple[MediaType, ...]]] = []
        for u in users:
            bindings = (
                (await session.execute(select(RoleBinding).where(RoleBinding.user_id == u.user_id)))
                .scalars()
                .all()
            )
            role, allowed = self._resolve_bindings(bindings)
            result.append((u, role, allowed))
        return result

    async def list_api_keys_with_roles(
        self,
        session: AsyncSession,
    ) -> list[tuple[ApiKey, Role, tuple[MediaType, ...]]]:
        keys = (
            (await session.execute(select(ApiKey).order_by(ApiKey.created_at.asc())))
            .scalars()
            .all()
        )
        result: list[tuple[ApiKey, Role, tuple[MediaType, ...]]] = []
        for k in keys:
            bindings = (
                (
                    await session.execute(
                        select(RoleBinding).where(RoleBinding.api_key_id == k.key_id)
                    )
                )
                .scalars()
                .all()
            )
            role, allowed = self._resolve_bindings(bindings)
            result.append((k, role, allowed))
        return result
