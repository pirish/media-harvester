"""End-to-End Integration Tests for Telegram, WhatsApp & IRC ChatOps (`T022`)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.contract.test_chatops_plugins import FakeIrcServer

from media_harvester.core.app import create_app
from media_harvester.core.chatops.poller import TelegramPollingService
from media_harvester.core.config import InstanceConfig


def _sign_meta(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


@pytest.mark.asyncio
async def test_telegram_polling_inline_search_add_and_multiworker_lease_e2e(
    tmp_path: Path,
) -> None:
    """SC-001/002/003/006: Zero-port-forwarding Telegram polling + multi-worker lease."""
    tg_sent: list[dict[str, Any]] = []
    tg_callbacks_answered: list[dict[str, Any]] = []
    pending_updates: list[dict[str, Any]] = []

    def _mock_transport(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/getMe" in url:
            return httpx.Response(200, json={"ok": True, "result": {"username": "mh_ops_bot"}})
        if "/getUpdates" in url:
            batch = list(pending_updates)
            pending_updates.clear()
            return httpx.Response(200, json={"ok": True, "result": batch})
        if "/sendMessage" in url:
            tg_sent.append(json.loads(request.content.decode()))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": len(tg_sent)}})
        if "/answerCallbackQuery" in url:
            tg_callbacks_answered.append(json.loads(request.content.decode()))
            return httpx.Response(200, json={"ok": True})
        # TMDB lookup + movie detail mocks
        if "themoviedb.org" in url and "/search/movie" in url:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "id": 438631,
                            "title": "Dune",
                            "release_date": "2021-10-22",
                            "overview": "Paul Atreides arrives on Arrakis.",
                        }
                    ]
                },
            )
        if "themoviedb.org" in url and "/movie/438631" in url:
            return httpx.Response(
                200,
                json={
                    "id": 438631,
                    "imdb_id": "tt1160419",
                    "title": "Dune",
                    "original_title": "Dune",
                    "release_date": "2021-10-22",
                    "runtime": 155,
                    "overview": "Paul Atreides arrives on Arrakis.",
                    "status": "Released",
                    "genres": [{"name": "Science Fiction"}],
                    "alternative_titles": {"titles": []},
                    "release_dates": {"results": []},
                },
            )
        return httpx.Response(404)

    cfg = InstanceConfig(
        instance_id="tg-e2e",
        instance_name="Movies Home",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
        process_role="web",  # Keep background supervisor idle so we drive polls deterministically
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(_mock_transport)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # Configure TMDB provider + default root folder for Movies
        r_tmdb = await client.post(
            "/api/v1/plugins/instances",
            json={
                "plugin_id": "core.metadata.tmdb",
                "display_name": "TMDB",
                "settings": {"api_key": "tmdb-test-key"},
            },
        )
        assert r_tmdb.status_code == 201
        movies_dir = tmp_path / "movies_lib"
        movies_dir.mkdir()
        r_root = await client.post(
            "/api/v1/movies/root-folders",
            json={"path": str(movies_dir), "label": "Movies", "is_default": True},
        )
        assert r_root.status_code == 201

        # Create Telegram target with polling commands enabled
        r_tg = await client.post(
            "/api/v1/notifications/targets",
            json={
                "plugin_id": "notifications.telegram",
                "display_name": "Telegram Ops",
                "settings": {
                    "bot_token": "111:TG-POLL-SECRET",
                    "chat_id": "777001",
                    "enable_commands": True,
                    "command_transport": "polling",
                    "auto_search_on_add": True,
                },
            },
        )
        assert r_tg.status_code == 201
        tg_id = r_tg.json()["instance_id"]
        assert "TG-POLL-SECRET" not in r_tg.text

        # Authorize Telegram admin sender
        r_snd = await client.post(
            "/api/v1/chatops/senders",
            json={
                "instance_id": tg_id,
                "external_user_id": "777001",
                "display_label": "Owner Phone",
                "role": "admin",
            },
        )
        assert r_snd.status_code == 201

        # Poll 1: /search Dune (authorized) + /search books Dune (disabled domain)
        pending_updates.extend(
            [
                {
                    "update_id": 100,
                    "message": {
                        "from": {"id": 777001},
                        "chat": {"id": 777001, "type": "private"},
                        "text": "/search Dune",
                    },
                },
                {
                    "update_id": 101,
                    "message": {
                        "from": {"id": 777001},
                        "chat": {"id": 777001, "type": "private"},
                        "text": "/search books Dune",
                    },
                },
            ]
        )
        poller_a: TelegramPollingService = app.state.telegram_poller
        count = await poller_a.poll_instance_once(tg_id, timeout_override=1)
        assert count == 2
        assert len(tg_sent) == 2
        assert "Dune" in tg_sent[0]["text"]
        assert "reply_markup" in tg_sent[0]
        assert "not enabled" in tg_sent[1]["text"]

        # Multi-worker lease check: sibling worker B cannot double-poll while A holds active lease
        poller_b = TelegramPollingService(
            config=cfg,
            db=app.state.db,
            plugin_service=app.state.plugin_service,
            command_service=app.state.chatops_command_service,
            transport_provider=lambda: app.state.plugin_http_transport,
            worker_id="sibling-worker-b",
        )
        assert await poller_b.poll_instance_once(tg_id, timeout_override=1) == 0

        # Poll 2: User taps inline button "Add #1" -> adds Dune to Movies library!
        cb_data = tg_sent[0]["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
        pending_updates.append(
            {
                "update_id": 102,
                "callback_query": {
                    "id": "cbq-1",
                    "from": {"id": 777001},
                    "message": {"chat": {"id": 777001, "type": "private"}},
                    "data": cb_data,
                },
            }
        )
        assert await poller_a.poll_instance_once(tg_id, timeout_override=1) == 1
        assert len(tg_callbacks_answered) == 1
        assert "Added movie" in tg_sent[-1]["text"]

        movies = (await client.get("/api/v1/movies/library")).json()
        assert len(movies) == 1
        assert movies[0]["title"] == "Dune"

        # Poll 3: Unlisted sender in DM and callback -> zero outbound messages / callbacks, audited
        sent_before = len(tg_sent)
        cb_before = len(tg_callbacks_answered)
        pending_updates.extend(
            [
                {
                    "update_id": 103,
                    "message": {
                        "from": {"id": 999888},
                        "chat": {"id": 999888, "type": "private"},
                        "text": "/status",
                    },
                },
                {
                    "update_id": 104,
                    "callback_query": {
                        "id": "cbq-unlisted",
                        "from": {"id": 999888},
                        "message": {"chat": {"id": 999888, "type": "private"}},
                        "data": cb_data,
                    },
                },
            ]
        )
        assert await poller_a.poll_instance_once(tg_id, timeout_override=1) == 2
        assert len(tg_sent) == sent_before
        assert len(tg_callbacks_answered) == cb_before

        # Verify audit trail & zero raw token leaks (SC-007)
        audits = (await client.get("/api/v1/chatops/audit")).json()
        assert len(audits) == 5
        assert sum(1 for a in audits if a["status"] == "denied") == 2
        assert "TG-POLL-SECRET" not in json.dumps(audits)


@pytest.mark.asyncio
async def test_whatsapp_cloud_api_and_bridge_webhooks_hmac_and_dedup_e2e(tmp_path: Path) -> None:
    """SC-004, SC-005: WhatsApp Cloud API HMAC, WAHA/Evolution/Generic webhooks, replay dedup."""
    outbound_wa: list[dict[str, Any]] = []

    def _mock_wa(request: httpx.Request) -> httpx.Response:
        outbound_wa.append(json.loads(request.content.decode()))
        return httpx.Response(200, json={"ok": True})

    cfg = InstanceConfig(
        instance_id="wa-e2e",
        instance_name="Homelab Media",
        data_dir=tmp_path,
        enabled_media_types="movies",
        auth_mode="none",
        process_role="web",
    )
    app = create_app(cfg)
    app.state.plugin_http_transport = httpx.MockTransport(_mock_wa)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        # 1. Meta WhatsApp Cloud API target
        r_cloud = await client.post(
            "/api/v1/notifications/targets",
            json={
                "plugin_id": "notifications.whatsapp",
                "display_name": "WA Cloud",
                "settings": {
                    "provider_mode": "cloud_api",
                    "phone_number_id": "5550001",
                    "access_token": "META-SECRET-TOKEN",
                    "recipient_phone": "+15551234567",
                    "app_secret": "meta-hmac-secret",
                    "webhook_verify_token": "verify-me-123",
                    "enable_commands": True,
                },
            },
        )
        assert r_cloud.status_code == 201
        cloud_id = r_cloud.json()["instance_id"]

        await client.post(
            "/api/v1/chatops/senders",
            json={
                "instance_id": cloud_id,
                "external_user_id": "+15551234567",
                "display_label": "Alice WA",
                "role": "admin",
            },
        )

        # Meta GET challenge verification
        r_bad_ch = await client.get(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}",
            params={"hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "xyz"},
        )
        assert r_bad_ch.status_code == 403
        r_ok_ch = await client.get(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-me-123",
                "hub.challenge": "challenge-ok",
            },
        )
        assert r_ok_ch.status_code == 200
        assert r_ok_ch.text == "challenge-ok"

        # Unsigned POST -> 403
        cloud_payload = json.dumps(
            {
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "messages": [
                                        {
                                            "id": "wamid.dup1",
                                            "from": "15551234567",
                                            "type": "text",
                                            "text": {"body": "/status"},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            }
        ).encode()
        r_nosig = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}", content=cloud_payload
        )
        assert r_nosig.status_code == 403

        # Valid HMAC POST executes once; exact replay is deduplicated (SC-005)
        sig = _sign_meta("meta-hmac-secret", cloud_payload)
        r_ok1 = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}",
            content=cloud_payload,
            headers={"X-Hub-Signature-256": sig},
        )
        assert r_ok1.status_code == 200
        assert len(outbound_wa) == 1
        assert "[Homelab Media]" in outbound_wa[0]["text"]["body"]

        r_replay = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}",
            content=cloud_payload,
            headers={"X-Hub-Signature-256": sig},
        )
        assert r_replay.status_code == 200
        assert len(outbound_wa) == 1  # Zero duplicate replies!

        # Valid HMAC POST from unlisted number -> silently dropped (zero outbound reply, audited)
        unlisted_payload = json.dumps(
            {
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "messages": [
                                        {
                                            "id": "wamid.stranger1",
                                            "from": "15550009999",
                                            "type": "text",
                                            "text": {"body": "/status"},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            }
        ).encode()
        r_unlisted = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{cloud_id}",
            content=unlisted_payload,
            headers={"X-Hub-Signature-256": _sign_meta("meta-hmac-secret", unlisted_payload)},
        )
        assert r_unlisted.status_code == 200
        assert len(outbound_wa) == 1  # Still only the 1 authorized reply; zero reply to stranger!

        # 2. WAHA self-hosted bridge webhook (ignores fromMe=true, handles /queue)
        r_waha = await client.post(
            "/api/v1/notifications/targets",
            json={
                "plugin_id": "notifications.whatsapp",
                "display_name": "WAHA Bridge",
                "settings": {
                    "provider_mode": "bridge",
                    "bridge_preset": "waha",
                    "bridge_base_url": "http://waha.local:3000",
                    "bridge_recipient": "+15559998888",
                    "bridge_webhook_secret": "waha-sec",
                    "enable_commands": True,
                },
            },
        )
        assert r_waha.status_code == 201
        waha_id = r_waha.json()["instance_id"]
        await client.post(
            "/api/v1/chatops/senders",
            json={
                "instance_id": waha_id,
                "external_user_id": "+15559998888",
                "role": "readonly",
            },
        )

        # Echo message (fromMe=true) is ignored
        r_echo = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{waha_id}",
            json={
                "event": "message",
                "payload": {
                    "id": "m-echo",
                    "from": "15559998888@c.us",
                    "fromMe": True,
                    "body": "/queue",
                },
            },
            headers={"X-Harvester-Webhook-Secret": "waha-sec"},
        )
        assert r_echo.status_code == 200
        assert r_echo.json()["processed"] == 0

        # Real user /queue succeeds
        outbound_wa.clear()
        r_q = await client.post(
            f"/api/v1/chatops/webhooks/whatsapp/{waha_id}",
            json={
                "event": "message",
                "payload": {
                    "id": "m-real",
                    "from": "15559998888@c.us",
                    "fromMe": False,
                    "body": "/queue",
                },
            },
            headers={"X-Harvester-Webhook-Secret": "waha-sec"},
        )
        assert r_q.status_code == 200
        assert len(outbound_wa) == 1
        assert "Download queue is empty" in outbound_wa[0]["text"]


@pytest.mark.asyncio
async def test_irc_persistent_bot_and_shared_config_sync_all_three_plugins_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SC-003, SC-007, U1: Persistent IRC bot commands + Shared Config Sync for TG, WA, IRC."""
    monkeypatch.setenv("SYNC_TG_TOKEN", "777:SYNC-TG-SECRET")
    monkeypatch.setenv("SYNC_WA_KEY", "SYNC-WA-API-KEY")
    monkeypatch.setenv("SYNC_IRC_PW", "SYNC-IRC-SASL-PW")

    async with FakeIrcServer(
        expected_sasl_user="harvester",
        expected_sasl_pass="SYNC-IRC-SASL-PW",
        scripted_inbound=[
            "@account=alice;msgid=irc-1 :alice!a@home PRIVMSG #media-ops :casual channel chat",
            "@account=alice;msgid=irc-2 :alice!a@home PRIVMSG #media-ops :!status",
            "@msgid=irc-3 :stranger!x@net PRIVMSG #media-ops :!rss",
        ],
    ) as fake_irc:
        manifest = tmp_path / "shared-infra.yaml"
        manifest.write_text(
            f"""
version: 1
on_missing: disable
notifications:
  - sync_id: fleet-telegram
    plugin_id: notifications.telegram
    display_name: "Fleet Telegram"
    settings:
      bot_token: "${{SYNC_TG_TOKEN}}"
      chat_id: "555111"
      enable_commands: false
  - sync_id: fleet-whatsapp
    plugin_id: notifications.whatsapp
    display_name: "Fleet WhatsApp"
    settings:
      provider_mode: "bridge"
      bridge_preset: "evolution"
      bridge_base_url: "http://evo.local:8080"
      bridge_api_key: "${{SYNC_WA_KEY}}"
      bridge_recipient: "+15550001111"
      enable_commands: false
  - sync_id: fleet-irc
    plugin_id: notifications.irc
    display_name: "Fleet IRC"
    settings:
      server_host: "127.0.0.1"
      server_port: {fake_irc.port}
      use_tls: false
      nickname: "HarvesterBot"
      auth_method: "sasl_plain"
      sasl_username: "harvester"
      sasl_password: "${{SYNC_IRC_PW}}"
      default_target: "#media-ops"
      channels: ["#media-ops"]
      enable_commands: true
      command_prefix: "!"
      flood_delay_seconds: 0.0
""",
            encoding="utf-8",
        )

        cfg = InstanceConfig(
            instance_id="irc-sync-e2e",
            instance_name="Fleet Node 1",
            data_dir=tmp_path / "data",
            enabled_media_types="movies",
            auth_mode="none",
            process_role="web",  # Drive IRC bot session explicitly for deterministic assertions
            shared_config_source=str(manifest),
        )
        app = create_app(cfg)
        app.state.irc_stream_factory = fake_irc.stream_factory

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            # Shared Config Sync reconciled all 3 plugins cleanly with zero raw secret leakage
            sync_status = (await client.get("/api/v1/fleet/sync/status")).json()
            assert sync_status["last_run"]["status"] == "succeeded"
            assert sync_status["last_run"]["created_count"] == 3

            targets = (await client.get("/api/v1/notifications/targets")).json()
            assert len(targets) == 3
            serialized = json.dumps(targets)
            assert "SYNC-TG-SECRET" not in serialized
            assert "SYNC-WA-API-KEY" not in serialized
            assert "SYNC-IRC-SASL-PW" not in serialized

            irc_target = next(t for t in targets if t["plugin_id"] == "notifications.irc")
            irc_id = irc_target["instance_id"]

            # Authorize IRC SASL account `account:alice`
            r_snd = await client.post(
                "/api/v1/chatops/senders",
                json={
                    "instance_id": irc_id,
                    "external_user_id": "account:alice",
                    "allowed_chat_id": "#media-ops",
                    "display_label": "Alice IRC",
                    "role": "admin",
                },
            )
            assert r_snd.status_code == 201

            # Run persistent IRC bot session over scripted inbound channel messages
            processed = await app.state.irc_bot_service.run_instance_session(
                irc_id, max_messages=3
            )
            assert processed == 3
            # Reply sent for Alice's !status, zero reply for casual chat or stranger's !rss
            privmsgs = [
                ln for ln in fake_irc.received_lines if ln.startswith("PRIVMSG #media-ops :")
            ]
            assert any("[Fleet Node 1]" in ln for ln in privmsgs)
            assert not any("Unauthorized" in ln for ln in privmsgs)

            audits = (await client.get("/api/v1/chatops/audit?platform=irc")).json()
            statuses = {a["status"] for a in audits}
            assert "succeeded" in statuses
            assert "denied" in statuses


@pytest.mark.asyncio
async def test_postgres_0008_chatops_migration_if_configured(tmp_path: Path) -> None:
    pg_url = os.environ.get("HARVESTER_TEST_POSTGRES_URL")
    if not pg_url:
        pytest.skip("HARVESTER_TEST_POSTGRES_URL not configured")
    app = create_app(
        InstanceConfig(
            instance_id="pg-chatops-013",
            data_dir=tmp_path,
            database_url=pg_url,
            db_schema="mh_chatops_013_test",
            enabled_media_types="movies",
            auth_mode="none",
        )
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        resp = await client.get("/api/v1/chatops/status")
        assert resp.status_code == 200
