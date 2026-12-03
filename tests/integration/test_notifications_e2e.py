"""End-to-End Integration Tests for Notifications & Media Server Refresh Hooks (`011`)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import time
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest
from pydantic import Field

from media_harvester.core.app import create_app
from media_harvester.core.auth.service import AuthService
from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.health.contracts import HealthCheckOutcome, HealthSeverity
from media_harvester.core.plugins.builtins import BUILTIN_PLUGINS
from media_harvester.core.plugins.contracts import (
    PLUGIN_API_VERSION,
    ConnectionTestResult,
    NotificationPlugin,
    PluginConfigSchema,
    PluginContext,
    PluginMetadata,
)
from media_harvester.core.plugins.registry import PluginRegistry


class _CustomThirdPartyConfig(PluginConfigSchema):
    channel: str = Field(default="general", title="Channel")


class _CustomThirdPartyPlugin(NotificationPlugin[_CustomThirdPartyConfig]):
    """Simulates an external 3rd-party plugin implementing only legacy `send()` (`SC-005`)."""

    received: ClassVar[list[tuple[str, dict[str, Any]]]] = []
    metadata: ClassVar[PluginMetadata] = PluginMetadata(
        plugin_id="notifications.third_party_mock",
        name="Third-Party Alert Sink",
        version="1.0.0",
        api_version=PLUGIN_API_VERSION,
        category="notifications",
        author="Community",
        description="Test third-party notification plugin.",
    )
    config_schema: ClassVar[type[PluginConfigSchema]] = _CustomThirdPartyConfig
    default_debounce_seconds: ClassVar[float] = 0.0

    async def test_connection(
        self,
        config: _CustomThirdPartyConfig,
        ctx: PluginContext,
    ) -> ConnectionTestResult:
        return ConnectionTestResult(ok=True, message=f"OK ({config.channel})")

    async def send(
        self,
        config: _CustomThirdPartyConfig,
        ctx: PluginContext,
        event_name: str,
        payload: dict[str, Any],
    ) -> None:
        self.__class__.received.append((event_name, payload))


async def _make_admin_headers(app: Any) -> dict[str, str]:
    auth_service: AuthService = app.state.auth_service
    async with app.state.db.session() as session:
        _, raw_key = await auth_service.create_api_key(session, label="test-admin", role="admin")
    return {"X-Api-Key": raw_key}


async def _make_curator_headers(app: Any, media_types: list[MediaType]) -> dict[str, str]:
    auth_service: AuthService = app.state.auth_service
    async with app.state.db.session() as session:
        _, raw_key = await auth_service.create_api_key(
            session,
            label="test-curator",
            role="curator",
            allowed_media_types=media_types,
        )
    return {"X-Api-Key": raw_key}


@pytest.mark.asyncio
async def test_catalog_rbac_custom_script_gate_and_disabled_domain_422(tmp_path: Path) -> None:
    # 1. Default instance: allow_custom_scripts=False, only movies & music enabled
    cfg = InstanceConfig(
        data_dir=tmp_path / "default",
        enabled_media_types="movies,music",
        auth_mode="forms",
        auth_rbac_enabled=True,
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        admin_hdrs = await _make_admin_headers(app)
        curator_hdrs = await _make_curator_headers(app, ["movies"])
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            cat_resp = await client.get("/api/v1/notifications/catalog", headers=admin_hdrs)
            assert cat_resp.status_code == 200
            catalog = cat_resp.json()
            assert len(catalog) >= 12
            cs_entry = next(c for c in catalog if c["plugin_id"] == "notifications.custom_script")
            assert cs_entry["available"] is False
            assert cs_entry["requires_admin"] is True

            # Creating Custom Script when flag is False -> 403
            r_cs = await client.post(
                "/api/v1/notifications/targets",
                headers=admin_hdrs,
                json={
                    "plugin_id": "notifications.custom_script",
                    "display_name": "Blocked Script",
                    "media_types": ["movies"],
                    "settings": {"executable_path": "/bin/true"},
                },
            )
            assert r_cs.status_code == 403

            # Binding to disabled media domain ("books") -> 422 (SC-007)
            r_dis = await client.post(
                "/api/v1/notifications/targets",
                headers=admin_hdrs,
                json={
                    "plugin_id": "notifications.webhook",
                    "display_name": "Invalid Domain Hook",
                    "media_types": ["books"],
                    "settings": {"url": "https://example.com/hook"},
                },
            )
            assert r_dis.status_code == 422

            # Secret masking check on create & fetch
            r_ok = await client.post(
                "/api/v1/notifications/targets",
                headers=admin_hdrs,
                json={
                    "plugin_id": "notifications.webhook",
                    "display_name": "Masked Hook",
                    "media_types": ["movies"],
                    "settings": {
                        "url": "https://example.com/hook",
                        "hmac_secret": "raw-hmac-secret-1234",
                    },
                },
            )
            assert r_ok.status_code == 201
            created = r_ok.json()
            assert created["settings"]["hmac_secret"] == "********"
            assert "raw-hmac-secret-1234" not in json.dumps(created)
            assert "hmac_secret" in created["secret_fields_set"]

            # Curator cannot create target for music (outside allowed_media_types=["movies"])
            r_forb = await client.post(
                "/api/v1/notifications/targets",
                headers=curator_hdrs,
                json={
                    "plugin_id": "notifications.webhook",
                    "display_name": "Unauthorized Music Hook",
                    "media_types": ["music"],
                    "settings": {"url": "https://example.com/hook"},
                },
            )
            assert r_forb.status_code == 403

    # 2. Boot-opt-in instance: allow_custom_scripts=True -> admin allowed, curator still 403
    script = tmp_path / "ok.sh"
    script.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    cfg_opt = InstanceConfig(
        data_dir=tmp_path / "optin",
        enabled_media_types="movies",
        auth_mode="forms",
        auth_rbac_enabled=True,
        allow_custom_scripts=True,
    )
    app_opt = create_app(cfg_opt)
    async with app_opt.router.lifespan_context(app_opt):
        admin_hdrs = await _make_admin_headers(app_opt)
        curator_hdrs = await _make_curator_headers(app_opt, ["movies"])
        transport = httpx.ASGITransport(app=app_opt)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_cur = await client.post(
                "/api/v1/notifications/targets",
                headers=curator_hdrs,
                json={
                    "plugin_id": "notifications.custom_script",
                    "display_name": "Curator Attempt",
                    "media_types": ["movies"],
                    "settings": {"executable_path": str(script)},
                },
            )
            assert r_cur.status_code == 403

            r_adm = await client.post(
                "/api/v1/notifications/targets",
                headers=admin_hdrs,
                json={
                    "plugin_id": "notifications.custom_script",
                    "display_name": "Admin Script",
                    "media_types": ["movies"],
                    "settings": {"executable_path": str(script)},
                },
            )
            assert r_adm.status_code == 201
            tid = r_adm.json()["instance_id"]
            r_test = await client.post(
                f"/api/v1/notifications/targets/{tid}/test",
                headers=admin_hdrs,
            )
            assert r_test.status_code == 200
            assert r_test.json()["ok"] is True


@pytest.mark.asyncio
async def test_e2e_burst_coalescing_isolation_retries_q4_sc005_and_health(tmp_path: Path) -> None:
    _CustomThirdPartyPlugin.received.clear()
    state = {"fail_webhook": True}
    plex_calls: list[str] = []
    navidrome_calls: list[str] = []
    webhook_calls: list[dict[str, Any]] = []

    def _mock_http(request: httpx.Request) -> httpx.Response:
        host = request.url.host or ""
        if host == "plex.test":
            if request.url.path == "/library/sections":
                return httpx.Response(
                    200,
                    json={
                        "MediaContainer": {
                            "Directory": [
                                {"key": "5", "Location": [{"path": "/music"}]},
                            ]
                        }
                    },
                )
            plex_calls.append(str(request.url))
            return httpx.Response(200, text="")
        if host == "navidrome.test":
            navidrome_calls.append(str(request.url))
            return httpx.Response(200, json={"subsonic-response": {"status": "ok"}})
        if host == "webhook.test":
            if state["fail_webhook"]:
                return httpx.Response(503, text="Upstream down secret=webhook-secret-xyz")
            webhook_calls.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, text="ok")
        return httpx.Response(404)

    registry = PluginRegistry.from_discovery(
        builtin_plugins=(*BUILTIN_PLUGINS, _CustomThirdPartyPlugin),
        plugins_local_enabled=False,
    )

    cfg = InstanceConfig(
        data_dir=tmp_path,
        enabled_media_types="movies,music",
        auth_mode="none",
        plugin_circuit_failure_threshold=10,
    )
    app = create_app(cfg, plugin_registry=registry)
    app.state.plugin_http_transport = httpx.MockTransport(_mock_http)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Create Plex hook with path mapping /data/music -> /music
            r1 = await client.post(
                "/api/v1/notifications/targets",
                json={
                    "plugin_id": "notifications.plex",
                    "display_name": "Music Plex",
                    "media_types": ["music"],
                    "path_mappings": [{"from_prefix": "/data/music", "to_prefix": "/music"}],
                    "debounce_seconds": 5.0,
                    "settings": {"base_url": "http://plex.test:32400", "plex_token": "px-tok"},
                },
            )
            assert r1.status_code == 201

            # Create Navidrome hook
            r2 = await client.post(
                "/api/v1/notifications/targets",
                json={
                    "plugin_id": "notifications.navidrome",
                    "display_name": "Homelab Navidrome",
                    "media_types": ["music"],
                    "debounce_seconds": 5.0,
                    "settings": {
                        "base_url": "http://navidrome.test:4533",
                        "username": "u",
                        "password": "p",
                    },
                },
            )
            assert r2.status_code == 201

            # Create failing Webhook for movies (on_import + on_upgrade + health)
            r3 = await client.post(
                "/api/v1/notifications/targets",
                json={
                    "plugin_id": "notifications.webhook",
                    "display_name": "Failing Hook",
                    "media_types": [],
                    "triggers": [
                        "on_import",
                        "on_upgrade",
                        "on_health_issue",
                        "on_health_restored",
                    ],
                    "debounce_seconds": 0.0,
                    "settings": {
                        "url": "http://webhook.test/events",
                        "hmac_secret": "webhook-secret-xyz",
                    },
                },
            )
            assert r3.status_code == 201
            webhook_target_id = r3.json()["instance_id"]

            # Create 3rd-party plugin target subscribed to on_manual_interaction_required (SC-005)
            r4 = await client.post(
                "/api/v1/notifications/targets",
                json={
                    "plugin_id": "notifications.third_party_mock",
                    "display_name": "3rd Party Alerts",
                    "media_types": ["movies"],
                    "triggers": ["on_manual_interaction_required"],
                    "debounce_seconds": 0.0,
                    "settings": {"channel": "ops"},
                },
            )
            assert r4.status_code == 201

            # --- SC-003: Non-blocking import isolation against failing endpoint ---
            started = time.monotonic()
            async with app.state.db.session() as session:
                await app.state.import_service.record_history_event(
                    session,
                    media_type="movies",
                    event_type="imported",
                    release_title="Inception.2010.1080p",
                    destination_path="/data/movies/Inception (2010)/Inception.mkv",
                )
                await session.commit()
            elapsed_ms = (time.monotonic() - started) * 1000
            assert elapsed_ms < 250  # strictly non-blocking (never awaits remote HTTP)

            await app.state.notification_service.flush_pending()

            # Verify failed delivery persisted as 'retrying' with redacted secret (SC-006)
            d_resp = await client.get(
                f"/api/v1/notifications/deliveries?instance_id={webhook_target_id}"
            )
            assert d_resp.status_code == 200
            deliveries = d_resp.json()
            assert len(deliveries) == 1
            failed_deliv = deliveries[0]
            assert failed_deliv["status"] == "retrying"
            assert failed_deliv["attempt_count"] == 1
            assert "webhook-secret-xyz" not in (failed_deliv["error_message"] or "")

            # Recover webhook and manually retry -> delivered (SC-006)
            state["fail_webhook"] = False
            retry_resp = await client.post(
                f"/api/v1/notifications/deliveries/{failed_deliv['delivery_id']}/retry"
            )
            assert retry_resp.status_code == 200
            assert retry_resp.json()["status"] == "delivered"
            assert len(webhook_calls) == 1
            assert webhook_calls[0]["trigger"] == "on_import"
            assert webhook_calls[0]["is_upgrade"] is False

            # --- Q4: Upgrade emits ONLY on_upgrade (not on_import) ---
            async with app.state.db.session() as session:
                await app.state.import_service.record_history_event(
                    session,
                    media_type="movies",
                    event_type="upgraded",
                    release_title="Inception.2010.2160p.REMUX",
                    destination_path="/data/movies/Inception (2010)/Inception.2160p.mkv",
                )
                await session.commit()
            await app.state.notification_service.flush_pending()
            assert len(webhook_calls) == 2
            assert webhook_calls[1]["trigger"] == "on_upgrade"
            assert webhook_calls[1]["is_upgrade"] is True

            # --- SC-002: 20 music tracks -> 1 Plex scan (mapped path) & 1 Navidrome scan ---
            async with app.state.db.session() as session:
                for track in range(1, 21):
                    await app.state.import_service.record_history_event(
                        session,
                        media_type="music",
                        event_type="imported",
                        release_title=f"Artist - Album - Track {track:02d}",
                        destination_path=f"/data/music/Artist/Album/{track:02d}.flac",
                    )
                await session.commit()
            await app.state.notification_service.flush_pending()
            assert len(plex_calls) == 1
            assert "path=%2Fmusic%2FArtist%2FAlbum" in plex_calls[0]
            assert len(navidrome_calls) == 1

            # --- SC-005: 3rd-party plugin receives on_manual_interaction_required ---
            async with app.state.db.session() as session:
                td = TrackedDownload(
                    media_type="movies",
                    client_instance_id=None,
                    client_name="qBittorrent",
                    external_download_id="ext-99",
                    protocol="torrent",
                    release_title="Ambiguous.Release.2024",
                    status="completed",
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(td)
                await session.commit()
                dl_id = td.download_id

            await app.state.import_service.set_download_blocked_status(
                dl_id,
                status="manual_import_required",
                warning="Multiple candidate files require manual mapping",
            )
            await app.state.notification_service.flush_pending()
            assert len(_CustomThirdPartyPlugin.received) == 1
            assert _CustomThirdPartyPlugin.received[0][0] == "on_manual_interaction_required"

            # --- Q5: Edge-triggered health issue -> repeat suppressed -> restored ---
            class _ToggleCheck:
                check_key = "test.e2e_health"
                source = "test"
                media_type = "core"
                severity: HealthSeverity = "error"

                async def run(self) -> HealthCheckOutcome:
                    return HealthCheckOutcome(
                        check_key=self.check_key,
                        source=self.source,
                        media_type=self.media_type,
                        severity=self.severity,
                        code="TEST",
                        message=f"Health is {self.severity}",
                        remediation="",
                    )

            chk = _ToggleCheck()
            app.state.health_service.register(chk)
            before_health_cnt = len(webhook_calls)

            await app.state.health_service.run_all()
            await app.state.health_service.run_all()  # repeat error suppressed
            chk.severity = "ok"
            await app.state.health_service.run_all()
            await app.state.notification_service.flush_pending()

            health_events = [
                w["trigger"]
                for w in webhook_calls[before_health_cnt:]
                if w.get("health_check_key") == "test.e2e_health"
            ]
            assert health_events == ["on_health_issue", "on_health_restored"]


@pytest.mark.asyncio
async def test_postgres_0006_notifications_migration_if_configured(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not configured")
    cfg = InstanceConfig(
        data_dir=tmp_path,
        database_url=pg_url,
        db_schema="mh_notif_test",
        enabled_media_types="movies",
        auth_mode="none",
    )
    app = create_app(cfg)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/v1/notifications/catalog")
            assert resp.status_code == 200
            assert len(resp.json()) >= 12
    await asyncio.sleep(0)
