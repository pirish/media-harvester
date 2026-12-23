"""Contract tests for all 16 built-in notification and media server refresh plugins."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import stat
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import httpx
import pytest
import structlog

from media_harvester.core.logging import get_secret_registry, redact_string
from media_harvester.core.notifications.models import (
    NotificationEvent,
    NotificationItemSummary,
    NotificationReleaseSummary,
)
from media_harvester.core.notifications.plugins import (
    AudiobookshelfNotificationPlugin,
    CustomScriptNotificationPlugin,
    DiscordNotificationPlugin,
    GotifyNotificationPlugin,
    IrcNotificationPlugin,
    JellyfinEmbyNotificationPlugin,
    KavitaNotificationPlugin,
    KomgaNotificationPlugin,
    MediaCronPushNotificationPlugin,
    NavidromeNotificationPlugin,
    NtfyNotificationPlugin,
    PlexNotificationPlugin,
    SmtpEmailNotificationPlugin,
    TelegramNotificationPlugin,
    WebhookNotificationPlugin,
    WhatsAppNotificationPlugin,
)
from media_harvester.core.notifications.plugins.media_servers import (
    AudiobookshelfNotificationConfig,
    JellyfinEmbyNotificationConfig,
    KavitaNotificationConfig,
    KomgaNotificationConfig,
    NavidromeNotificationConfig,
    PlexNotificationConfig,
)
from media_harvester.core.notifications.plugins.messaging import (
    CustomScriptNotificationConfig,
    DiscordNotificationConfig,
    GotifyNotificationConfig,
    NtfyNotificationConfig,
    SmtpEmailNotificationConfig,
    WebhookNotificationConfig,
)
from media_harvester.core.plugins.builtins import BUILTIN_NOTIFICATION_PLUGIN_IDS
from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.schema import get_secret_field_names


def _sample_event(
    *,
    media_type: str = "movies",
    trigger: Any = "on_import",
    folder: str = "/media/movies/Dune (2021)",
    file_path: str = "/media/movies/Dune (2021)/Dune (2021).mkv",
) -> NotificationEvent:
    return NotificationEvent(
        trigger=trigger,
        media_type=media_type,
        item_summary=NotificationItemSummary(item_id="item-1", title="Dune", year=2021),
        release_summary=NotificationReleaseSummary(
            release_title="Dune.2021.2160p.REMUX",
            quality_id="remux-2160p",
            quality_title="Remux-2160p",
        ),
        file_paths=[file_path],
        folder_paths=[folder],
        tags=["4k"],
        message="Imported Dune (2021)",
    )


def _make_ctx(transport: httpx.AsyncBaseTransport, plugin_id: str) -> PluginContext:
    client = httpx.AsyncClient(transport=transport)
    return PluginContext(
        instance_id="test-instance",
        plugin_id=plugin_id,
        http_client=client,
        logger=structlog.get_logger("test.plugin"),
    )


def test_all_12_builtin_plugins_registered_and_debounce_defaults_q1_q3() -> None:
    expected = {
        "notifications.plex",
        "notifications.jellyfin_emby",
        "notifications.navidrome",
        "notifications.audiobookshelf",
        "notifications.kavita",
        "notifications.komga",
        "notifications.webhook",
        "notifications.discord",
        "notifications.ntfy",
        "notifications.gotify",
        "notifications.smtp",
        "notifications.custom_script",
        "notifications.telegram",
        "notifications.whatsapp",
        "notifications.irc",
        "notifications.media_cron",
    }
    assert expected == BUILTIN_NOTIFICATION_PLUGIN_IDS

    # Q3 debounce defaults
    for cls in (
        PlexNotificationPlugin,
        JellyfinEmbyNotificationPlugin,
        NavidromeNotificationPlugin,
        AudiobookshelfNotificationPlugin,
        KavitaNotificationPlugin,
        KomgaNotificationPlugin,
        DiscordNotificationPlugin,
        NtfyNotificationPlugin,
        GotifyNotificationPlugin,
        SmtpEmailNotificationPlugin,
        TelegramNotificationPlugin,
        WhatsAppNotificationPlugin,
        IrcNotificationPlugin,
    ):
        assert cls.default_debounce_seconds == 5.0

    assert WebhookNotificationPlugin.default_debounce_seconds == 0.0
    assert CustomScriptNotificationPlugin.default_debounce_seconds == 0.0
    assert MediaCronPushNotificationPlugin.default_debounce_seconds == 0.0
    assert MediaCronPushNotificationPlugin.requires_admin is True
    assert CustomScriptNotificationPlugin.requires_admin is True


@pytest.mark.asyncio
async def test_plex_plugin_targeted_section_refresh() -> None:
    calls: list[tuple[str, str, dict[str, str]]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url), dict(request.headers)))
        if request.url.path == "/library/sections":
            return httpx.Response(
                200,
                json={
                    "MediaContainer": {
                        "Directory": [
                            {"key": "1", "Location": [{"path": "/media/movies"}]},
                            {"key": "2", "Location": [{"path": "/media/tv"}]},
                        ]
                    }
                },
            )
        if request.url.path == "/library/sections/1/refresh":
            return httpx.Response(200, text="")
        return httpx.Response(404)

    plugin = PlexNotificationPlugin()
    cfg = PlexNotificationConfig.model_validate(
        {"base_url": "http://plex.local:32400", "plex_token": "super-secret-plex-token"}
    )
    assert "plex_token" in get_secret_field_names(PlexNotificationConfig)

    ctx = _make_ctx(httpx.MockTransport(_handler), plugin.metadata.plugin_id)
    async with ctx.http_client:
        test_res = await plugin.test_connection(cfg, ctx)
        assert test_res.ok is True
        assert "2 library section" in test_res.message

        res = await plugin.send_event(cfg, ctx, _sample_event())
        assert res["refreshed_sections"] == ["1"]

    refresh_calls = [c for c in calls if "/library/sections/1/refresh" in c[1]]
    assert len(refresh_calls) == 1
    assert "path=%2Fmedia%2Fmovies%2FDune" in refresh_calls[0][1]
    assert refresh_calls[0][2]["x-plex-token"] == "super-secret-plex-token"


@pytest.mark.asyncio
async def test_jellyfin_emby_plugin_media_updated() -> None:
    posted: list[dict[str, Any]] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-emby-token"] == "jf-secret-key"
        if request.url.path == "/System/Info":
            return httpx.Response(200, json={"ServerName": "HomelabJF", "Version": "10.9.11"})
        if request.url.path == "/Library/Media/Updated":
            posted.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(204)
        return httpx.Response(404)

    plugin = JellyfinEmbyNotificationPlugin()
    cfg = JellyfinEmbyNotificationConfig.model_validate(
        {
            "server_flavor": "jellyfin",
            "base_url": "http://jellyfin.local:8096",
            "api_key": "jf-secret-key",
        }
    )
    ctx = _make_ctx(httpx.MockTransport(_handler), plugin.metadata.plugin_id)
    async with ctx.http_client:
        test_res = await plugin.test_connection(cfg, ctx)
        assert test_res.ok is True
        assert "HomelabJF" in test_res.message

        await plugin.send_event(cfg, ctx, _sample_event(trigger="on_upgrade"))
        assert posted[0]["Updates"][0]["UpdateType"] == "Modified"


@pytest.mark.asyncio
async def test_navidrome_subsonic_salted_md5_scan() -> None:
    seen_paths: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        salt = request.url.params["s"]
        token = request.url.params["t"]
        expected = hashlib.md5(f"navi-pass{salt}".encode()).hexdigest()
        assert token == expected
        assert request.url.params["u"] == "admin"
        if request.url.path == "/rest/ping.view":
            return httpx.Response(
                200, json={"subsonic-response": {"status": "ok", "serverVersion": "0.52.5"}}
            )
        if request.url.path == "/rest/startScan.view":
            return httpx.Response(
                200,
                json={"subsonic-response": {"status": "ok", "scanStatus": {"scanning": True}}},
            )
        return httpx.Response(404)

    plugin = NavidromeNotificationPlugin()
    cfg = NavidromeNotificationConfig.model_validate(
        {"base_url": "http://navidrome.local:4533", "username": "admin", "password": "navi-pass"}
    )
    ctx = _make_ctx(httpx.MockTransport(_handler), plugin.metadata.plugin_id)
    async with ctx.http_client:
        assert (await plugin.test_connection(cfg, ctx)).ok is True
        await plugin.send_event(cfg, ctx, _sample_event(media_type="music"))

    assert "/rest/startScan.view" in seen_paths


@pytest.mark.asyncio
async def test_audiobookshelf_kavita_komga_plugins() -> None:
    # 1. Audiobookshelf
    abs_scans: list[str] = []

    def _abs_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer abs-tok"
        if request.url.path == "/api/libraries":
            return httpx.Response(200, json={"libraries": [{"id": "lib-audio-1"}]})
        if request.url.path == "/api/libraries/lib-audio-1/scan":
            abs_scans.append("lib-audio-1")
            return httpx.Response(200, text="")
        return httpx.Response(404)

    abs_plugin = AudiobookshelfNotificationPlugin()
    abs_cfg = AudiobookshelfNotificationConfig.model_validate(
        {"base_url": "http://abs.local:13378", "api_token": "abs-tok"}
    )
    ctx = _make_ctx(httpx.MockTransport(_abs_handler), abs_plugin.metadata.plugin_id)
    async with ctx.http_client:
        assert (await abs_plugin.test_connection(abs_cfg, ctx)).ok is True
        await abs_plugin.send_event(abs_cfg, ctx, _sample_event(media_type="audiobooks"))
    assert abs_scans == ["lib-audio-1"]

    # 2. Kavita (JWT exchange + scan-folder)
    kavita_folders: list[str] = []

    def _kavita_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/Plugin/authenticate":
            assert request.url.params["apiKey"] == "kavita-key"
            return httpx.Response(200, json={"token": "jwt-123"})
        if request.url.path == "/api/Library/libraries":
            assert request.headers["authorization"] == "Bearer jwt-123"
            return httpx.Response(200, json=[{"id": 7, "name": "Books"}])
        if request.url.path == "/api/Library/scan-folder":
            body = json.loads(request.content.decode("utf-8"))
            kavita_folders.append(body["folderPath"])
            return httpx.Response(200, text="")
        return httpx.Response(404)

    kavita_plugin = KavitaNotificationPlugin()
    kavita_cfg = KavitaNotificationConfig.model_validate(
        {"base_url": "http://kavita.local:5000", "api_key": "kavita-key"}
    )
    ctx2 = _make_ctx(httpx.MockTransport(_kavita_handler), kavita_plugin.metadata.plugin_id)
    async with ctx2.http_client:
        assert (await kavita_plugin.test_connection(kavita_cfg, ctx2)).ok is True
        await kavita_plugin.send_event(
            kavita_cfg,
            ctx2,
            _sample_event(media_type="books", folder="/books/Frank Herbert/Dune"),
        )
    assert kavita_folders == ["/books/Frank Herbert/Dune"]

    # 3. Komga (X-API-Key)
    komga_scans: list[str] = []

    def _komga_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-api-key"] == "komga-key"
        if request.url.path == "/api/v1/libraries":
            return httpx.Response(200, json=[{"id": "k-lib-1"}])
        if request.url.path == "/api/v1/libraries/k-lib-1/scan":
            komga_scans.append("k-lib-1")
            return httpx.Response(202, text="")
        return httpx.Response(404)

    komga_plugin = KomgaNotificationPlugin()
    komga_cfg = KomgaNotificationConfig.model_validate(
        {"base_url": "http://komga.local:25600", "api_key": "komga-key"}
    )
    ctx3 = _make_ctx(httpx.MockTransport(_komga_handler), komga_plugin.metadata.plugin_id)
    async with ctx3.http_client:
        assert (await komga_plugin.test_connection(komga_cfg, ctx3)).ok is True
        await komga_plugin.send_event(komga_cfg, ctx3, _sample_event(media_type="books"))
    assert komga_scans == ["k-lib-1"]


@pytest.mark.asyncio
async def test_webhook_discord_ntfy_gotify_plugins_and_hmac() -> None:
    # 1. Generic Webhook + HMAC-SHA256
    captured_sig: list[tuple[bytes, str, str]] = []

    def _wh_handler(request: httpx.Request) -> httpx.Response:
        captured_sig.append(
            (
                request.content,
                request.headers.get("x-harvester-signature", ""),
                request.headers.get("x-custom", ""),
            )
        )
        return httpx.Response(200, text="ok")

    wh_plugin = WebhookNotificationPlugin()
    wh_cfg = WebhookNotificationConfig.model_validate(
        {
            "url": "https://hooks.example.com/ingest",
            "custom_headers": {"X-Custom": "val-1"},
            "hmac_secret": "hmac-top-secret",
        }
    )
    ctx = _make_ctx(httpx.MockTransport(_wh_handler), wh_plugin.metadata.plugin_id)
    async with ctx.http_client:
        assert (await wh_plugin.test_connection(wh_cfg, ctx)).ok is True
        await wh_plugin.send_event(wh_cfg, ctx, _sample_event())

    raw_body, sig, custom_hdr = captured_sig[-1]
    expected_sig = "sha256=" + hmac.new(b"hmac-top-secret", raw_body, hashlib.sha256).hexdigest()
    assert sig == expected_sig
    assert custom_hdr == "val-1"

    # 2. Discord
    discord_bodies: list[dict[str, Any]] = []

    def _discord_handler(request: httpx.Request) -> httpx.Response:
        discord_bodies.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(204)

    dc_plugin = DiscordNotificationPlugin()
    dc_cfg = DiscordNotificationConfig.model_validate(
        {"webhook_url": "https://discord.com/api/webhooks/123/secret-token"}
    )
    ctx_dc = _make_ctx(httpx.MockTransport(_discord_handler), dc_plugin.metadata.plugin_id)
    async with ctx_dc.http_client:
        assert (await dc_plugin.test_connection(dc_cfg, ctx_dc)).ok is True
        await dc_plugin.send_event(dc_cfg, ctx_dc, _sample_event())
    assert discord_bodies[-1]["embeds"][0]["title"].startswith("[MOVIES] Import")

    # 3. Ntfy
    ntfy_headers: list[dict[str, str]] = []

    def _ntfy_handler(request: httpx.Request) -> httpx.Response:
        ntfy_headers.append(dict(request.headers))
        return httpx.Response(200, json={"id": "msg1"})

    ntfy_plugin = NtfyNotificationPlugin()
    ntfy_cfg = NtfyNotificationConfig.model_validate(
        {
            "server_url": "https://ntfy.local",
            "topic": "media-alerts",
            "access_token": "tk_secret",
            "priority": "high",
            "tags": ["clapper"],
        }
    )
    ctx_ntfy = _make_ctx(httpx.MockTransport(_ntfy_handler), ntfy_plugin.metadata.plugin_id)
    async with ctx_ntfy.http_client:
        assert (await ntfy_plugin.test_connection(ntfy_cfg, ctx_ntfy)).ok is True
        await ntfy_plugin.send_event(ntfy_cfg, ctx_ntfy, _sample_event())
    assert ntfy_headers[-1]["authorization"] == "Bearer tk_secret"
    assert ntfy_headers[-1]["priority"] == "high"

    # 4. Gotify
    gotify_payloads: list[tuple[str, dict[str, Any]]] = []

    def _gotify_handler(request: httpx.Request) -> httpx.Response:
        gotify_payloads.append(
            (request.headers.get("x-gotify-key", ""), json.loads(request.content.decode("utf-8")))
        )
        return httpx.Response(200, json={"id": 42})

    gotify_plugin = GotifyNotificationPlugin()
    gotify_cfg = GotifyNotificationConfig.model_validate(
        {"server_url": "http://gotify.local", "app_token": "A_secret_gotify", "priority": 7}
    )
    ctx_g = _make_ctx(httpx.MockTransport(_gotify_handler), gotify_plugin.metadata.plugin_id)
    async with ctx_g.http_client:
        assert (await gotify_plugin.test_connection(gotify_cfg, ctx_g)).ok is True
        await gotify_plugin.send_event(gotify_cfg, ctx_g, _sample_event())
    assert gotify_payloads[-1][0] == "A_secret_gotify"
    assert gotify_payloads[-1][1]["priority"] == 7


@pytest.mark.asyncio
async def test_smtp_email_plugin_mocked_smtplib() -> None:
    plugin = SmtpEmailNotificationPlugin()
    cfg = SmtpEmailNotificationConfig.model_validate(
        {
            "host": "smtp.example.com",
            "port": 587,
            "security": "starttls",
            "username": "mailer",
            "password": "smtp-secret-password",
            "from_address": "harvester@example.com",
            "to_addresses": ["ops@example.com"],
        }
    )
    mock_smtp = MagicMock()
    mock_smtp.__enter__.return_value = mock_smtp

    ctx = _make_ctx(httpx.MockTransport(lambda _r: httpx.Response(200)), plugin.metadata.plugin_id)
    with patch("smtplib.SMTP", return_value=mock_smtp):
        async with ctx.http_client:
            res = await plugin.test_connection(cfg, ctx)
            assert res.ok is True
            await plugin.send_event(cfg, ctx, _sample_event())

    assert mock_smtp.starttls.call_count == 2
    mock_smtp.login.assert_called_with("mailer", "smtp-secret-password")
    assert mock_smtp.send_message.call_count == 2


@pytest.mark.asyncio
async def test_custom_script_plugin_exec_no_shell_and_env_vars(tmp_path: Path) -> None:
    out_file = tmp_path / "env_dump.json"
    script = tmp_path / "notify_hook.py"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "data = {k: v for k, v in os.environ.items() if k.startswith('HARVESTER_')}\n"
        "data['argv'] = sys.argv[1:]\n"
        f"open({str(out_file)!r}, 'w').write(json.dumps(data))\n"
        "print('hook-ok')\n",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    plugin = CustomScriptNotificationPlugin()
    cfg = CustomScriptNotificationConfig(
        executable_path=str(script),
        arguments=["--flag", "$(echo should_not_expand)"],
        timeout_seconds=10.0,
    )
    ctx = _make_ctx(httpx.MockTransport(lambda _r: httpx.Response(200)), plugin.metadata.plugin_id)
    async with ctx.http_client:
        test_res = await plugin.test_connection(cfg, ctx)
        assert test_res.ok is True
        await plugin.send_event(cfg, ctx, _sample_event(media_type="books"))

    dumped = json.loads(out_file.read_text(encoding="utf-8"))
    assert dumped["HARVESTER_TRIGGER"] == "on_import"
    assert dumped["HARVESTER_MEDIA_TYPE"] == "books"
    assert dumped["HARVESTER_ITEM_TITLE"] == "Dune"
    # Verify shell=False: $(...) is passed literally as argv without shell evaluation!
    assert dumped["argv"] == ["--flag", "$(echo should_not_expand)"]

    # Timeout enforcement
    slow_script = tmp_path / "slow.py"
    slow_script.write_text("#!/usr/bin/env python3\nimport time; time.sleep(5)\n", encoding="utf-8")
    slow_script.chmod(slow_script.stat().st_mode | stat.S_IXUSR)
    slow_cfg = CustomScriptNotificationConfig(executable_path=str(slow_script), timeout_seconds=0.2)
    ctx_slow = _make_ctx(
        httpx.MockTransport(lambda _r: httpx.Response(200)),
        plugin.metadata.plugin_id,
    )
    async with ctx_slow.http_client:
        with pytest.raises(RuntimeError, match="timed out"):
            await plugin.send_event(slow_cfg, ctx_slow, _sample_event())


@pytest.mark.asyncio
async def test_secret_redaction_in_error_diagnostics() -> None:
    secret_val = "ultra-sensitive-token-999111"
    get_secret_registry().register(secret_val)

    def _failing_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Unauthorized token={secret_val}")

    plugin = GotifyNotificationPlugin()
    cfg = GotifyNotificationConfig.model_validate(
        {"server_url": "http://gotify.local", "app_token": secret_val}
    )
    ctx = _make_ctx(httpx.MockTransport(_failing_handler), plugin.metadata.plugin_id)
    async with ctx.http_client:
        res = await plugin.test_connection(cfg, ctx)
        assert res.ok is False
        assert secret_val not in res.message
        assert secret_val not in redact_string(res.message)
    assert os.path.sep in "/"
