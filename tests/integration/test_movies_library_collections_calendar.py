"""Integration tests for Library Import, Collections, Wanted, Calendar .ics, Bulk Edit & Rename."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from tests.conftest import make_config

from media_harvester.core.app import create_app
from media_harvester.core.logging import get_log_file_path
from media_harvester.media.movies.db_models import Movie


def _path_exists(path: str | Path) -> bool:
    return Path(path).exists()

_MOVIES_CATALOG: dict[int, dict[str, object]] = {
    27205: {
        "id": 27205,
        "imdb_id": "tt1375666",
        "title": "Inception",
        "year": 2010,
        "release_date": "2010-07-16",
    },
    603: {
        "id": 603,
        "imdb_id": "tt0133093",
        "title": "The Matrix",
        "year": 1999,
        "release_date": "1999-03-30",
        "belongs_to_collection": {"id": 2344, "name": "The Matrix Collection"},
    },
    604: {
        "id": 604,
        "imdb_id": "tt0234215",
        "title": "The Matrix Reloaded",
        "year": 2003,
        "release_date": "2003-05-15",
        "belongs_to_collection": {"id": 2344, "name": "The Matrix Collection"},
    },
    605: {
        "id": 605,
        "imdb_id": "tt0242653",
        "title": "The Matrix Revolutions",
        "year": 2003,
        "release_date": "2003-11-05",
        "belongs_to_collection": {"id": 2344, "name": "The Matrix Collection"},
    },
    157336: {
        "id": 157336,
        "imdb_id": "tt0816692",
        "title": "Interstellar",
        "year": 2014,
        "release_date": "2014-11-07",
    },
    438631: {
        "id": 438631,
        "imdb_id": "tt1160419",
        "title": "Dune",
        "year": 2021,
        "release_date": "2021-10-22",
    },
    155: {
        "id": 155,
        "imdb_id": "tt0468569",
        "title": "The Dark Knight",
        "year": 2008,
        "release_date": "2008-07-18",
    },
}


def _mock_tmdb_transport() -> httpx.MockTransport:
    def _handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/configuration"):
            return httpx.Response(200, json={"images": {}})
        if path.endswith("/search/movie"):
            q = (request.url.params.get("query") or "").lower()
            matches = [
                {
                    "id": m["id"],
                    "title": m["title"],
                    "original_title": m["title"],
                    "release_date": m["release_date"],
                    "overview": f"Overview for {m['title']}",
                }
                for m in _MOVIES_CATALOG.values()
                if q in str(m["title"]).lower()
            ]
            return httpx.Response(200, json={"results": matches})
        if "/movie/" in path:
            tid_str = path.rsplit("/movie/", 1)[-1]
            if tid_str.isdigit() and int(tid_str) in _MOVIES_CATALOG:
                m = dict(_MOVIES_CATALOG[int(tid_str)])
                m.setdefault("original_title", m["title"])
                m.setdefault("status", "Released")
                m.setdefault("runtime", 130)
                return httpx.Response(200, json=m)
            return httpx.Response(404)
        if path.endswith("/collection/2344"):
            return httpx.Response(
                200,
                json={
                    "id": 2344,
                    "name": "The Matrix Collection",
                    "overview": "Sci-fi trilogy.",
                    "parts": [
                        {"id": 603, "title": "The Matrix", "release_date": "1999-03-30"},
                        {"id": 604, "title": "The Matrix Reloaded", "release_date": "2003-05-15"},
                        {
                            "id": 605,
                            "title": "The Matrix Revolutions",
                            "release_date": "2003-11-05",
                        },
                    ],
                },
            )
        return httpx.Response(404)

    return httpx.MockTransport(_handler)


@pytest.mark.integration
async def test_library_import_scanner_collections_rename_and_safe_delete(tmp_path: Path) -> None:
    """SC-004 + US3: 2-step read-only Library Import, Collections, Organize/Rename & Safe Delete."""
    root1 = tmp_path / "movies_hd"
    root2 = tmp_path / "movies_4k"
    root1.mkdir()
    root2.mkdir()

    # 5 sample existing movies + Featurettes extra + sample clip
    existing_samples = [
        ("Inception (2010)", "Inception.2010.1080p.BluRay.x264-GRP.mkv"),
        ("The Matrix (1999)", "The.Matrix.1999.720p.WEB-DL.x264-GRP.mkv"),
        ("Interstellar (2014)", "Interstellar.2014.1080p.BluRay.x264-GRP.mkv"),
        ("Dune (2021)", "Dune.2021.2160p.WEB-DL.x265-FLUX.mkv"),
        ("The Dark Knight (2008)", "The.Dark.Knight.2008.1080p.BluRay.x264-GRP.mkv"),
    ]
    created_paths: list[Path] = []
    for folder, fname in existing_samples:
        d = root1 / folder
        d.mkdir()
        f = d / fname
        f.write_bytes(b"V" * 1024)
        created_paths.append(f)
    # Add extras that MUST be ignored
    feat = root1 / "Inception (2010)" / "Featurettes"
    feat.mkdir()
    (feat / "behind_the_scenes.mkv").write_bytes(b"X" * 512)
    (root1 / "Inception (2010)" / "Inception.2010-sample.mkv").write_bytes(b"S" * 512)

    cfg = make_config(tmp_path, enabled_media_types=("movies",), auth_mode="none")
    app = create_app(cfg)
    app.state.plugin_http_transport = _mock_tmdb_transport()

    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "core.metadata.tmdb",
                "display_name": "TMDB",
                "enabled": True,
                "media_types": ["movies"],
                "settings": {"api_key": "tmdb-test-key"},
            },
        )
        rf1 = (
            await client.post(
                "/api/v1/movies/root-folders",
                json={"path": str(root1), "label": "HD", "is_default": True},
            )
        ).json()
        rf2 = (
            await client.post(
                "/api/v1/movies/root-folders",
                json={"path": str(root2), "label": "4K"},
            )
        ).json()
        assert rf1["accessible"] is True and rf1["free_space_bytes"] > 0

        # Step 1: Read-only Library Import Scan
        scan = (
            await client.post(
                "/api/v1/movies/library-import/scan",
                json={"root_folder_id": rf1["root_folder_id"]},
            )
        ).json()
        assert len(scan["candidates"]) == 5
        assert scan["ignored_count"] == 2  # Featurettes + sample ignored
        matched_count = sum(1 for c in scan["candidates"] if c["matched_tmdb_id"] is not None)
        assert matched_count == 5  # 100% >= 95% (SC-004)
        # Zero DB rows written during Step 1 scan
        assert (await client.get("/api/v1/movies/library")).json() == []

        # Step 2: Commit selected matches -> zero files moved on disk
        commit = (
            await client.post(
                "/api/v1/movies/library-import/commit",
                json={
                    "root_folder_id": rf1["root_folder_id"],
                    "monitored": True,
                    "minimum_availability": "released",
                    "items": [
                        {"file_path": c["file_path"], "tmdb_id": c["matched_tmdb_id"]}
                        for c in scan["candidates"]
                    ],
                },
            )
        ).json()
        assert commit["imported_count"] == 5
        for p in created_paths:
            assert p.exists()  # Untouched on disk until Organize/Rename

        # Root folder in use -> 409 Conflict on delete
        assert (
            await client.delete(f"/api/v1/movies/root-folders/{rf1['root_folder_id']}")
        ).status_code == 409
        # Unused root folder deletes cleanly -> 204
        assert (
            await client.delete(f"/api/v1/movies/root-folders/{rf2['root_folder_id']}")
        ).status_code == 204

        # Wanted -> Cutoff Unmet detects The Matrix (720p WEB-DL < Bluray-1080p cutoff)
        cutoff = (await client.get("/api/v1/movies/wanted/cutoff-unmet")).json()
        assert any(m["tmdb_id"] == 603 for m in cutoff)
        matrix_id = next(m["movie_id"] for m in cutoff if m["tmdb_id"] == 603)

        # Collections: The Matrix Collection has 1 owned (603) + 2 missing (604, 605)
        cols = (await client.get("/api/v1/movies/collections")).json()
        assert len(cols) == 1
        col_id = cols[0]["collection_id"]
        assert cols[0]["owned_count"] == 1 and cols[0]["missing_count"] == 2

        # Add missing movies, delete 605 WITH exclusion, verify re-running skips excluded
        added_col = (await client.post(f"/api/v1/movies/collections/{col_id}/add-missing")).json()
        assert added_col["added_count"] == 2
        lib_all = (await client.get("/api/v1/movies/library")).json()
        rev_id = next(m["movie_id"] for m in lib_all if m["tmdb_id"] == 605)
        del_r = await client.delete(
            f"/api/v1/movies/library/{rev_id}?delete_files=false&add_import_exclusion=true"
        )
        assert del_r.status_code == 204
        assert len((await client.get("/api/v1/movies/exclusions")).json()) == 1
        re_add = (await client.post(f"/api/v1/movies/collections/{col_id}/add-missing")).json()
        assert re_add["added_count"] == 0 and re_add["skipped_excluded_count"] == 1

        # Single-movie Organize/Rename preview & apply
        ren_prev = (await client.post(f"/api/v1/movies/library/{matrix_id}/rename/preview")).json()
        assert len(ren_prev) == 1 and ren_prev[0]["will_change"] is True
        ren_apply = (await client.post(f"/api/v1/movies/library/{matrix_id}/rename")).json()
        assert ren_apply["renamed_count"] == 1
        matrix_detail = (await client.get(f"/api/v1/movies/library/{matrix_id}")).json()
        assert _path_exists(matrix_detail["movie_file"]["absolute_path"])

        # Domain-wide Feature 005 /library/rename also keeps MovieFile synchronized (C1)
        await client.put(
            "/api/v1/movies/naming",
            json={
                "rename_enabled": True,
                "replace_illegal_characters": True,
                "colon_replacement": "space_dash",
                "folder_format": "{Movie Title} ({Release Year})",
                "file_format": "{Movie Title} ({Release Year}) [{Quality Full}]",
            },
        )
        bulk_prev = (await client.post("/api/v1/movies/library/rename/preview")).json()
        changed_ids = [item["file_id"] for item in bulk_prev if item["will_change"]]
        assert changed_ids
        bulk_ren = (
            await client.post("/api/v1/movies/library/rename", json={"file_ids": changed_ids})
        ).json()
        assert bulk_ren["renamed_count"] >= 1
        matrix_after_bulk = (await client.get(f"/api/v1/movies/library/{matrix_id}")).json()
        assert _path_exists(matrix_after_bulk["movie_file"]["absolute_path"])

        # Safe Delete default (delete_files=false) leaves video file untouched on disk
        file_before_del = str(matrix_after_bulk["movie_file"]["absolute_path"])
        assert (await client.delete(f"/api/v1/movies/library/{matrix_id}")).status_code == 204
        assert _path_exists(file_before_del)


@pytest.mark.integration
async def test_calendar_ics_apikey_redaction_and_bulk_edit_100_movies_under_2s(
    tmp_path: Path,
) -> None:
    """SC-005 + Q3: Calendar .ics query auth + log redaction & Bulk Edit of 100 movies < 2s."""
    cfg = make_config(
        tmp_path,
        enabled_media_types=("movies",),
        auth_mode="forms",
        admin_username="admin",
        admin_password="admin-password-123",
    )
    app = create_app(cfg)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
    ):
        await client.post(
            "/api/v1/auth/login",
            json={"username": "admin", "password": "admin-password-123"},
        )
        # Create API key for .ics calendar subscription
        key_r = await client.post("/api/v1/auth/api-keys", json={"label": "calendar-sub"})
        assert key_r.status_code == 201
        api_key = key_r.json()["raw_key"]

        profs = (await client.get("/api/v1/movies/quality-profiles")).json()
        p1_id = profs[0]["profile_id"]
        p2_id = profs[1]["profile_id"]

        # Seed 100 movies directly for SC-005 performance + calendar milestones
        today = datetime.now(tz=UTC).date()
        now = datetime.now(tz=UTC)
        movie_ids: list[str] = []
        async with app.state.db.session() as session:
            for idx in range(1, 101):
                m = Movie(
                    tmdb_id=50000 + idx,
                    title=f"Bulk Film {idx:03d}",
                    sort_title=f"bulk film {idx:03d}",
                    year=2026,
                    status="announced",
                    minimum_availability="released",
                    monitored=True,
                    quality_profile_id=p1_id,
                    in_cinemas_at=today + timedelta(days=idx % 20) if idx <= 5 else None,
                    digital_release_at=today + timedelta(days=10 + idx) if idx <= 5 else None,
                    added_at=now,
                    updated_at=now,
                )
                session.add(m)
                await session.flush()
                movie_ids.append(m.movie_id)
            await session.commit()

        # SC-005: Bulk edit 100 movies atomically in < 2 seconds
        t0 = time.perf_counter()
        bulk_r = await client.post(
            "/api/v1/movies/library/bulk-edit",
            json={
                "movie_ids": movie_ids,
                "quality_profile_id": p2_id,
                "minimum_availability": "in_cinemas",
                "tags": ["batch-4k"],
                "tag_mode": "add",
            },
        )
        elapsed = time.perf_counter() - t0
        assert bulk_r.status_code == 200
        assert bulk_r.json()["affected_count"] == 100
        assert elapsed < 2.0, f"Bulk edit of 100 movies took {elapsed:.2f}s (> 2.0s)"

        # Calendar JSON + unauthenticated rejection + ?apikey= query auth on .ics (Q3)
        end_iso = (today + timedelta(days=60)).isoformat()
        cal_json = (
            await client.get(f"/api/v1/movies/calendar?start={today.isoformat()}&end={end_iso}")
        ).json()
        assert len(cal_json) >= 10

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anon:
            assert (await anon.get("/api/v1/movies/calendar.ics")).status_code == 401
            ics_r = await anon.get(f"/api/v1/movies/calendar.ics?apikey={api_key}&future_days=60")
            assert ics_r.status_code == 200
            assert "text/calendar" in ics_r.headers["content-type"]
            assert "BEGIN:VCALENDAR" in ics_r.text
            assert "BEGIN:VEVENT" in ics_r.text
            assert "Bulk Film 001" in ics_r.text

        # Verify raw API key NEVER leaked into harvester.log
        log_path = get_log_file_path(cfg.data_dir)
        assert log_path.exists()
        log_text = log_path.read_text(encoding="utf-8")
        assert api_key not in log_text
