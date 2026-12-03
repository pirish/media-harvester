"""Unit tests for notification routing, path translation, debouncing, and health transitions."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from media_harvester.core.auth.contracts import AuthorizationService
from media_harvester.core.config import InstanceConfig
from media_harvester.core.crypto import SecretCipher
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.migrate import check_and_migrate
from media_harvester.core.events import EventBus, SystemEvent
from media_harvester.core.health.contracts import HealthCheckOutcome, HealthSeverity
from media_harvester.core.health.service import HealthService
from media_harvester.core.notifications.debouncer import (
    NotificationDebouncer,
    derive_coalesce_key,
    merge_notification_events,
    translate_event_paths,
    translate_path,
)
from media_harvester.core.notifications.models import (
    NotificationEvent,
    NotificationItemSummary,
    PathMappingDTO,
)
from media_harvester.core.notifications.service import NotificationService
from media_harvester.core.plugins.guard import PluginExecutionGuard
from media_harvester.core.plugins.registry import PluginRegistry
from media_harvester.core.plugins.service import PluginInstanceService


def test_path_prefix_translation_longest_match_and_boundary_safety() -> None:
    mappings = [
        PathMappingDTO(from_prefix="/data/media", to_prefix="/media"),
        PathMappingDTO(from_prefix="/data/media/movies", to_prefix="/plex/movies"),
    ]
    assert (
        translate_path("/data/media/movies/Dune (2021)/Dune.mkv", mappings)
        == "/plex/movies/Dune (2021)/Dune.mkv"
    )
    # Boundary safety: /data/media/movies2 must NOT match /data/media/movies
    assert (
        translate_path("/data/media/movies2/Film.mkv", mappings)
        == "/media/movies2/Film.mkv"
    )
    assert translate_path("/other/path/file.epub", mappings) == "/other/path/file.epub"

    ev = NotificationEvent(
        trigger="on_import",
        media_type="movies",
        file_paths=["/data/media/movies/Dune (2021)/Dune.mkv"],
        folder_paths=["/data/media/movies/Dune (2021)"],
    )
    mapped = translate_event_paths(ev, mappings)
    assert mapped.file_paths == ["/plex/movies/Dune (2021)/Dune.mkv"]
    assert mapped.folder_paths == ["/plex/movies/Dune (2021)"]
    # Original immutable event remains unmodified
    assert ev.file_paths == ["/data/media/movies/Dune (2021)/Dune.mkv"]


@pytest.mark.asyncio
async def test_debouncer_coalesces_20_music_tracks_and_24_tv_episodes() -> None:
    flushed: list[tuple[str, str, NotificationEvent]] = []

    async def _on_flush(inst_id: str, key: str, event: NotificationEvent) -> None:
        flushed.append((inst_id, key, event))

    debouncer = NotificationDebouncer(on_flush=_on_flush)

    # 20 tracks in the same music album folder -> 1 coalesced event
    for track_num in range(1, 21):
        ev = NotificationEvent(
            trigger="on_import",
            media_type="music",
            item_summary=NotificationItemSummary(
                title=f"Track {track_num:02d}",
                parent_title="Discovery",
            ),
            file_paths=[f"/media/music/Daft Punk/Discovery/{track_num:02d} - Track.flac"],
            folder_paths=["/media/music/Daft Punk/Discovery"],
            tags=["flac"],
        )
        await debouncer.submit(instance_id="tgt-navidrome", event=ev, debounce_seconds=5.0)

    # 24 episodes in the same TV season folder -> 1 coalesced event
    for ep_num in range(1, 25):
        ev = NotificationEvent(
            trigger="on_import",
            media_type="tv",
            item_summary=NotificationItemSummary(
                title=f"S01E{ep_num:02d}",
                parent_title="Show Season 01",
            ),
            file_paths=[f"/media/tv/Show/Season 01/Show - S01E{ep_num:02d}.mkv"],
            folder_paths=["/media/tv/Show/Season 01"],
        )
        await debouncer.submit(instance_id="tgt-plex", event=ev, debounce_seconds=5.0)

    assert debouncer.pending_count == 2
    await debouncer.flush_all()
    assert debouncer.pending_count == 0
    assert len(flushed) == 2

    music_ev = next(ev for iid, _, ev in flushed if iid == "tgt-navidrome")
    tv_ev = next(ev for iid, _, ev in flushed if iid == "tgt-plex")
    assert music_ev.coalesced_count == 20
    assert len(music_ev.file_paths) == 20
    assert music_ev.folder_paths == ["/media/music/Daft Punk/Discovery"]
    assert tv_ev.coalesced_count == 24
    assert len(tv_ev.file_paths) == 24


@pytest.mark.asyncio
async def test_debouncer_zero_window_dispatches_immediately() -> None:
    flushed: list[NotificationEvent] = []

    async def _on_flush(_inst_id: str, _key: str, event: NotificationEvent) -> None:
        flushed.append(event)

    debouncer = NotificationDebouncer(on_flush=_on_flush)
    for i in range(3):
        ev = NotificationEvent(
            trigger="on_grab",
            media_type="movies",
            item_summary=NotificationItemSummary(title=f"Movie {i}"),
            folder_paths=["/media/movies/Same"],
        )
        await debouncer.submit(instance_id="tgt-webhook", event=ev, debounce_seconds=0.0)

    assert debouncer.pending_count == 0
    assert len(flushed) == 3
    assert all(e.coalesced_count == 1 for e in flushed)


def test_coalesce_key_and_merge_behavior() -> None:
    e1 = NotificationEvent(
        trigger="on_import",
        media_type="music",
        item_summary=NotificationItemSummary(title="Track 1", parent_title="Album A"),
        file_paths=["/music/A/01.flac"],
        folder_paths=["/music/A"],
        tags=["lossless"],
    )
    e2 = NotificationEvent(
        trigger="on_import",
        media_type="music",
        item_summary=NotificationItemSummary(title="Track 2", parent_title="Album A"),
        file_paths=["/music/A/02.flac"],
        folder_paths=["/music/A"],
        tags=["favorite"],
        is_upgrade=True,
    )
    assert derive_coalesce_key(e1) == derive_coalesce_key(e2)
    merged = merge_notification_events([e1, e2])
    assert merged.coalesced_count == 2
    assert merged.file_paths == ["/music/A/01.flac", "/music/A/02.flac"]
    assert merged.tags == ["lossless", "favorite"]
    assert merged.is_upgrade is True


def test_routing_filters_media_types_triggers_and_tags(tmp_path: Path) -> None:
    cfg = InstanceConfig(
        data_dir=tmp_path,
        enabled_media_types="movies,music",
        auth_mode="none",
    )
    db = DatabaseManager(cfg)
    authz = AuthorizationService(
        enabled_media_types=cfg.enabled_media_types_tuple,
        rbac_enabled=cfg.auth_rbac_enabled,
    )
    registry = PluginRegistry()
    cipher = SecretCipher("test-passphrase")
    event_bus = EventBus()
    plugin_service = PluginInstanceService(
        config=cfg, db=db, registry=registry, cipher=cipher, authz=authz
    )
    guard = PluginExecutionGuard(config=cfg, db=db, event_bus=event_bus)
    svc = NotificationService(
        config=cfg,
        db=db,
        registry=registry,
        plugin_service=plugin_service,
        plugin_guard=guard,
        authz=authz,
    )

    movie_import = NotificationEvent(
        trigger="on_import",
        media_type="movies",
        tags=["4k", "hdr"],
    )
    movie_upgrade = NotificationEvent(
        trigger="on_upgrade",
        media_type="movies",
        is_upgrade=True,
        tags=["4k"],
    )
    books_import = NotificationEvent(
        trigger="on_import",
        media_type="books",
    )
    core_health = NotificationEvent(
        trigger="on_health_issue",
        media_type="core",
        health_check_key="core.database_connectivity",
        health_severity="error",
    )

    # Media type match + tag intersection
    assert svc._matches_target(
        target_media_types=["movies"],
        target_triggers=["on_import", "on_upgrade"],
        target_tags=["4k"],
        event=movie_import,
    )
    assert not svc._matches_target(
        target_media_types=["movies"],
        target_triggers=["on_import"],
        target_tags=["kids"],
        event=movie_import,
    )
    # Q4 exclusivity: on_import-only target does not receive on_upgrade
    assert not svc._matches_target(
        target_media_types=["movies"],
        target_triggers=["on_import"],
        target_tags=[],
        event=movie_upgrade,
    )
    # Disabled media domain never matches
    assert not svc._matches_target(
        target_media_types=[],
        target_triggers=["on_import"],
        target_tags=[],
        event=books_import,
    )
    # Core health events match global ([]) targets, not domain-scoped targets
    assert svc._matches_target(
        target_media_types=[],
        target_triggers=["on_health_issue"],
        target_tags=[],
        event=core_health,
    )
    assert not svc._matches_target(
        target_media_types=["movies"],
        target_triggers=["on_health_issue"],
        target_tags=[],
        event=core_health,
    )


class _MutableHealthCheck:
    check_key = "test.synthetic_check"
    source = "test.source"
    media_type = "core"

    def __init__(self, severity: HealthSeverity = "ok") -> None:
        self.severity: HealthSeverity = severity

    async def run(self) -> HealthCheckOutcome:
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity=self.severity,
            code=f"STATE_{self.severity.upper()}",
            message=f"Synthetic status is {self.severity}",
            remediation="",
        )


@pytest.mark.asyncio
async def test_health_service_edge_triggered_notifications_q5(tmp_path: Path) -> None:
    cfg = InstanceConfig(data_dir=tmp_path, enabled_media_types="movies", auth_mode="none")
    db = DatabaseManager(cfg)
    await check_and_migrate(cfg, db)
    bus = EventBus()
    emitted: list[dict[str, Any]] = []

    async def _capture(evt: SystemEvent) -> None:
        if evt.event == "lifecycle.notification":
            emitted.append(evt.payload)

    bus.add_listener(_capture)
    check = _MutableHealthCheck(severity="ok")
    health_svc = HealthService(db=db, event_bus=bus, checks=[check])

    # 1. Initial ok -> 0 notifications
    await health_svc.run_all()
    assert len(emitted) == 0

    # 2. ok -> warning -> 1 on_health_issue
    check.severity = "warning"
    await health_svc.run_all()
    assert [e["trigger"] for e in emitted] == ["on_health_issue"]

    # 3. warning -> warning (repeat) -> suppressed
    await health_svc.run_all()
    assert len(emitted) == 1

    # 4. warning -> error (escalation) -> 1 on_health_issue
    check.severity = "error"
    await health_svc.run_all()
    assert [e["trigger"] for e in emitted] == ["on_health_issue", "on_health_issue"]

    # 5. error -> error (repeat) -> suppressed
    await health_svc.run_all()
    assert len(emitted) == 2

    # 6. error -> ok (recovery) -> 1 on_health_restored
    check.severity = "ok"
    await health_svc.run_all()
    assert [e["trigger"] for e in emitted] == [
        "on_health_issue",
        "on_health_issue",
        "on_health_restored",
    ]

    # 7. ok -> ok -> suppressed
    await health_svc.run_all()
    assert len(emitted) == 3

    await db.dispose()
    await asyncio.sleep(0)
