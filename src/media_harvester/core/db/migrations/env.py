from __future__ import annotations

import asyncio
import re
from typing import Any

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from media_harvester.core.db import models as _models  # noqa: F401
from media_harvester.core.db.base import Base

target_metadata = Base.metadata
_SAFE_SCHEMA_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,62}$")


def _configure_and_run(connection: Connection) -> None:
    alembic_cfg = context.config
    db_schema = alembic_cfg.attributes.get("db_schema")
    kwargs: dict[str, Any] = {
        "connection": connection,
        "target_metadata": target_metadata,
        "compare_type": True,
    }
    if db_schema:
        if not _SAFE_SCHEMA_RE.match(str(db_schema)):
            raise ValueError(f"Invalid PostgreSQL schema identifier: {db_schema}")
        kwargs["version_table_schema"] = db_schema
        kwargs["include_schemas"] = True
        connection = connection.execution_options(schema_translate_map={None: db_schema})
        kwargs["connection"] = connection

    context.configure(**kwargs)
    with context.begin_transaction():
        if db_schema and connection.dialect.name == "postgresql":
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{db_schema}"')
        context.run_migrations()


async def _run_async_migrations() -> None:
    alembic_cfg = context.config
    existing_connection: Connection | None = alembic_cfg.attributes.get("connection")
    if existing_connection is not None:
        _configure_and_run(existing_connection)
        return

    existing_engine: AsyncEngine | None = alembic_cfg.attributes.get("engine")
    if existing_engine is not None:
        async with existing_engine.begin() as conn:
            await conn.run_sync(_configure_and_run)
        return

    url = alembic_cfg.get_main_option("sqlalchemy.url")
    if not url:
        raise RuntimeError("sqlalchemy.url must be configured for Alembic migrations")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(_configure_and_run)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    url = context.config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    existing_conn = context.config.attributes.get("connection")
    if existing_conn is not None:
        _configure_and_run(existing_conn)
    else:
        asyncio.run(_run_async_migrations())
