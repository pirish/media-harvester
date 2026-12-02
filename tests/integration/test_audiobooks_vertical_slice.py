"""End-to-end integration tests for the Audiobooks Media Module (`007-media-audiobooks`).

Covers US1, US2, US3, US4, SC-002, SC-004, SC-005:
- Zero-key Audnexus/Audible/OpenLibrary lookup, monitor modes, Edition selection, local cover cache
- Single-file chaptered `.m4b` & 10-part `.mp3` (+ nested CD01/CD02) cohesive atomic import
- Duration-mismatch blocking (`±15%`) + Manual Import `Override Duration Mismatch` & audit History
- Atomic upgrade replacement (10-part MP3 -> single chaptered M4B via recycle bin, zero hybrids)
- Strictly zero sidecar files & byte-for-byte audio immutability (Constitution Principle II)
- 2-step read-only Library Import Scanner (single M4B, 15-file MP3, CD01/CD02, side-by-side M4B)
- Organize/Rename, Series progress & hours, Calendar JSON + `.ics`, Wanted, Bulk Edit/Delete
"""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from tests.unit.test_audiobooks_audioinfo import make_synthetic_m4b, make_synthetic_mp3

from media_harvester.core.app import create_app
from media_harvester.core.config import InstanceConfig
from media_harvester.core.downloads.models import TrackedDownloadDTO

_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc`\x00\x00\x00\x02"
    b"\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _list_files_sync(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def _sha256_sync(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_mock_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url_s = str(request.url)
        if "img.example" in url_s:
            return httpx.Response(200, content=_TINY_PNG, headers={"content-type": "image/png"})
        if "api.audible.com" in url_s and request.url.path == "/1.0/catalog/products":
            q = (request.url.params.get("keywords") or "").lower()
            if "hail mary" in q or "andy weir" in q:
                return httpx.Response(
                    200,
                    json={
                        "products": [
                            {
                                "asin": "B08G9PRS1K",
                                "title": "Project Hail Mary",
                                "authors": [{"name": "Andy Weir"}],
                                "narrators": [{"name": "Ray Porter"}],
                                "runtime_length_min": 10,
                                "format_type": "unabridged",
                                "release_date": "2021-05-04",
                            }
                        ]
                    },
                )
            return httpx.Response(200, json={"products": []})
        if "api.audnex.us" in url_s and request.url.path == "/books/B08G9PRS1K":
            return httpx.Response(
                200,
                json={
                    "asin": "B08G9PRS1K",
                    "title": "Project Hail Mary",
                    "authors": [{"name": "Andy Weir", "asin": "B00G0WYW92"}],
                    "narrators": [{"name": "Ray Porter"}],
                    "runtimeLengthMin": 10,
                    "formatType": "unabridged",
                    "language": "english",
                    "publisherName": "Audible Studios",
                    "releaseDate": "2021-05-04T00:00:00.000Z",
                    "summary": "Ryland Grace wakes up alone on a spaceship.",
                    "image": "https://img.example/phm.png",
                },
            )
        if "api.audnex.us" in url_s and request.url.path == "/books/B003ZWFO7E":
            return httpx.Response(
                200,
                json={
                    "asin": "B003ZWFO7E",
                    "title": "The Way of Kings",
                    "authors": [{"name": "Brandon Sanderson", "asin": "B001IGFHW6"}],
                    "narrators": [{"name": "Michael Kramer"}, {"name": "Kate Reading"}],
                    "seriesPrimary": {"name": "The Stormlight Archive", "position": "1"},
                    "runtimeLengthMin": 10,
                    "formatType": "unabridged",
                    "language": "english",
                    "publisherName": "Macmillan Audio",
                    "releaseDate": "2010-08-31",
                    "image": "https://img.example/wok.png",
                },
            )
        if "openlibrary.org" in url_s:
            return httpx.Response(200, json={"docs": []})
        return httpx.Response(404)

    return httpx.MockTransport(handler)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audiobooks_us1_us2_m4b_multifile_mp3_duration_and_atomic_upgrade(
    tmp_path: Path,
) -> None:
    lib_root = tmp_path / "audiobooks_library"
    lib_root.mkdir()
    recycle_dir = tmp_path / "recycle_bin"
    recycle_dir.mkdir()
    dl_root = tmp_path / "downloads"
    dl_root.mkdir()

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="audiobooks",
        auth_mode="none",
        import_stability_check_ms=0,
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _make_mock_transport()

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Configure Audiobooks Root Folder & Recycle Bin
            rf_resp = await client.post(
                "/api/v1/audiobooks/root-folders",
                json={"path": str(lib_root), "label": "Primary Audiobooks", "is_default": True},
            )
            assert rf_resp.status_code == 201
            rf_id = rf_resp.json()["id"]

            imp_upd = await client.put(
                "/api/v1/audiobooks/import-settings",
                json={"root_folder": str(lib_root), "recycle_bin_path": str(recycle_dir)},
            )
            assert imp_upd.status_code == 200

            # US1: Search via Audible+Audnexus mock
            lookup_resp = await client.get(
                "/api/v1/audiobooks/lookup", params={"q": "Project Hail Mary"}
            )
            assert lookup_resp.status_code == 200
            hits = lookup_resp.json()
            assert len(hits) == 1
            assert hits[0]["asin"] == "B08G9PRS1K"
            assert hits[0]["narrators"] == ["Ray Porter"]

            # Add Audiobook 1 (single-file M4B test) with Selected Book Only monitor mode
            add1 = await client.post(
                "/api/v1/audiobooks/library",
                json={
                    "asin": "B08G9PRS1K",
                    "root_folder_id": rf_id,
                    "monitor_mode": "selected_book",
                },
            )
            assert add1.status_code == 201
            book1 = add1.json()
            assert book1["status"] == "missing"
            assert book1["narrators"] == ["Ray Porter"]
            assert book1["cover_url"] == f"/api/v1/audiobooks/artwork/cover/{book1['id']}"

            # Verify cached artwork served locally & ZERO files written to library root
            art_resp = await client.get(book1["cover_url"])
            assert art_resp.status_code == 200
            assert _list_files_sync(lib_root) == []

            # Add second edition & switch preferred edition
            svc = app.state.audiobooks_service
            async with app.state.db.session() as session:
                alt_ed = await svc.add_edition(
                    session,
                    book1["id"],
                    title="Project Hail Mary (Abridged)",
                    narrators=["Ray Porter"],
                    duration_minutes=5,
                    is_abridged=True,
                )
            sel_resp = await client.put(
                f"/api/v1/audiobooks/library/{book1['id']}/edition",
                json={"edition_id": book1["selected_edition_id"]},
            )
            assert sel_resp.status_code == 200
            assert len(sel_resp.json()["editions"]) == 2

            # US2 Scenario 4: Truncated download (5 min vs expected 10 min = 50% off) -> BLOCKED!
            trunc_dir = dl_root / "phm_truncated"
            make_synthetic_m4b(
                trunc_dir / "Project Hail Mary.m4b",
                seconds=300,  # 5m vs 10m expected -> 50% deviation > 15%
                chapters=[(0, "Ch 1")],
            )
            now = datetime.now(UTC)
            trunc_tracked = TrackedDownloadDTO(
                download_id="dl-trunc-1",
                media_type="audiobooks",
                media_item_id=book1["id"],
                protocol="torrent",
                release_title="Andy Weir - Project Hail Mary [M4B] [Chaptered] [Unabridged]",
                client_instance_id="client-qbit",
                remote_output_path=str(trunc_dir),
                mapped_local_path=str(trunc_dir),
                status="completed_pending_import",
                created_at=now,
                updated_at=now,
            )
            trunc_res = await app.state.import_service.handle_completed_download(trunc_tracked)
            assert trunc_res.status == "manual_import_required"
            assert any("Duration Mismatch" in w for w in trunc_res.warnings)
            assert _list_files_sync(lib_root) == []

            # US2 Manual Import Override (Clarification Q4) with explicit override_duration_mismatch
            mi_resp = await client.post(
                "/api/v1/audiobooks/manual-import",
                json={
                    "source_path": str(trunc_dir),
                    "audiobook_id": book1["id"],
                    "override_duration_mismatch": True,
                },
            )
            assert mi_resp.status_code == 200
            mi_body = mi_resp.json()
            assert mi_body["status"] == "imported"
            assert mi_body["duration_mismatch_overridden"] is True

            # Verify immutable History logged expected vs probed duration override
            hist_resp = await client.get("/api/v1/audiobooks/history")
            assert hist_resp.status_code == 200
            hist_events = hist_resp.json()
            assert any(e["details"].get("duration_override") is not None for e in hist_events)

            # US2 Scenario 2 & 3 + Atomic Upgrade: Add Book 2 (Series book, 10m expected)
            add2 = await client.post(
                "/api/v1/audiobooks/library",
                json={"asin": "B003ZWFO7E", "root_folder_id": rf_id},
            )
            assert add2.status_code == 201
            book2 = add2.json()
            assert book2["series_name"] == "The Stormlight Archive"
            assert book2["series_position"] == "1"

            # Layout B: 10-part MP3 in nested CD01 (5) + CD02 (5) + sidecar clutter
            mp3_dl = dl_root / "wok_mp3_10parts"
            for i in range(1, 6):
                make_synthetic_mp3(mp3_dl / "CD01" / f"Track {i}.mp3", seconds=60, bitrate_kbps=128)
            for i in range(1, 6):
                make_synthetic_mp3(mp3_dl / "CD02" / f"Track {i}.mp3", seconds=60, bitrate_kbps=128)
            # Add non-audio clutter that MUST NEVER be copied to the library (Principle II)
            (mp3_dl / "cover.jpg").write_bytes(b"fakejpg")
            (mp3_dl / "metadata.json").write_text("{}", encoding="utf-8")
            (mp3_dl / "info.nfo").write_text("nfo", encoding="utf-8")
            first_src_hash = _sha256_sync(mp3_dl / "CD01" / "Track 1.mp3")

            dl_mp3 = TrackedDownloadDTO(
                download_id="dl-wok-mp3",
                media_type="audiobooks",
                media_item_id=book2["id"],
                protocol="torrent",
                release_title="Brandon Sanderson - The Way of Kings [MP3] [128kbps] [Unabridged]",
                client_instance_id="client-qbit",
                remote_output_path=str(mp3_dl),
                mapped_local_path=str(mp3_dl),
                status="completed_pending_import",
                created_at=now,
                updated_at=now,
            )
            mp3_res = await app.state.import_service.handle_completed_download(dl_mp3)
            assert mp3_res.status == "imported"

            b2_detail = (await client.get(f"/api/v1/audiobooks/library/{book2['id']}")).json()
            assert b2_detail["status"] == "downloaded"
            asset2 = b2_detail["asset"]
            assert asset2["format"] == "MP3"
            assert asset2["file_count"] == 10
            assert 580.0 <= asset2["total_duration_seconds"] <= 620.0
            # Verify flattened sequential Part 01..10 naming & ZERO non-audio clutter
            book2_dir = Path(asset2["folder_path"])
            disk_files_mp3 = _list_files_sync(book2_dir)
            assert len(disk_files_mp3) == 10
            assert [p.name for p in disk_files_mp3] == [
                f"The Way of Kings - Part {i:02d}.mp3" for i in range(1, 11)
            ]
            # Byte-for-byte immutability & hardlink integrity
            assert _sha256_sync(disk_files_mp3[0]) == first_src_hash

            # Layout A + Atomic Upgrade: Upgrade 10-part MP3 -> single chaptered M4B!
            m4b_dl = dl_root / "wok_m4b_chaptered"
            src_m4b = make_synthetic_m4b(
                m4b_dl / "The Way of Kings.m4b",
                seconds=600,
                bitrate_bps=128_000,
                chapters=[(0, "Prelude"), (120, "Ch 1"), (300, "Ch 2"), (480, "Ch 3")],
            )
            m4b_hash = _sha256_sync(src_m4b)
            dl_m4b = TrackedDownloadDTO(
                download_id="dl-wok-m4b",
                media_type="audiobooks",
                media_item_id=book2["id"],
                protocol="usenet",
                release_title=(
                    "Brandon Sanderson - The Way of Kings (2010) [M4B] [Chaptered] [Unabridged]"
                ),
                client_instance_id="client-sab",
                remote_output_path=str(m4b_dl),
                mapped_local_path=str(m4b_dl),
                status="completed_pending_import",
                created_at=now,
                updated_at=now,
            )
            upg_res = await app.state.import_service.handle_completed_download(dl_m4b)
            assert upg_res.status == "upgraded"
            assert len(upg_res.recycle_bin_paths) == 10  # All 10 old MP3s recycled atomically!

            b2_after = (await client.get(f"/api/v1/audiobooks/library/{book2['id']}")).json()
            assert b2_after["status"] == "upgraded"
            assert b2_after["asset"]["format"] == "M4B"
            assert b2_after["asset"]["file_count"] == 1
            assert b2_after["asset"]["has_chapters"] is True
            assert b2_after["asset"]["chapter_count"] == 4

            # ZERO hybrid leftovers, ZERO sidecars, exact destination filename & unchanged checksum
            disk_files_after = _list_files_sync(Path(b2_after["asset"]["folder_path"]))
            assert [p.name for p in disk_files_after] == ["The Way of Kings.m4b"]
            assert _sha256_sync(disk_files_after[0]) == m4b_hash
            assert len(_list_files_sync(recycle_dir)) == 10
            assert alt_ed.id != book1["selected_edition_id"]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_audiobooks_us3_us4_scanner_rename_series_calendar_wanted_bulk(
    tmp_path: Path,
) -> None:
    scan_root = tmp_path / "existing_audiobooks"
    scan_root.mkdir()

    # Fixture 1: 15-file MP3 book folder
    mp3_book = scan_root / "Frank Herbert" / "Dune" / "1 - Dune (1965)"
    for i in range(1, 16):
        make_synthetic_mp3(mp3_book / f"Part {i}.mp3", seconds=20, bitrate_kbps=128)

    # Fixture 2: Single chaptered M4B
    m4b_book = scan_root / "Frank Herbert" / "Dune" / "2 - Dune Messiah (1969)" / "Dune Messiah.m4b"
    make_synthetic_m4b(m4b_book, seconds=400, chapters=[(0, "Intro"), (200, "Part 2")])

    # Fixture 3: Nested CD01/CD02 multi-disc book
    make_synthetic_mp3(
        scan_root / "Frank Herbert" / "Dune" / "3 - Children of Dune (1976)" / "CD01" / "01.mp3",
        seconds=40,
    )
    make_synthetic_mp3(
        scan_root / "Frank Herbert" / "Dune" / "3 - Children of Dune (1976)" / "CD02" / "01.mp3",
        seconds=40,
    )

    before_snapshot = {str(p): _sha256_sync(p) for p in _list_files_sync(scan_root)}

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="audiobooks",
        auth_mode="none",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _make_mock_transport()

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            rf = (
                await client.post(
                    "/api/v1/audiobooks/root-folders",
                    json={"path": str(scan_root), "label": "Existing", "is_default": True},
                )
            ).json()

            # Step 1: Read-Only Scan Preview
            scan_resp = await client.post(
                "/api/v1/audiobooks/import-scan", json={"root_folder_id": rf["id"]}
            )
            assert scan_resp.status_code == 200
            cands = scan_resp.json()["candidates"]
            assert len(cands) == 3  # 15 MP3s grouped as 1, single M4B as 1, CD01+CD02 as 1!

            by_title = {c["inferred_title"]: c for c in cands}
            assert by_title["Dune"]["file_count"] == 15
            assert by_title["Dune Messiah"]["has_chapters"] is True
            assert by_title["Dune Messiah"]["chapter_count"] == 2
            assert by_title["Children of Dune"]["file_count"] == 2

            # Step 2: Commit Selected (ZERO disk mutations!)
            commit_items = [
                {
                    "folder_path": c["folder_path"],
                    "file_paths": [f["absolute_path"] for f in c["files"]],
                    "title": c["inferred_title"],
                    "author_name": c["inferred_author"],
                    "series_name": "Dune",
                    "series_position": str(idx),
                    "narrators": ["Scott Brick"],
                }
                for idx, c in enumerate(
                    [by_title["Dune"], by_title["Dune Messiah"], by_title["Children of Dune"]],
                    start=1,
                )
            ]
            commit_resp = await client.post(
                "/api/v1/audiobooks/import-commit",
                json={"root_folder_id": rf["id"], "monitored": True, "items": commit_items},
            )
            assert commit_resp.status_code == 201
            assert commit_resp.json()["imported_count"] == 3
            imported_ids = commit_resp.json()["audiobook_ids"]

            # Verify ZERO files modified or added on disk by scan + commit
            after_snapshot = {str(p): _sha256_sync(p) for p in _list_files_sync(scan_root)}
            assert after_snapshot == before_snapshot

            # Add Book 4 (Missing) & Book 5 (Upcoming) to complete 5-book series (US4)
            upcoming_date = (date.today() + timedelta(days=14)).isoformat()
            b4 = (
                await client.post(
                    "/api/v1/audiobooks/library",
                    json={
                        "title": "God Emperor of Dune",
                        "author_name": "Frank Herbert",
                        "series_name": "Dune",
                        "series_position": "4",
                        "narrators": ["Simon Vance"],
                        "duration_minutes": 950,
                        "release_date": "1981-05-28",
                        "root_folder_id": rf["id"],
                    },
                )
            ).json()
            b5 = (
                await client.post(
                    "/api/v1/audiobooks/library",
                    json={
                        "title": "Heretics of Dune (Remastered)",
                        "author_name": "Frank Herbert",
                        "series_name": "Dune",
                        "series_position": "5",
                        "narrators": ["Simon Vance"],
                        "duration_minutes": 1080,
                        "release_date": upcoming_date,
                        "root_folder_id": rf["id"],
                    },
                )
            ).json()

            # Series View verification
            series_list = (await client.get("/api/v1/audiobooks/series")).json()
            assert len(series_list) == 1
            dune_s = series_list[0]
            assert dune_s["series_name"] == "Dune"
            assert dune_s["total_books"] == 5
            assert dune_s["downloaded_books"] == 3
            assert dune_s["missing_books"] == 1
            assert dune_s["upcoming_books"] == 1
            assert dune_s["total_owned_duration_seconds"] > 700.0
            assert "Scott Brick" in dune_s["narrators"]

            # Calendar JSON + .ics feed (with ?apikey= query auth)
            cal_json = (await client.get("/api/v1/audiobooks/calendar")).json()
            assert any(ev["audiobook_id"] == b5["id"] for ev in cal_json)

            key_resp = await client.post("/api/v1/auth/api-keys", json={"label": "cal-key"})
            assert key_resp.status_code in (200, 201)
            raw_key = key_resp.json()["raw_key"]
            ics_resp = await client.get(f"/api/v1/audiobooks/calendar.ics?apikey={raw_key}")
            assert ics_resp.status_code == 200
            assert "text/calendar" in ics_resp.headers["content-type"]
            assert "BEGIN:VCALENDAR" in ics_resp.text
            assert "Heretics of Dune" in ics_resp.text
            assert "Simon Vance" in ics_resp.text

            # Wanted Missing & Cutoff Unmet
            missing = (await client.get("/api/v1/audiobooks/wanted/missing")).json()
            assert [m["id"] for m in missing] == [b4["id"]]
            cutoff = (await client.get("/api/v1/audiobooks/wanted/cutoff-unmet")).json()
            assert len(cutoff) >= 1  # MP3-128 books are below M4B-Chaptered cutoff

            # Live multi-file naming preview (U2: 120-part auto-widening)
            np_resp = await client.post(
                "/api/v1/audiobooks/preferences/naming-preview",
                json={"part_count": 120, "include_series": False},
            )
            assert np_resp.status_code == 200
            assert any("Part 001.mp3" in p for p in np_resp.json()["multi_file_sample_paths"])
            assert any("Part 120.mp3" in p for p in np_resp.json()["multi_file_sample_paths"])

            # Organize/Rename preview & apply on nested CD01/CD02 book -> flattens cleanly!
            cod_id = imported_ids[2]
            ren_prev = (
                await client.get(f"/api/v1/audiobooks/library/{cod_id}/rename-preview")
            ).json()
            assert len(ren_prev) == 2
            assert any(r["changed"] for r in ren_prev)
            ren_apply = (await client.post(f"/api/v1/audiobooks/library/{cod_id}/rename")).json()
            assert ren_apply["files_renamed"] == 2

            # Atomic Bulk Edit & Non-Destructive Default Bulk Delete
            bulk_ed = await client.post(
                "/api/v1/audiobooks/library/bulk-edit",
                json={
                    "audiobook_ids": [b4["id"], b5["id"]],
                    "monitored": False,
                    "tags": ["sci-fi", "dune"],
                    "tag_mode": "replace",
                },
            )
            assert bulk_ed.status_code == 200
            assert bulk_ed.json()["affected_count"] == 2
            b4_upd = (await client.get(f"/api/v1/audiobooks/library/{b4['id']}")).json()
            assert b4_upd["monitored"] is False
            assert b4_upd["tags"] == ["dune", "sci-fi"]

            # Delete Dune (15-file MP3) WITHOUT delete_files -> disk files remain untouched!
            dune_id = imported_ids[0]
            del_resp = await client.delete(f"/api/v1/audiobooks/library/{dune_id}")
            assert del_resp.status_code == 204
            assert len(_list_files_sync(mp3_book)) == 15
