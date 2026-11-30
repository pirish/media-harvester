from __future__ import annotations

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from media_harvester.core.config import InstanceConfig

_SAFE_SCHEMA_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def _configure_sqlite_connection(dbapi_conn: Any, _connection_record: Any) -> None:
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=15000")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


class DatabaseManager:
    """Manages SQLAlchemy 2.x async engine and sessions for SQLite WAL & PostgreSQL."""

    def __init__(self, config: InstanceConfig) -> None:
        self._config = config
        self._dialect = config.database_dialect
        self._db_schema = config.effective_db_schema

        if self._dialect == "sqlite":
            config.data_dir.mkdir(parents=True, exist_ok=True)

        engine_kwargs: dict[str, Any] = {
            "future": True,
            "pool_pre_ping": True,
        }
        if self._dialect == "sqlite":
            engine_kwargs["connect_args"] = {"timeout": 15.0}
        elif self._db_schema is not None:
            if not _SAFE_SCHEMA_RE.match(self._db_schema):
                raise ValueError(f"Invalid PostgreSQL schema identifier: {self._db_schema}")
            engine_kwargs["execution_options"] = {"schema_translate_map": {None: self._db_schema}}

        self.engine: AsyncEngine = create_async_engine(
            config.effective_database_url,
            **engine_kwargs,
        )

        if self._dialect == "sqlite":
            event.listen(self.engine.sync_engine, "connect", _configure_sqlite_connection)

        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            bind=self.engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    @property
    def dialect(self) -> str:
        return self._dialect

    @property
    def db_schema(self) -> str | None:
        return self._db_schema

    async def ensure_schema(self) -> None:
        """Create PostgreSQL schema if schema isolation is configured."""
        if self._dialect == "postgresql" and self._db_schema is not None:
            async with self.engine.begin() as conn:
                await conn.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{self._db_schema}"'))

    async def ping(self) -> bool:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        async with self.session_factory() as db_session:
            yield db_session

    async def dispose(self) -> None:
        await self.engine.dispose()
