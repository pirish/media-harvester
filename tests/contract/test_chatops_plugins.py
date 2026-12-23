"""Contract & protocol tests for Telegram, WhatsApp & IRC notification plugins (`T008`)."""

from __future__ import annotations

import asyncio
import base64
import json
import ssl
from pathlib import Path
from typing import Any

import httpx
import pytest
import structlog

from media_harvester.core.chatops.irc_client import (
    MAX_IRC_LINE_BYTES,
    IrcClient,
    IrcConnectionConfig,
    split_irc_text,
)
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import NotificationEvent, NotificationItemSummary
from media_harvester.core.notifications.plugins.chatops import (
    IrcConfig,
    IrcNotificationPlugin,
    TelegramConfig,
    TelegramNotificationPlugin,
    WhatsAppConfig,
    WhatsAppNotificationPlugin,
)
from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance


class FakeIrcServer:
    """In-memory async IRC/IRCv3 test server supporting CAP, SASL PLAIN, NickServ & PRIVMSG."""

    def __init__(
        self,
        *,
        expected_sasl_user: str | None = None,
        expected_sasl_pass: str | None = None,
        collide_nick_once: bool = False,
        scripted_inbound: list[str] | None = None,
    ) -> None:
        self.expected_sasl_user = expected_sasl_user
        self.expected_sasl_pass = expected_sasl_pass
        self.collide_nick_once = collide_nick_once
        self.scripted_inbound = list(scripted_inbound or [])
        self.received_lines: list[str] = []
        self._server: asyncio.Server | None = None
        self.port: int = 0
        self._collided = False

    async def __aenter__(self) -> FakeIrcServer:
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", 0)
        sock = self._server.sockets[0]
        self.port = int(sock.getsockname()[1])
        return self

    async def __aexit__(self, *_args: object) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def stream_factory(
        self, _host: str, _port: int, _ssl_ctx: ssl.SSLContext | None
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
        return await asyncio.open_connection("127.0.0.1", self.port)

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        nick = "bot"
        welcomed = False
        try:
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                self.received_lines.append(line)

                if line.startswith("CAP LS"):
                    writer.write(b":fake.irc CAP * LS :sasl account-tag message-tags\r\n")
                    await writer.drain()
                elif line.startswith("CAP REQ"):
                    caps = line.split(":", 1)[-1]
                    writer.write(f":fake.irc CAP * ACK :{caps}\r\n".encode())
                    await writer.drain()
                elif line == "AUTHENTICATE PLAIN":
                    writer.write(b"AUTHENTICATE +\r\n")
                    await writer.drain()
                elif line.startswith("AUTHENTICATE "):
                    b64 = line.split(" ", 1)[1]
                    decoded = base64.b64decode(b64).decode("utf-8", errors="replace")
                    parts = decoded.split("\x00")
                    user = parts[1] if len(parts) > 1 else ""
                    pw = parts[2] if len(parts) > 2 else ""
                    if (
                        self.expected_sasl_user is not None
                        and (user != self.expected_sasl_user or pw != self.expected_sasl_pass)
                    ):
                        writer.write(b":fake.irc 904 * :SASL authentication failed\r\n")
                    else:
                        writer.write(b":fake.irc 903 * :SASL authentication successful\r\n")
                    await writer.drain()
                elif line.startswith("NICK "):
                    req_nick = line.split(" ", 1)[1].strip()
                    if self.collide_nick_once and not self._collided:
                        self._collided = True
                        writer.write(
                            f":fake.irc 433 * {req_nick} :Nickname is already in use\r\n".encode()
                        )
                        await writer.drain()
                    else:
                        nick = req_nick
                elif line.startswith("CAP END"):
                    if not welcomed:
                        welcomed = True
                        writer.write(f":fake.irc 001 {nick} :Welcome to FakeIRC\r\n".encode())
                        await writer.drain()
                elif line.startswith("JOIN "):
                    if self.scripted_inbound:
                        for inbound in self.scripted_inbound:
                            writer.write((inbound + "\r\n").encode())
                        self.scripted_inbound.clear()
                        await writer.drain()
                elif line.startswith("QUIT"):
                    break
        finally:
            writer.close()
            await writer.wait_closed()


@pytest.mark.asyncio
async def test_telegram_plugin_contract_compliance(tmp_path: Path) -> None:
    sent_bodies: list[dict[str, Any]] = []

    def _tg_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "harvester_bot"}})
        if request.url.path.endswith("/sendMessage"):
            sent_bodies.append(json.loads(request.content.decode()))
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})
        return httpx.Response(404)

    await assert_plugin_contract_compliance(
        TelegramNotificationPlugin,
        valid_settings={
            "bot_token": "999999:SUPER-SECRET-TG-TOKEN",
            "chat_id": "123456789",
            "parse_mode": "HTML",
            "enable_commands": True,
            "command_transport": "polling",
        },
        invalid_settings={
            "bot_token": "999999:TOKEN",
            "chat_id": "123456789",
            "enable_commands": True,
            "command_transport": "webhook",
            # Missing required webhook_secret_token!
        },
        tmp_path=tmp_path,
        mock_transport=httpx.MockTransport(_tg_handler),
    )
    assert sent_bodies
    assert "SUPER-SECRET-TG-TOKEN" not in json.dumps(sent_bodies)


@pytest.mark.asyncio
async def test_whatsapp_cloud_api_and_bridge_presets_contract(tmp_path: Path) -> None:
    calls: list[tuple[str, dict[str, str], dict[str, Any]]] = []

    def _wa_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode()) if request.content else {}
        calls.append((str(request.url), dict(request.headers), body))
        return httpx.Response(200, json={"messages": [{"id": "wamid.1"}]})

    # 1. Meta Cloud API (with blank hidden bridge_base_url simulating DynamicPluginForm `I1`)
    await assert_plugin_contract_compliance(
        WhatsAppNotificationPlugin,
        valid_settings={
            "provider_mode": "cloud_api",
            "phone_number_id": "104555999",
            "access_token": "EAAG-SECRET-META-TOKEN",
            "recipient_phone": "+15551234567",
            "bridge_base_url": "",  # Hidden form field submits "" -> MUST NOT fail!
            "enable_commands": False,
        },
        invalid_settings={
            "provider_mode": "cloud_api",
            "phone_number_id": "",
            "recipient_phone": "bad",
        },
        tmp_path=tmp_path,
        mock_transport=httpx.MockTransport(_wa_handler),
    )
    assert any("/104555999/messages" in u for u, _, _ in calls)

    # 2. All 3 Self-Hosted Bridge presets: WAHA, Evolution API, and Generic JSON Bridge
    plugin = WhatsAppNotificationPlugin()
    ev = NotificationEvent(
        trigger="on_import",
        media_type="movies",
        item_summary=NotificationItemSummary(title="Dune", year=2021),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_wa_handler)) as client:
        ctx = PluginContext(
            instance_id="wa-bridge",
            plugin_id="notifications.whatsapp",
            http_client=client,
            logger=structlog.get_logger("test.wa"),
        )
        for preset, expected_path in (
            ("waha", "/api/sendText"),
            ("evolution", "/message/sendText/homelab"),
            ("generic", "http://bridge.local/hook"),
        ):
            calls.clear()
            cfg = WhatsAppConfig.model_validate(
                {
                    "provider_mode": "bridge",
                    "bridge_preset": preset,
                    "bridge_base_url": (
                        "http://bridge.local/hook" if preset == "generic" else "http://bridge.local"
                    ),
                    "bridge_session": "homelab",
                    "bridge_api_key": "bridge-secret-key",
                    "bridge_recipient": "+15557654321",
                }
            )
            res = await plugin.send_event(cfg, ctx, ev)
            assert res["ok"] is True
            assert len(calls) == 1
            assert expected_path in calls[0][0]

        # 3. Meta Cloud API with optional pre-approved Message Template (FR-004 24h window)
        calls.clear()
        tpl_cfg = WhatsAppConfig.model_validate(
            {
                "provider_mode": "cloud_api",
                "phone_number_id": "104555999",
                "access_token": "EAAG-SECRET-META-TOKEN",
                "recipient_phone": "+15551234567",
                "notification_template_name": "harvester_media_alert",
                "notification_template_language": "en_US",
                "notification_template_parameters": ["event_header", "summary_text"],
            }
        )
        tpl_res = await plugin.send_event(tpl_cfg, ctx, ev)
        assert tpl_res == {"ok": True, "mode": "cloud_api:template"}
        assert len(calls) == 1
        assert calls[0][2]["type"] == "template"
        assert calls[0][2]["template"]["name"] == "harvester_media_alert"
        assert calls[0][2]["template"]["language"] == {"code": "en_US"}
        params = calls[0][2]["template"]["components"][0]["parameters"]
        assert len(params) == 2
        assert "Dune (2021)" in params[1]["text"]

        # Interactive replies in Cloud API mode STILL use free-form text (inside 24h window)
        calls.clear()
        reply_res = await plugin.send_chat_message(
            tpl_cfg, ctx, recipient="+15551234567", text="Queue is empty."
        )
        assert reply_res == {"ok": True, "mode": "cloud_api"}
        assert calls[0][2]["type"] == "text"
        assert calls[0][2]["text"]["body"] == "Queue is empty."

        # Invalid template parameter key rejected by validator
        with pytest.raises(ValueError, match="Invalid notification_template_parameters"):
            WhatsAppConfig.model_validate(
                {
                    "provider_mode": "cloud_api",
                    "phone_number_id": "104555999",
                    "access_token": "EAAG-TOKEN",
                    "recipient_phone": "+15551234567",
                    "notification_template_name": "harvester_media_alert",
                    "notification_template_parameters": ["not_a_real_key"],
                }
            )


@pytest.mark.asyncio
async def test_irc_plugin_contract_sasl_nick_collision_splitting_and_crlf(tmp_path: Path) -> None:
    async with FakeIrcServer(
        expected_sasl_user="harvester",
        expected_sasl_pass="IRC-SASL-SECRET-99",
        collide_nick_once=True,
    ) as fake_irc:
        IrcNotificationPlugin.configure_runtime_hooks(stream_factory=fake_irc.stream_factory)
        try:
            await assert_plugin_contract_compliance(
                IrcNotificationPlugin,
                valid_settings={
                    "server_host": "127.0.0.1",
                    "server_port": fake_irc.port,
                    "use_tls": False,
                    "nickname": "HarvesterBot",
                    "auth_method": "sasl_plain",
                    "sasl_username": "harvester",
                    "sasl_password": "IRC-SASL-SECRET-99",
                    "default_target": "#media-alerts",
                    "flood_delay_seconds": 0.0,
                },
                invalid_settings={
                    "server_host": "irc.example.com\r\nQUIT :injected",
                    "default_target": "#alerts",
                },
                tmp_path=tmp_path,
            )
            assert any("AUTHENTICATE PLAIN" in ln for ln in fake_irc.received_lines)
            assert any("NICK HarvesterBot_1" in ln for ln in fake_irc.received_lines)
            assert any("PRIVMSG #media-alerts :" in ln for ln in fake_irc.received_lines)
            assert "IRC-SASL-SECRET-99" not in redact_string("err IRC-SASL-SECRET-99")
        finally:
            IrcNotificationPlugin.configure_runtime_hooks(
                session_resolver=None, stream_factory=None
            )

    # Verify 400-byte UTF-8 line splitting & CRLF stripping
    long_msg = "Movie " + ("word " * 120) + "\r\nQUIT :evil"
    split = split_irc_text(long_msg)
    assert len(split) >= 2
    assert all(len(s.encode("utf-8")) <= MAX_IRC_LINE_BYTES for s in split)
    assert all("\r" not in s and "\n" not in s for s in split)

    # Verify NickServ auth path
    async with FakeIrcServer() as fake_ns:
        irc_client = IrcClient(
            IrcConnectionConfig(
                host="127.0.0.1",
                port=fake_ns.port,
                use_tls=False,
                nickname="NsBot",
                auth_method="nickserv",
                nickserv_password="NS-PASSWORD-77",
                channels=("#ops:chankey",),
                flood_delay_seconds=0.0,
            ),
            stream_factory=fake_ns.stream_factory,
        )
        await irc_client.connect()
        await irc_client.send_text("#ops", "Hello from NickServ bot")
        await irc_client.close()
    assert any(
        "PRIVMSG NickServ :IDENTIFY NS-PASSWORD-77" in ln for ln in fake_ns.received_lines
    )
    assert any("JOIN #ops chankey" in ln for ln in fake_ns.received_lines)


def test_telegram_and_irc_config_validators() -> None:
    with pytest.raises(ValueError):
        TelegramConfig(
            bot_token="123:abc",
            chat_id="1",
            enable_commands=True,
            command_transport="webhook",
        )
    with pytest.raises(ValueError):
        IrcConfig(
            server_host="irc.local",
            default_target="#ops",
            auth_method="nickserv",
        )
