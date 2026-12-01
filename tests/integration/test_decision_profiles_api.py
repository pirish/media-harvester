"""Integration tests for Quality/Release Profiles, Decision Engine API & RBAC (T015, T020)."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select

from media_harvester.core.db.models import QualityDefinition, QualityProfile

AppFactory = Callable[..., Coroutine[Any, Any, tuple[FastAPI, httpx.AsyncClient]]]


@pytest.mark.asyncio
async def test_per_media_starter_seeding_profile_crud_and_decision_evaluation(
    app_factory: AppFactory,
) -> None:
    app, client = await app_factory(
        enabled_media_types=("movies", "audiobooks"),
        instance_id="dec-api",
        plugins_local_enabled=False,
    )

    # 1. Verify startup seeded ONLY enabled domains (Principle III / FR-002)
    async with app.state.db.session() as session:
        seeded_defs = (await session.execute(select(QualityDefinition.media_type))).scalars().all()
        seeded_profs = (await session.execute(select(QualityProfile.media_type))).scalars().all()
    assert set(seeded_defs) == {"movies", "audiobooks"}
    assert set(seeded_profs) == {"movies", "audiobooks"}

    # 2. Disabled domain returns 404 on every Feature 005 endpoint
    for method, url in [
        ("GET", "/api/v1/tv/quality-definitions"),
        ("GET", "/api/v1/tv/quality-profiles"),
        ("POST", "/api/v1/tv/decisions/evaluate"),
        ("GET", "/api/v1/tv/naming"),
        ("GET", "/api/v1/tv/import-settings"),
        ("GET", "/api/v1/tv/history"),
    ]:
        r = await client.request(method, url)
        assert r.status_code == 404, f"Expected 404 on {method} {url}"

    # 3. Isolated Quality Definitions for movies (mb_per_minute) vs audiobooks
    m_defs = (await client.get("/api/v1/movies/quality-definitions")).json()
    a_defs = (await client.get("/api/v1/audiobooks/quality-definitions")).json()
    assert any(
        d["quality_id"] == "bluray_1080p" and d["sizing_mode"] == "mb_per_minute" for d in m_defs
    )
    assert any(d["quality_id"] == "m4b_hq" for d in a_defs)
    assert not any(d["quality_id"] == "m4b_hq" for d in m_defs)

    # Update size bounds on a Quality Definition
    upd_def = await client.put(
        "/api/v1/movies/quality-definitions/bluray_1080p",
        json={"min_size": 20.0, "preferred_size": 100.0, "max_size": 240.0},
    )
    assert upd_def.status_code == 200
    assert upd_def.json()["max_size"] == 240.0

    # 4. Create Custom Format (HDR) & reject invalid regex with 422
    bad_cf = await client.post(
        "/api/v1/movies/custom-formats",
        json={
            "name": "Broken",
            "conditions": [
                {"name": "Bad", "condition_type": "release_title", "pattern": "[unclosed"}
            ],
        },
    )
    assert bad_cf.status_code == 422

    hdr_cf = (
        await client.post(
            "/api/v1/movies/custom-formats",
            json={
                "name": "HDR",
                "include_when_renaming": True,
                "conditions": [
                    {
                        "name": "HDR10",
                        "condition_type": "release_title",
                        "pattern": r"\bHDR10\b",
                        "required": False,
                    }
                ],
            },
        )
    )
    assert hdr_cf.status_code == 201
    hdr_id = hdr_cf.json()["format_id"]

    # Create Release Profile blocking KORSUB
    rp = await client.post(
        "/api/v1/movies/release-profiles",
        json={
            "name": "Block KORSUB",
            "must_not_contain": ["KORSUB"],
            "preferred": [{"term": "NTb", "score": 20}],
        },
    )
    assert rp.status_code == 201

    # Attach HDR Custom Format score (+100) to Movies default Quality Profile
    profs = (await client.get("/api/v1/movies/quality-profiles")).json()
    default_prof = profs[0]
    upd_prof = await client.put(
        f"/api/v1/movies/quality-profiles/{default_prof['profile_id']}",
        json={
            "name": default_prof["name"],
            "is_default": True,
            "upgrade_allowed": True,
            "cutoff_quality_id": default_prof["cutoff_quality_id"],
            "min_custom_format_score": 0,
            "upgrade_until_custom_format_score": 0,
            "min_upgrade_format_score": 1,
            "preferred_protocol": "usenet",
            "items": default_prof["items"],
            "format_scores": {hdr_id: 100},
        },
    )
    assert upd_prof.status_code == 200

    # 5. Evaluate candidate batch via POST /api/v1/movies/decisions/evaluate
    eval_r = await client.post(
        "/api/v1/movies/decisions/evaluate",
        json={
            "expected_title": "The Matrix",
            "expected_year": 1999,
            "candidates": [
                {
                    "indexer_id": "idx-1",
                    "guid": "g-korsub",
                    "title": "The.Matrix.1999.1080p.WEBDL.KORSUB-GRP",
                    "protocol": "usenet",
                    "size_bytes": 6_000_000_000,
                },
                {
                    "indexer_id": "idx-1",
                    "guid": "g-hdr",
                    "title": "The.Matrix.1999.1080p.BluRay.HDR10-NTb",
                    "protocol": "usenet",
                    "size_bytes": 12_000_000_000,
                },
            ],
        },
    )
    assert eval_r.status_code == 200
    body = eval_r.json()
    assert body["approved_count"] == 1
    assert body["rejected_count"] == 1
    assert body["results"][0]["candidate"]["guid"] == "g-hdr"
    assert body["results"][0]["decision"]["total_score"] == 120
    assert body["results"][1]["decision"]["approved"] is False


@pytest.mark.asyncio
async def test_rbac_on_profiles_and_import_settings_q5(app_factory: AppFactory) -> None:
    app, admin_client = await app_factory(
        enabled_media_types=("movies",),
        instance_id="dec-rbac",
        auth_mode="forms",
        auth_rbac_enabled=True,
        plugins_local_enabled=False,
    )

    assert (
        await admin_client.post(
            "/api/v1/auth/setup",
            json={"username": "admin", "password": "AdminPassword123!"},
        )
    ).status_code == 201

    assert (
        await admin_client.post(
            "/api/v1/auth/users",
            json={
                "username": "curator1",
                "password": "CuratorPassword123!",
                "role": "curator",
                "allowed_media_types": ["movies"],
            },
        )
    ).status_code == 201

    assert (
        await admin_client.post(
            "/api/v1/auth/users",
            json={
                "username": "viewer1",
                "password": "ViewerPassword123!",
                "role": "readonly",
                "allowed_media_types": ["movies"],
            },
        )
    ).status_code == 201

    # Curator can write Custom Formats & Naming, read Import Settings, NOT write Import Settings
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as curator:
        assert (
            await curator.post(
                "/api/v1/auth/login",
                json={"username": "curator1", "password": "CuratorPassword123!"},
            )
        ).status_code == 200

        assert (await curator.get("/api/v1/movies/import-settings")).status_code == 200
        assert (
            await curator.put(
                "/api/v1/movies/import-settings",
                json={"recycle_bin_path": "/tmp/hack"},
            )
        ).status_code == 403

        assert (
            await curator.post(
                "/api/v1/movies/release-profiles",
                json={"name": "Curator Rule", "must_not_contain": ["CAM"]},
            )
        ).status_code == 201

    # Readonly user can GET profiles & POST /naming/preview, gets 403 on write endpoints
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as viewer:
        assert (
            await viewer.post(
                "/api/v1/auth/login",
                json={"username": "viewer1", "password": "ViewerPassword123!"},
            )
        ).status_code == 200

        assert (await viewer.get("/api/v1/movies/quality-profiles")).status_code == 200
        assert (
            await viewer.post("/api/v1/movies/naming/preview", json={"title": "Dune", "year": 2021})
        ).status_code == 200
        assert (
            await viewer.post(
                "/api/v1/movies/release-profiles",
                json={"name": "Nope", "must_not_contain": ["CAM"]},
            )
        ).status_code == 403
