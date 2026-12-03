"""End-to-End Integration Tests for Books (eBooks) Media Module (`T043`, `SC-002`..`SC-008`)."""

from __future__ import annotations

import hashlib
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from pypdf import PdfWriter

from media_harvester.core.app import create_app
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.media.books.naming import FORBIDDEN_SIDECAR_EXTENSIONS


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_epub(
    target: Path,
    *,
    title: str = "Dune",
    author: str = "Frank Herbert",
    isbn: str = "9780441172719",
    language: str = "en",
) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title>"
        f"<dc:creator>{author}</dc:creator>"
        f"<dc:language>{language}</dc:language>"
        f"<dc:identifier>urn:isbn:{isbn}</dc:identifier>"
        "<dc:publisher>Ace Books</dc:publisher>"
        "</metadata><manifest/><spine/></package>"
    )
    with zipfile.ZipFile(target, "w") as zf:
        zf.writestr("mimetype", "application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
    return target


def _make_untagged_pdf(target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    w = PdfWriter()
    w.add_blank_page(width=612, height=792)
    with target.open("wb") as fh:
        w.write(fh)
    return target


def _build_mock_transport(
    *,
    fail_openlibrary: bool = False,
    torznab_xml: str = "",
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        path = request.url.path

        # Cover artwork bytes
        if "covers.openlibrary.org" in host:
            return httpx.Response(200, content=b"\xff\xd8\xff\xe0fake-jpeg-cover-bytes")

        # OpenLibrary mock
        if "openlibrary.org" in host:
            if fail_openlibrary:
                return httpx.Response(503, text="OpenLibrary temporarily unavailable")
            if path == "/search.json":
                return httpx.Response(
                    200,
                    json={
                        "docs": [
                            {
                                "key": "/works/OL893415W",
                                "title": "Dune",
                                "author_name": ["Frank Herbert"],
                                "author_key": ["OL79034A"],
                                "first_publish_year": 1965,
                                "isbn": ["9780441172719", "0441172717"],
                                "language": ["eng"],
                                "number_of_pages_median": 688,
                                "series": ["Dune Chronicles #1"],
                                "cover_i": 8101,
                            }
                        ]
                    },
                )
            if path == "/authors/OL79034A.json":
                return httpx.Response(
                    200,
                    json={
                        "key": "/authors/OL79034A",
                        "name": "Frank Herbert",
                        "bio": "Sci-Fi icon",
                    },
                )
            if path == "/authors/OL79034A/works.json":
                return httpx.Response(
                    200,
                    json={
                        "entries": [
                            {
                                "key": "/works/OL893415W",
                                "title": "Dune",
                                "first_publish_date": "1965-08-01",
                                "series_title": "Dune Chronicles",
                                "series_position": "1",
                                "covers": [8101],
                                "editions": [
                                    {
                                        "external_id": "/books/OL1M",
                                        "isbn13": "9780441172719",
                                        "title": "Dune",
                                        "language": "en",
                                        "publisher": "Ace",
                                        "page_count": 688,
                                    },
                                    {
                                        "external_id": "/books/OL2M",
                                        "isbn13": "9788497596824",
                                        "title": "Dune (Spanish)",
                                        "language": "es",
                                        "publisher": "Debolsillo",
                                        "page_count": 700,
                                    },
                                ],
                            },
                            {
                                "key": "/works/OL893416W",
                                "title": "Dune Messiah",
                                "first_publish_date": "2027-06-15",
                                "series_title": "Dune Chronicles",
                                "series_position": "2",
                                "editions": [
                                    {
                                        "external_id": "/books/OL3M",
                                        "isbn13": "9780441172696",
                                        "title": "Dune Messiah",
                                        "language": "en",
                                        "publisher": "Ace",
                                        "page_count": 336,
                                    }
                                ],
                            },
                            {
                                "key": "/works/OL893499W",
                                "title": "Summary of Dune Study Guide",
                                "first_publish_date": "2020-01-01",
                                "editions": [
                                    {
                                        "external_id": "/books/OL9M",
                                        "title": "Summary of Dune Study Guide",
                                        "language": "en",
                                        "page_count": 20,
                                    }
                                ],
                            },
                        ]
                    },
                )
            if path == "/works/OL893415W.json":
                return httpx.Response(
                    200,
                    json={
                        "key": "/works/OL893415W",
                        "title": "Dune",
                        "first_publish_date": "1965-08-01",
                        "series_title": "Dune Chronicles",
                        "series_position": "1",
                        "authors": [{"author": {"key": "/authors/OL79034A"}}],
                        "covers": [8101],
                    },
                )
            if path == "/works/OL893415W/editions.json":
                return httpx.Response(
                    200,
                    json={
                        "entries": [
                            {
                                "key": "/books/OL1M",
                                "title": "Dune",
                                "isbn_13": ["9780441172719"],
                                "languages": [{"key": "/languages/eng"}],
                                "publishers": ["Ace"],
                                "number_of_pages": 688,
                            }
                        ]
                    },
                )

        # Google Books fallback mock
        if "googleapis.com" in host:
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "gb-dune",
                            "volumeInfo": {
                                "title": "Dune",
                                "authors": ["Frank Herbert"],
                                "publishedDate": "1965",
                                "language": "en",
                                "pageCount": 688,
                                "industryIdentifiers": [
                                    {"type": "ISBN_13", "identifier": "9780441172719"}
                                ],
                            },
                        }
                    ]
                },
            )

        # Torznab mock indexer
        if "torznab.local" in host:
            if request.url.params.get("t") == "caps":
                return httpx.Response(
                    200,
                    content=(
                        "<caps><searching>"
                        '<search available="yes" supportedParams="q"/>'
                        '<book-search available="yes" supportedParams="q,author,title"/>'
                        "</searching><categories>"
                        '<category id="7000" name="Books">'
                        '<subcat id="7020" name="EBook"/></category>'
                        "</categories></caps>"
                    ),
                    headers={"Content-Type": "application/xml"},
                )
            return httpx.Response(
                200, content=torznab_xml, headers={"Content-Type": "application/xml"}
            )

        # qBittorrent mock download client
        if "qbit.local" in host:
            if path == "/api/v2/auth/login":
                return httpx.Response(200, text="Ok.", headers={"Set-Cookie": "SID=testsid"})
            if path == "/api/v2/app/version":
                return httpx.Response(200, text="v4.6.0")
            if path == "/api/v2/torrents/add":
                return httpx.Response(200, text="Ok.")
            if path == "/api/v2/torrents/info":
                return httpx.Response(200, json=[])
            if path == "/api/v2/torrents/categories":
                return httpx.Response(200, json={"harvester-books": {"name": "harvester-books"}})

        return httpx.Response(404, text=f"Unmocked: {request.url}")

    return httpx.MockTransport(handler)


@pytest.mark.integration
async def test_books_full_e2e_pipeline_upgrades_scanner_calendar_and_bulk(tmp_path: Path) -> None:
    """SC-002..SC-008 complete Books-only E2E verification."""
    books_root = tmp_path / "books_library"
    books_root.mkdir()
    recycle_bin = tmp_path / "books_recycle"
    recycle_bin.mkdir()
    dl_dir = tmp_path / "downloads"
    dl_dir.mkdir()

    m1 = "magnet:?xt=urn:btih:1111111111111111111111111111111111111111"
    m2 = "magnet:?xt=urn:btih:2222222222222222222222222222222222222222"
    m3 = "magnet:?xt=urn:btih:3333333333333333333333333333333333333333"
    torznab_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:torznab="http://torznab.com/schemas/2015/feed">
      <channel>
        <item>
          <title>Frank Herbert - Dune (1965) [EPUB] [Retail]</title>
          <guid>dune-epub-en</guid>
          <link>{m1}&amp;dn=Dune.EPUB</link>
          <enclosure url="{m1}" length="2400000" type="application/x-bittorrent"/>
          <torznab:attr name="category" value="7020"/>
          <torznab:attr name="seeders" value="42"/>
        </item>
        <item>
          <title>Frank Herbert - Dune (1965) [Spanish] [EPUB]</title>
          <guid>dune-epub-es</guid>
          <link>{m2}&amp;dn=Dune.ES.EPUB</link>
          <enclosure url="{m2}" length="2300000" type="application/x-bittorrent"/>
          <torznab:attr name="category" value="7020"/>
          <torznab:attr name="seeders" value="50"/>
        </item>
        <item>
          <title>Frank Herbert - Dune (1965) [Unabridged] [M4B] Audiobook</title>
          <guid>dune-audio-m4b</guid>
          <link>{m3}&amp;dn=Dune.M4B</link>
          <enclosure url="{m3}" length="500000000" type="application/x-bittorrent"/>
          <torznab:attr name="category" value="3030"/>
          <torznab:attr name="seeders" value="99"/>
        </item>
      </channel>
    </rss>"""

    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="books",
        auth_mode="none",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'books_e2e.db'}",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = _build_mock_transport(torznab_xml=torznab_xml)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client,
    ):
        # Configure Books Root Folder & Recycle Bin
        rf_resp = await client.post(
            "/api/v1/books/root-folders",
            json={"path": str(books_root), "label": "eBooks", "is_default": True},
        )
        assert rf_resp.status_code == 201
        rf_id = rf_resp.json()["id"]

        imp_resp = await client.put(
            "/api/v1/books/import-settings",
            json={"recycle_bin_path": str(recycle_bin), "use_hardlinks": True},
        )
        assert imp_resp.status_code == 200

        # Register mock Torznab indexer & qBittorrent client for Books
        idx_resp = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "torznab",
                "display_name": "MockBooksTorznab",
                "enabled": True,
                "media_types": ["books"],
                "settings": {"base_url": "http://torznab.local", "api_key": "k1"},
            },
        )
        assert idx_resp.status_code == 201
        qbit_resp = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "qbittorrent",
                "display_name": "MockBooksQbit",
                "enabled": True,
                "media_types": ["books"],
                "settings": {
                    "base_url": "http://qbit.local",
                    "username": "admin",
                    "password": "secret",
                },
            },
        )
        assert qbit_resp.status_code == 201

        # 1. Lookup via OpenLibrary + internal cover cache verification (Principle II)
        lookup = (await client.get("/api/v1/books/lookup", params={"q": "978-0441172719"})).json()
        assert lookup["provider_used"] == "books.openlibrary"
        assert len(lookup["results"]) == 1
        assert lookup["results"][0]["cover_url"].startswith("/api/v1/books/artwork/")
        art_resp = await client.get(lookup["results"][0]["cover_url"])
        assert art_resp.status_code == 200
        # Zero files written into Books root folder during lookup
        assert list(books_root.rglob("*")) == []

        # Q1: Priority fallback to Google Books when OpenLibrary fails
        gb_inst = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "books.googlebooks",
                "display_name": "Google Books Fallback",
                "enabled": True,
                "media_types": ["books"],
                "settings": {"priority": 30},
            },
        )
        assert gb_inst.status_code == 201
        app.state.plugin_http_transport = _build_mock_transport(
            fail_openlibrary=True, torznab_xml=torznab_xml
        )
        fb_lookup = (await client.get("/api/v1/books/lookup", params={"q": "Dune"})).json()
        assert fb_lookup["provider_used"] == "books.googlebooks"
        assert len(fb_lookup["results"]) == 1
        app.state.plugin_http_transport = _build_mock_transport(torznab_xml=torznab_xml)

        # 2. Add Author monitoring Series Books (study guide excluded by profile)
        add_resp = await client.post(
            "/api/v1/books/authors",
            json={
                "provider": "openlibrary",
                "author_external_id": "/authors/OL79034A",
                "book_external_id": "/works/OL893415W",
                "root_folder_id": rf_id,
                "monitor_policy": "series_books",
                "selected_series_title": "Dune Chronicles",
            },
        )
        assert add_resp.status_code == 201
        author = add_resp.json()
        author_id = author["id"]
        assert len(author["series"]) == 1
        assert author["series"][0]["title"] == "Dune Chronicles"
        assert [b["title"] for b in author["series"][0]["books"]] == ["Dune", "Dune Messiah"]
        dune_book = author["series"][0]["books"][0]
        dune_id = dune_book["id"]
        # Study guide should NOT be monitored
        guide_book = next(b for b in author["books"] if "Summary" in b["title"])
        assert guide_book["monitored"] is False

        # 3. Interactive Search: verify Q3 language rejection & 100% audiobook rejection
        rel_resp = await client.get(f"/api/v1/books/books/{dune_id}/releases")
        assert rel_resp.status_code == 200
        cands = {c["candidate"]["guid"]: c for c in rel_resp.json()["candidates"]}
        assert cands["dune-epub-en"]["decision"]["approved"] is True
        assert cands["dune-epub-es"]["decision"]["approved"] is False
        assert any(
            "Language Spanish not allowed by Books profile" in r["message"]
            for r in cands["dune-epub-es"]["decision"]["rejections"]
        )
        assert cands["dune-audio-m4b"]["decision"]["approved"] is False
        assert any(
            "audiobook" in r["message"].lower()
            for r in cands["dune-audio-m4b"]["decision"]["rejections"]
        )

        # Automatic Search grabs the approved English EPUB
        auto_search = await client.post(f"/api/v1/books/books/{dune_id}/search")
        assert auto_search.status_code == 200
        assert auto_search.json()["grabbed_count"] == 1

        # 4. Import untagged PDF (Q5 allows absent tags) -> upgrade to EPUB (Q2)
        pdf_dl = _make_untagged_pdf(dl_dir / "dune_pdf" / "Dune.pdf")
        imp_pdf = await client.post(
            "/api/v1/books/manual-import",
            json={"source_path": str(pdf_dl), "book_id": dune_id, "protocol": "torrent"},
        )
        assert imp_pdf.status_code == 200
        assert imp_pdf.json()["imported"] is True
        assert imp_pdf.json()["imported_files"][0]["format"] == "pdf"

        # Verify Dune appears in Wanted -> Cutoff Unmet (PDF < EPUB cutoff)
        cutoff_unmet = (await client.get("/api/v1/books/wanted/cutoff-unmet")).json()
        assert any(b["id"] == dune_id for b in cutoff_unmet)

        # Upgrade PDF -> real valid EPUB via domain importer (`SC-002`, `SC-005`)
        epub_dl = _make_epub(dl_dir / "dune_epub" / "Dune.epub")
        expected_hash = _sha256(epub_dl)
        now_utc = datetime.now(UTC)
        fake_tracked = TrackedDownloadDTO(
            download_id="dl-books-1",
            media_type="books",
            client_instance_id=qbit_resp.json()["instance_id"],
            client_name="MockBooksQbit",
            protocol="torrent",
            external_id="ext-1",
            release_title="Frank Herbert - Dune (1965) [EPUB] [Retail]",
            media_item_id=dune_id,
            status="completed_pending_import",
            remote_output_path=str(epub_dl.parent),
            mapped_local_path=str(epub_dl.parent),
            created_at=now_utc,
            updated_at=now_utc,
        )
        import_res = await app.state.books_service.import_completed_download(fake_tracked)
        assert import_res.status == "imported"

        # Verify byte-identical hash, zero forbidden sidecars, old PDF preserved in recycle bin
        lib_files = [p for p in books_root.rglob("*") if p.is_file()]
        assert len(lib_files) == 1
        assert lib_files[0].suffix == ".epub"
        assert _sha256(lib_files[0]) == expected_hash
        assert all(p.suffix.lower() not in FORBIDDEN_SIDECAR_EXTENSIONS for p in lib_files)
        recycled_files = [p for p in recycle_bin.rglob("*") if p.is_file()]
        assert any(p.suffix == ".pdf" for p in recycled_files)

        # Cutoff is now met
        assert all(
            b["id"] != dune_id
            for b in (await client.get("/api/v1/books/wanted/cutoff-unmet")).json()
        )

        # 5. Q2: `import_all_allowed_formats` keeps both EPUB and PDF cleanly
        await client.put(
            "/api/v1/books/naming",
            json={"multi_format_policy": "import_all_allowed_formats"},
        )
        pdf_dl2 = _make_untagged_pdf(dl_dir / "dune_pdf2" / "Dune.pdf")
        imp_pdf2 = await client.post(
            "/api/v1/books/manual-import",
            json={"source_path": str(pdf_dl2), "book_id": dune_id, "protocol": "torrent"},
        )
        assert imp_pdf2.json()["imported"] is True
        dune_detail = (await client.get(f"/api/v1/books/books/{dune_id}")).json()
        assert sorted(f["format"] for f in dune_detail["files"]) == ["epub", "pdf"]
        assert dune_detail["cutoff_met"] is True

        # 6. Q5: Contradicting Spanish EPUB blocks auto-import; Manual Import override succeeds
        spanish_epub = _make_epub(
            dl_dir / "dune_es" / "Dune.epub",
            title="Dune",
            author="Frank Herbert",
            isbn="9780441172719",
            language="es",
        )
        blocked_res = await client.post(
            "/api/v1/books/manual-import",
            json={
                "source_path": str(spanish_epub),
                "book_id": dune_id,
                "override_validation": False,
            },
        )
        assert blocked_res.json()["imported"] is False
        assert blocked_res.json()["rejection_code"] == "LANGUAGE_MISMATCH"

        override_res = await client.post(
            "/api/v1/books/manual-import",
            json={
                "source_path": str(spanish_epub),
                "book_id": dune_id,
                "override_validation": True,
                "override_reason": "User explicitly wants Spanish collector copy",
            },
        )
        assert override_res.json()["imported"] is True

        # Corrupt EPUB & Omnibus bundle blocked
        corrupt_file = dl_dir / "corrupt" / "bad.epub"
        corrupt_file.parent.mkdir(parents=True, exist_ok=True)
        corrupt_file.write_bytes(b"corrupt data")
        c_res = await client.post(
            "/api/v1/books/manual-import",
            json={"source_path": str(corrupt_file), "book_id": dune_id},
        )
        assert c_res.json()["imported"] is False
        assert c_res.json()["rejection_code"] == "CORRUPT_FILE"

        omni_dir = dl_dir / "Frank Herbert - Dune Trilogy Box Set"
        _make_epub(omni_dir / "Trilogy.epub")
        o_res = await client.post(
            "/api/v1/books/manual-import",
            json={"source_path": str(omni_dir), "book_id": dune_id},
        )
        assert o_res.json()["imported"] is False
        assert o_res.json()["rejection_code"] == "OMNIBUS_BUNDLE"

        # 7. Q4: BookMetadataProfile edit immediately re-evaluates unowned books only
        profiles = (await client.get("/api/v1/books/metadata-profiles")).json()
        std_mp = next(p for p in profiles if p["name"] == "Standard English")
        await client.put(
            f"/api/v1/books/metadata-profiles/{std_mp['id']}",
            json={"allowed_languages": ["fr"]},
        )
        refreshed_author = (await client.get(f"/api/v1/books/authors/{author_id}")).json()
        ref_books = {b["title"]: b for b in refreshed_author["books"]}
        # Unowned Dune Messiah is unmonitored; already-owned Dune stays untouched!
        assert ref_books["Dune Messiah"]["monitored"] is False
        assert ref_books["Dune"]["monitored"] is True

        # Restore English so calendar sees upcoming Dune Messiah
        await client.put(
            f"/api/v1/books/metadata-profiles/{std_mp['id']}",
            json={"allowed_languages": ["en"]},
        )

        # 8. Two-step strictly read-only Library Import Scanner + Disk Sync (`SC-006`)
        scan_root = tmp_path / "existing_ebooks"
        scan_root.mkdir()
        scan_epub = _make_epub(
            scan_root / "Isaac Asimov" / "Foundation.epub",
            title="Foundation",
            author="Isaac Asimov",
            isbn="9780553293357",
        )
        before_scan_hash = _sha256(scan_epub)
        scan_rf = (
            await client.post(
                "/api/v1/books/root-folders",
                json={"path": str(scan_root), "label": "Existing"},
            )
        ).json()
        scan_res = (
            await client.post(
                "/api/v1/books/library-import/scan",
                json={"root_folder_id": scan_rf["id"]},
            )
        ).json()
        assert scan_res["total_files"] == 1
        assert _sha256(scan_epub) == before_scan_hash
        assert len(list(scan_root.rglob("*"))) == 2  # dir + 1 epub, zero sidecars

        commit_res = (
            await client.post(
                "/api/v1/books/library-import/commit",
                json={
                    "root_folder_id": scan_rf["id"],
                    "monitored": True,
                    "allow_local_unmatched": True,
                    "items": [
                        {
                            "source_path": str(scan_epub),
                            "author_name": "Isaac Asimov",
                            "book_title": "Foundation",
                            "isbn13": "9780553293357",
                            "local_only": True,
                        }
                    ],
                },
            )
        ).json()
        assert commit_res["imported_count"] == 1
        assert scan_epub.exists() and _sha256(scan_epub) == before_scan_hash

        # Remove file externally -> Disk Sync prunes orphan cleanly
        scan_epub.unlink()
        sync_res = (await client.post("/api/v1/books/disk-sync")).json()
        assert sync_res["removed_orphans"] == 1

        # 9. Calendar JSON & RFC 5545 .ics export
        cal_json = (await client.get("/api/v1/books/calendar")).json()
        assert any(e["title"] == "Dune Messiah" for e in cal_json)
        ics_resp = await client.get("/api/v1/books/calendar.ics")
        assert ics_resp.status_code == 200
        assert "BEGIN:VCALENDAR" in ics_resp.text
        assert "Dune Messiah" in ics_resp.text

        # 10. SC-008: Atomic Bulk Edit across 100 authors in < 2 seconds
        author_ids: list[str] = []
        for idx in range(100):
            r = await client.post(
                "/api/v1/books/authors",
                json={
                    "author_name": f"Author Bulk {idx:03d}",
                    "book_title": f"Book Bulk {idx:03d}",
                    "root_folder_id": rf_id,
                    "monitor_policy": "none",
                },
            )
            assert r.status_code == 201
            author_ids.append(r.json()["id"])

        t0 = time.monotonic()
        bulk_resp = await client.put(
            "/api/v1/books/authors/bulk",
            json={"author_ids": author_ids, "monitored": False, "add_tags": ["bulk-tag"]},
        )
        elapsed = time.monotonic() - t0
        assert bulk_resp.status_code == 200
        assert bulk_resp.json()["updated_count"] == 100
        assert elapsed < 2.0, f"100-author bulk edit took {elapsed:.3f}s >= 2.0s"


@pytest.mark.integration
async def test_books_rbac_boundaries(tmp_path: Path) -> None:
    """FR-012: Enforce readonly, books-scoped curator, and admin boundaries."""
    books_root = tmp_path / "rbac_books"
    books_root.mkdir()
    cfg = InstanceConfig(
        data_dir=tmp_path / "data",
        enabled_media_types="books",
        auth_mode="basic",
        auth_rbac_enabled=True,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'books_rbac.db'}",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        auth_svc: AuthService = app.state.auth_service
        async with app.state.db.session() as session:
            await auth_svc.create_user(
                session,
                username="reader",
                password="password123",
                role="readonly",
                allowed_media_types=["books"],
            )
            await auth_svc.create_user(
                session,
                username="curator",
                password="password123",
                role="curator",
                allowed_media_types=["books"],
            )
            await auth_svc.create_user(
                session,
                username="adminuser",
                password="password123",
                role="admin",
                allowed_media_types=["books"],
            )
            await session.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # readonly can GET authors, cannot POST metadata profiles or root folders
            assert (
                await client.get("/api/v1/books/authors", auth=("reader", "password123"))
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/books/metadata-profiles",
                    json={"name": "Blocked"},
                    auth=("reader", "password123"),
                )
            ).status_code == 403

            # curator can create metadata profiles, cannot edit root folders or multi_format_policy
            assert (
                await client.post(
                    "/api/v1/books/metadata-profiles",
                    json={"name": "Curator Profile"},
                    auth=("curator", "password123"),
                )
            ).status_code == 201
            assert (
                await client.post(
                    "/api/v1/books/root-folders",
                    json={"path": str(books_root)},
                    auth=("curator", "password123"),
                )
            ).status_code == 403
            assert (
                await client.put(
                    "/api/v1/books/naming",
                    json={"multi_format_policy": "import_all_allowed_formats"},
                    auth=("curator", "password123"),
                )
            ).status_code == 403

            # admin succeeds on both
            assert (
                await client.post(
                    "/api/v1/books/root-folders",
                    json={"path": str(books_root)},
                    auth=("adminuser", "password123"),
                )
            ).status_code == 201
            assert (
                await client.put(
                    "/api/v1/books/naming",
                    json={"multi_format_policy": "import_all_allowed_formats"},
                    auth=("adminuser", "password123"),
                )
            ).status_code == 200
