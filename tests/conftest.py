from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from media_harvester.core.app import create_app
from media_harvester.core.config import AuthMode, InstanceConfig, MediaType


def make_config(
    tmp_path: Path,
    *,
    enabled_media_types: tuple[MediaType, ...] = ("movies",),
    instance_id: str = "test-instance",
    instance_name: str = "Test Harvester",
    auth_mode: AuthMode = "none",
    auth_rbac_enabled: bool = False,
    **overrides: Any,
) -> InstanceConfig:
    data_dir = Path(overrides.pop("data_dir", tmp_path / instance_id))
    data_dir.mkdir(parents=True, exist_ok=True)
    db_url = overrides.pop("database_url", f"sqlite+aiosqlite:///{data_dir / 'harvester.db'}")
    return InstanceConfig(
        instance_id=instance_id,
        instance_name=instance_name,
        enabled_media_types=enabled_media_types,
        data_dir=data_dir,
        database_url=db_url,
        auth_mode=auth_mode,
        auth_rbac_enabled=auth_rbac_enabled,
        **overrides,
    )


@pytest.fixture
def postgres_url() -> str:
    url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not set; skipping PostgreSQL test")
    return url


@pytest.fixture
async def app_factory(
    tmp_path: Path,
) -> AsyncIterator[Callable[..., Coroutine[Any, Any, tuple[FastAPI, httpx.AsyncClient]]]]:
    """Build an app lifespan + AsyncClient and tear down cleanly in the same event loop."""
    active_contexts: list[tuple[httpx.AsyncClient, Any]] = []

    async def _create(
        *,
        enabled_media_types: tuple[MediaType, ...] = ("movies",),
        instance_id: str = "test-instance",
        auth_mode: AuthMode = "none",
        **overrides: Any,
    ) -> tuple[FastAPI, httpx.AsyncClient]:
        cfg = make_config(
            tmp_path,
            enabled_media_types=enabled_media_types,
            instance_id=instance_id,
            auth_mode=auth_mode,
            **overrides,
        )
        app = create_app(cfg)
        lifespan_cm = app.router.lifespan_context(app)
        await lifespan_cm.__aenter__()
        transport = httpx.ASGITransport(app=app)
        client = httpx.AsyncClient(transport=transport, base_url="http://testserver")
        await client.__aenter__()
        active_contexts.append((client, lifespan_cm))
        return app, client

    try:
        yield _create
    finally:
        while active_contexts:
            client, lifespan_cm = active_contexts.pop()
            await client.__aexit__(None, None, None)
            await lifespan_cm.__aexit__(None, None, None)
