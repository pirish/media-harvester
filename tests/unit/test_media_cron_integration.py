"""Unit tests for Media-Cron Integration paths, protocol, RBAC, leasing & fallback (`014`)."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from media_harvester.core.auth.contracts import Principal
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.db.models import (
    AdHocIntakeSubmission,
    DelegatedImportJob,
    ImportSettings,
    PluginInstance,
    RegisteredIntegrationWorker,
    TrackedDownload,
)
from media_harvester.core.downloads.models import TrackedDownloadDTO
from media_harvester.core.events import EventBus
from media_harvester.core.importing.models import MediaCronOptionsDTO
from media_harvester.core.importing.service import ImportPipelineService
from media_harvester.core.integrations.media_cron.health import MediaCronWorkerHealthCheck
from media_harvester.core.integrations.media_cron.models import (
    CompletedImportedFileEntry,
    JobClaimRequest,
    JobCompleteRequest,
    JobFailRequest,
    JobHeartbeatRequest,
)
from media_harvester.core.integrations.media_cron.paths import (
    PathContainmentError,
    validate_canonical_path,
    verify_path_within_roots,
)
from media_harvester.core.integrations.media_cron.service import (
    MediaCronConflictError,
    MediaCronForbiddenError,
    MediaCronIntegrationService,
    MediaCronNotFoundError,
)


@pytest.mark.asyncio
async def test_canonical_path_validation_and_containment(tmp_path: Path) -> None:
    root = tmp_path / "movies"
    root.mkdir()
    ok_file = root / "Dune (2021)" / "Dune.mkv"
    ok_file.parent.mkdir(parents=True)
    ok_file.write_bytes(b"video-data")

    outside = tmp_path / "other" / "secret.mkv"
    outside.parent.mkdir()
    outside.write_bytes(b"secret")

    # Rejects relative, traversal, and NUL
    with pytest.raises(PathContainmentError):
        validate_canonical_path("relative/path.mkv")
    with pytest.raises(PathContainmentError):
        validate_canonical_path("/media/movies/../etc/passwd")
    with pytest.raises(PathContainmentError):
        validate_canonical_path("/media/movies/bad\x00.mkv")

    # Accepts valid file inside root
    resolved, matched_root, size = await verify_path_within_roots(str(ok_file), [root])
    assert resolved == ok_file.resolve()
    assert matched_root == root.resolve()
    assert size == len(b"video-data")

    # Rejects file outside authorized root
    with pytest.raises(PathContainmentError):
        await verify_path_within_roots(str(outside), [root])

    # Rejects missing file when require_exists=True
    with pytest.raises(PathContainmentError):
        await verify_path_within_roots(str(root / "missing.mkv"), [root])


@pytest.mark.asyncio
async def test_leasing_fencing_reaper_retention_and_worker_health(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        instance_id="unit-mc",
        instance_name="Unit Harvester",
        data_dir=tmp_path,
        enabled_media_types="movies,books",
        auth_mode="none",
        media_cron_worker_stale_seconds=120,
        media_cron_job_retention_days=7,
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)

    eb = EventBus()
    import_svc = ImportPipelineService(config=cfg, db=db, event_bus=eb)

    class _StubDlService:
        async def list_remote_path_mappings(self, _session: Any) -> list[Any]:
            return []

        async def mark_imported(self, _download_id: str, **_kwargs: Any) -> None:
            return None

    class _StubPluginService:
        def decrypt_settings_for_runtime(self, _row: Any) -> dict[str, Any]:
            return {}

    svc = MediaCronIntegrationService(
        config=cfg,
        db=db,
        event_bus=eb,
        import_service=import_svc,
        download_service=_StubDlService(),  # type: ignore[arg-type]
        plugin_service=_StubPluginService(),  # type: ignore[arg-type]
        domain_adapters={},
    )
    health = MediaCronWorkerHealthCheck(config=cfg, db=db)

    # 1. Standalone mode: health check returns silent ok with zero warnings
    standalone_res = await health.run()
    assert standalone_res.severity == "ok"
    assert standalone_res.code == "MEDIA_CRON_STANDALONE"

    # Enable media_cron for books
    books_root = tmp_path / "books_lib"
    books_root.mkdir()
    src_file = tmp_path / "downloads" / "Dune.mobi"
    src_file.parent.mkdir()
    src_file.write_bytes(b"mobi-bytes")
    async with db.session() as session:
        await import_svc.update_import_settings(
            session,
            "books",
            root_folder=str(books_root),
            execution_mode="media_cron",
            media_cron_options=MediaCronOptionsDTO(
                ebook_convert_epub=True,
                ebook_inject_opf_udc=True,
                max_attempts=2,
            ),
        )
        # Seed PluginInstance + TrackedDownload
        session.add(
            PluginInstance(
                instance_id="qbit-1",
                plugin_id="qbittorrent",
                category="download_clients",
                display_name="qBittorrent",
                enabled=True,
                settings_json="{}",
            )
        )
        await session.flush()
        dl = TrackedDownload(
            download_id="dl-book-1",
            media_type="books",
            media_item_id="book-1",
            client_instance_id="qbit-1",
            client_name="qbittorrent",
            external_download_id="hash123",
            protocol="torrent",
            release_title="Frank Herbert - Dune.mobi",
            category="harvester-books",
            status="completed_pending_import",
            mapped_local_path=str(src_file),
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(dl)
        await session.commit()
        settings = await import_svc.get_import_settings(session, "books")

    # Delegated domain with no worker -> health check warns
    stale_res = await health.run()
    assert stale_res.severity == "warning"
    assert stale_res.code == "MEDIA_CRON_WORKER_STALE"

    # Enqueue delegated job
    tracked_dto = TrackedDownloadDTO(
        download_id="dl-book-1",
        media_type="books",
        media_item_id="book-1",
        client_instance_id="qbit-1",
        client_name="qbittorrent",
        external_download_id="hash123",
        protocol="torrent",
        release_title="Frank Herbert - Dune.mobi",
        category="harvester-books",
        status="completed_pending_import",
        mapped_local_path=str(src_file),
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    enq = await svc.enqueue_delegated_import(tracked_dto, settings)
    assert enq.status == "delegated"

    curator_books = Principal(
        authenticated=True, role="curator", allowed_media_types=("books",)
    )
    curator_movies = Principal(
        authenticated=True, role="curator", allowed_media_types=("movies",)
    )

    # RBAC domain scoping & disabled domain 404
    with pytest.raises(MediaCronNotFoundError):
        await svc.claim_jobs(
            JobClaimRequest(worker_id="w1", media_types=["tv"]), curator_books
        )
    with pytest.raises(MediaCronForbiddenError):
        await svc.claim_jobs(
            JobClaimRequest(worker_id="w1", media_types=["books"]), curator_movies
        )

    # dry_run returns preview with lease_token=None without mutating state
    preview = await svc.claim_jobs(
        JobClaimRequest(worker_id="w1", media_types=["books"], dry_run=True), curator_books
    )
    assert len(preview.jobs) == 1
    assert preview.jobs[0].lease_token is None
    assert preview.jobs[0].processing_directives.ebook_convert_epub is True
    assert preview.jobs[0].processing_directives.suppress_media_server_notify is True

    # Real claim locks job atomically; second worker gets 0 jobs
    claimed1 = await svc.claim_jobs(
        JobClaimRequest(worker_id="w1", media_types=["books"]), curator_books
    )
    assert len(claimed1.jobs) == 1
    job = claimed1.jobs[0]
    assert job.lease_token is not None

    claimed2 = await svc.claim_jobs(
        JobClaimRequest(worker_id="w2", media_types=["books"]), curator_books
    )
    assert claimed2.jobs == []

    # Stale lease token rejected with 409 Conflict
    with pytest.raises(MediaCronConflictError):
        await svc.renew_job_lease(
            job.job_id,
            JobHeartbeatRequest(worker_id="w1", lease_token="lt_wrong", progress_percent=50.0),
            curator_books,
        )

    # Expire lease artificially and run reaper -> reclaimed back to pending with backoff
    async with db.session() as session:
        jrow = await session.get(DelegatedImportJob, job.job_id)
        assert jrow is not None
        jrow.lease_expires_at = utcnow() - timedelta(minutes=5)
        await session.commit()

    reap_stats = await svc.reap_expired_leases_and_timeouts()
    assert reap_stats["reclaimed"] == 1

    # Old worker's stale complete callback now gets 409 Conflict
    dest_epub = books_root / "Dune.epub"
    dest_epub.write_bytes(b"epub-converted")
    with pytest.raises(MediaCronConflictError):
        await svc.complete_job(
            job.job_id,
            JobCompleteRequest(
                worker_id="w1",
                lease_token=job.lease_token,
                idempotency_key="cmp-stale",
                imported_files=[
                    CompletedImportedFileEntry(
                        source_path=str(src_file),
                        destination_path=str(dest_epub),
                        original_format="mobi",
                        converted_format="epub",
                    )
                ],
            ),
            curator_books,
        )

    # Clear next_retry_at, claim attempt 2, test Principle-II built-in fallback
    async with db.session() as session:
        jrow = await session.get(DelegatedImportJob, job.job_id)
        assert jrow is not None
        jrow.next_retry_at = None
        await session.commit()

    fb = await svc.execute_builtin_fallback(job.job_id)
    assert fb.status == "fallback_builtin"
    assert "ebook_convert_epub" in fb.skipped_directives
    assert "ebook_inject_opf_udc" in fb.skipped_directives

    # Verify Principle-II History note recorded skipped directives
    async with db.session() as session:
        hist = await import_svc.list_history(session, "books")
    assert any(
        h.details.get("fallback_from_media_cron") is True
        and "ebook_convert_epub" in (h.details.get("skipped_media_cron_directives") or [])
        for h in hist
    )

    # Verify aged retention pruning in reaper (`C2`)
    old_ts = utcnow() - timedelta(days=30)
    async with db.session() as session:
        session.add(
            DelegatedImportJob(
                job_id="job_aged_1",
                media_type="books",
                status="completed",
                created_at=old_ts,
                updated_at=old_ts,
                completed_at=old_ts,
            )
        )
        session.add(
            AdHocIntakeSubmission(
                intake_id="int_aged_1",
                idempotency_key="aged-key-1",
                worker_id="w1",
                media_type="books",
                disposition="staged_for_import",
                status="imported",
                created_at=old_ts,
            )
        )
        session.add(
            RegisteredIntegrationWorker(
                worker_id="w-healthy",
                hostname="nas",
                version="0.5.0",
                mode="cron",
                supported_media_types_json='["books"]',
                last_seen_at=utcnow(),
            )
        )
        await session.commit()

    pruned_stats = await svc.reap_expired_leases_and_timeouts()
    assert pruned_stats["pruned"] == 2
    assert (await health.run()).severity == "ok"

    # Verify retryable & terminal failure callback state machine
    async with db.session() as session:
        session.add(
            DelegatedImportJob(
                job_id="job_fail_test",
                media_type="books",
                status="leased",
                attempt_count=1,
                max_attempts=3,
                lease_token="lt_fail_tok",
                lease_expires_at=utcnow() + timedelta(minutes=10),
                created_at=utcnow(),
                updated_at=utcnow(),
            )
        )
        await session.commit()

    f_retry = await svc.fail_job(
        "job_fail_test",
        JobFailRequest(
            worker_id="w1",
            lease_token="lt_fail_tok",
            idempotency_key="fail-1",
            failure_code="transfer_failed",
            retryable=True,
            message="Temporary NFS timeout",
        ),
        curator_books,
    )
    assert f_retry.status == "pending"
    assert f_retry.next_retry_at is not None

    # Idempotent replay of failure callback returns identical status
    f_replay = await svc.fail_job(
        "job_fail_test",
        JobFailRequest(
            worker_id="w1",
            lease_token="lt_fail_tok",
            idempotency_key="fail-1",
            failure_code="transfer_failed",
            retryable=True,
            message="Temporary NFS timeout",
        ),
        curator_books,
    )
    assert f_replay.idempotent_replay is True
    assert f_replay.status == "pending"

    # Clean up unused ImportSettings import check
    assert ImportSettings.__tablename__ == "import_settings"
    await db.dispose()


@pytest.mark.asyncio
async def test_tv_music_audiobooks_adapters_context_match_and_unmonitored_auto_add(
    tmp_path: Path,
) -> None:
    """T037: Verify TV, Music, and Audiobooks adapters resolve context, match IDs & auto-add."""
    from types import SimpleNamespace

    from media_harvester.core.db.models import TrackedLibraryFile
    from media_harvester.core.integrations.media_cron.adapters import (
        build_enabled_media_cron_adapters,
    )
    from media_harvester.core.integrations.media_cron.models import AdHocDetectedMetadata

    cfg = InstanceConfig(
        instance_id="unit-adapters",
        data_dir=tmp_path,
        enabled_media_types="tv,music,audiobooks",
        auth_mode="none",
    )
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)

    async with db.session() as session:
        session.add(
            TrackedLibraryFile(
                file_id="tf-tv-old",
                media_type="tv",
                media_item_id="ser-1",
                title="Severance",
                relative_path="Severance/S01E01.mkv",
                absolute_path=str(tmp_path / "tv" / "Severance" / "S01E01.mkv"),
                quality_id="webdl-1080p",
                release_title="Severance.S01E01.1080p.mkv",
                size_bytes=1024,
                transfer_mode="hardlink",
            )
        )
        await session.commit()

    tv_created: list[Any] = []
    music_created: list[Any] = []
    ab_created: list[Any] = []

    class _FakeTvService:
        async def list_root_folders(self, _session: Any) -> list[Any]:
            return [SimpleNamespace(id="rf-tv", path=str(tmp_path / "tv"), is_default=True)]

        async def get_series(self, _session: Any, sid: str) -> Any:
            return SimpleNamespace(
                id=sid,
                title="Severance",
                sort_title="severance",
                year=2022,
                tvdb_id=371980,
                tmdb_id=95396,
                imdb_id="tt11280740",
                root_folder_path=str(tmp_path / "tv"),
            )

        async def list_series(self, _session: Any) -> list[Any]:
            return [await self.get_series(_session, "ser-1")]

        async def add_series(self, req: Any, **_kwargs: Any) -> Any:
            tv_created.append(req)
            return SimpleNamespace(id="ser-new", title=req.title or "Andor", year=req.year)

    class _FakeMusicService:
        async def list_root_folders(self) -> list[Any]:
            return [SimpleNamespace(id="rf-music", path=str(tmp_path / "music"), is_default=True)]

        async def get_album_detail(self, aid: str) -> Any:
            return SimpleNamespace(
                id=aid,
                title="Discovery",
                release_year=2001,
                artist_name="Daft Punk",
                musicbrainz_release_group_id="rg-disc",
                artist_mbid="mb-dp",
            )

        async def list_artists(self) -> list[Any]:
            return [SimpleNamespace(id="art-1", name="Daft Punk", musicbrainz_artist_id="mb-dp")]

        async def get_artist_detail(self, _aid: str) -> Any:
            return SimpleNamespace(
                id="art-1",
                name="Daft Punk",
                musicbrainz_artist_id="mb-dp",
                albums=[
                    SimpleNamespace(
                        id="alb-1",
                        title="Discovery",
                        release_year=2001,
                        musicbrainz_release_group_id="rg-disc",
                    )
                ],
            )

        async def add_artist(self, req: Any, **_kwargs: Any) -> Any:
            music_created.append(req)
            return SimpleNamespace(id="art-new", name="Boards of Canada", albums=[])

    class _FakeAbService:
        async def list_root_folders(self, _session: Any) -> list[Any]:
            return [
                SimpleNamespace(
                    root_folder_id="rf-ab", path=str(tmp_path / "ab"), is_default=True
                )
            ]

        async def get_audiobook(self, _session: Any, aid: str) -> Any:
            return SimpleNamespace(
                audiobook_id=aid,
                title="Project Hail Mary",
                sort_title="project hail mary",
                author_name="Andy Weir",
                asin="B08G9PRS1K",
                isbn=None,
                openlibrary_key=None,
                root_folder_path=str(tmp_path / "ab"),
            )

        async def list_audiobooks(self, _session: Any) -> list[Any]:
            return [await self.get_audiobook(_session, "ab-1")]

        async def add_audiobook(self, _session: Any, req: Any, **_kwargs: Any) -> Any:
            ab_created.append(req)
            return SimpleNamespace(audiobook_id="ab-new", title=req.title or "The Martian")

    svc_map: dict[str, Any] = {
        "tv": _FakeTvService(),
        "music": _FakeMusicService(),
        "audiobooks": _FakeAbService(),
    }
    adapters = build_enabled_media_cron_adapters(
        db=db,
        enabled_media_types=("tv", "music", "audiobooks"),
        service_lookup=lambda mt: svc_map.get(mt),
    )

    # TV context + external ID match + unmonitored auto-create
    tv_ctx = await adapters["tv"].resolve_delegated_context(
        media_item_id="ser-1", release_title="Severance.S01E01.2160p.mkv"
    )
    assert tv_ctx.title == "Severance"
    assert tv_ctx.external_ids["tvdb_id"] == "371980"
    assert len(tv_ctx.upgrade_existing_files) == 1
    assert tv_ctx.upgrade_existing_files[0].existing_file_id == "tf-tv-old"

    tv_match = await adapters["tv"].match_adhoc_entity(
        AdHocDetectedMetadata(title="Other", external_ids={"tvdb_id": "371980"})
    )
    assert tv_match is not None and tv_match.entity_id == "ser-1"

    tv_new = await adapters["tv"].auto_create_untracked_entity(
        AdHocDetectedMetadata(title="Andor", year=2022, external_ids={"tvdb_id": "393189"})
    )
    assert tv_new is not None and tv_new.auto_created is True
    assert tv_created[0].monitoring_policy == "none"

    # Music context + release-group MBID match + unmonitored auto-create
    m_ctx = await adapters["music"].resolve_delegated_context(
        media_item_id="alb-1", release_title="Daft Punk - Discovery"
    )
    assert m_ctx.title == "Discovery"
    assert m_ctx.parent_title == "Daft Punk"
    assert m_ctx.external_ids["musicbrainz_release_group_id"] == "rg-disc"

    m_match = await adapters["music"].match_adhoc_entity(
        AdHocDetectedMetadata(external_ids={"musicbrainz_release_group_id": "rg-disc"})
    )
    assert m_match is not None and m_match.entity_id == "alb-1"

    m_new = await adapters["music"].auto_create_untracked_entity(
        AdHocDetectedMetadata(
            artist="Boards of Canada",
            external_ids={"musicbrainz_artist_id": "mb-boc"},
        )
    )
    assert m_new is not None and m_new.auto_created is True
    assert music_created[0].monitored is False
    assert music_created[0].monitor_policy == "none"

    # Audiobooks context + ASIN match + unmonitored auto-create
    ab_ctx = await adapters["audiobooks"].resolve_delegated_context(
        media_item_id="ab-1", release_title="Project Hail Mary.m4b"
    )
    assert ab_ctx.title == "Project Hail Mary"
    assert ab_ctx.parent_title == "Andy Weir"
    assert ab_ctx.external_ids["asin"] == "B08G9PRS1K"

    ab_match = await adapters["audiobooks"].match_adhoc_entity(
        AdHocDetectedMetadata(external_ids={"asin": "B08G9PRS1K"})
    )
    assert ab_match is not None and ab_match.entity_id == "ab-1"

    ab_new = await adapters["audiobooks"].auto_create_untracked_entity(
        AdHocDetectedMetadata(
            title="The Martian", author="Andy Weir", external_ids={"asin": "B00B5HZGUG"}
        )
    )
    assert ab_new is not None and ab_new.auto_created is True
    assert ab_created[0].monitored is False
    assert ab_created[0].monitor_mode == "none"

    await db.dispose()
