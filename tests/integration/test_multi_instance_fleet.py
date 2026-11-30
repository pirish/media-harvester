from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.config import VALID_MEDIA_TYPES, MediaType


@pytest.mark.integration
async def test_five_concurrent_dedicated_instances_sqlite_wal_zero_interference(
    tmp_path: Path,
) -> None:
    """SC-002: Five dedicated instances run concurrently with zero lock errors."""
    apps = []
    lifespans = []
    clients: dict[MediaType, httpx.AsyncClient] = {}

    try:
        for mt in VALID_MEDIA_TYPES:
            cfg = make_config(
                tmp_path,
                enabled_media_types=(mt,),
                instance_id=f"{mt}-prod",
                instance_name=f"{mt.title()} Instance",
                auth_mode="none",
            )
            app = create_app(cfg)
            cm = app.router.lifespan_context(app)
            await cm.__aenter__()
            client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url=f"http://{mt}.local",
            )
            await client.__aenter__()
            apps.append(app)
            lifespans.append(cm)
            clients[mt] = client

        async def exercise_instance(mt: MediaType) -> None:
            client = clients[mt]
            st = await client.get("/api/v1/system/status")
            assert st.status_code == 200
            assert st.json()["instance_id"] == f"{mt}-prod"
            assert st.json()["enabled_media_types"] == [mt]
            assert st.headers["X-Harvester-Instance-Id"] == f"{mt}-prod"

            # Perform concurrent settings writes
            for idx in range(5):
                put = await client.put(
                    f"/api/v1/settings/media:{mt}",
                    json=[
                        {"key": "root_folder", "value": f"/mnt/{mt}/lib-{idx}"},
                        {"key": "client_category", "value": f"cat-{mt}"},
                    ],
                )
                assert put.status_code == 200

            # Verify other media domains are 404 on this dedicated instance
            for other in VALID_MEDIA_TYPES:
                if other != mt:
                    assert (await client.get(f"/api/v1/{other}/status")).status_code == 404

        await asyncio.gather(*(exercise_instance(mt) for mt in VALID_MEDIA_TYPES))

        # Final isolation verification across all 5 instances
        for mt in VALID_MEDIA_TYPES:
            rows = (await clients[mt].get(f"/api/v1/settings/media:{mt}")).json()
            by_key = {r["key"]: r["value"] for r in rows}
            assert by_key["root_folder"] == f"/mnt/{mt}/lib-4"
            assert by_key["client_category"] == f"cat-{mt}"
    finally:
        for client in clients.values():
            await client.__aexit__(None, None, None)
        for cm in reversed(lifespans):
            await cm.__aexit__(None, None, None)


@pytest.mark.integration
@pytest.mark.postgres
async def test_concurrent_dedicated_instances_postgres_schema_isolation(
    tmp_path: Path,
    postgres_url: str,
) -> None:
    """Verify two instances sharing one PostgreSQL DB remain isolated via distinct db_schema."""
    pairs: list[tuple[MediaType, str]] = [
        ("movies", "mh_test_movies_schema"),
        ("audiobooks", "mh_test_audiobooks_schema"),
    ]
    cms = []
    clients: dict[MediaType, httpx.AsyncClient] = {}
    try:
        for mt, schema in pairs:
            cfg = make_config(
                tmp_path,
                enabled_media_types=(mt,),
                instance_id=f"{mt}-pg",
                database_url=postgres_url,
                db_schema=schema,
                auth_mode="none",
            )
            app = create_app(cfg)
            cm = app.router.lifespan_context(app)
            await cm.__aenter__()
            client = httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://testserver"
            )
            await client.__aenter__()
            cms.append(cm)
            clients[mt] = client

        await asyncio.gather(
            clients["movies"].put(
                "/api/v1/settings/media:movies",
                json=[{"key": "root_folder", "value": "/pg/movies"}],
            ),
            clients["audiobooks"].put(
                "/api/v1/settings/media:audiobooks",
                json=[{"key": "root_folder", "value": "/pg/audiobooks"}],
            ),
        )

        m_rows = (await clients["movies"].get("/api/v1/settings/media:movies")).json()
        a_rows = (await clients["audiobooks"].get("/api/v1/settings/media:audiobooks")).json()
        assert {r["key"]: r["value"] for r in m_rows}["root_folder"] == "/pg/movies"
        assert {r["key"]: r["value"] for r in a_rows}["root_folder"] == "/pg/audiobooks"
    finally:
        for client in clients.values():
            await client.__aexit__(None, None, None)
        for cm in reversed(cms):
            await cm.__aexit__(None, None, None)
