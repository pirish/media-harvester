"""Contract tests for built-in `notifications.media_cron` push trigger plugin (`T016`)."""

from __future__ import annotations

import json
import stat
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
import structlog

from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import NotificationEvent
from media_harvester.core.notifications.plugins.media_cron import (
    MediaCronPushConfig,
    MediaCronPushNotificationPlugin,
    sign_media_cron_webhook,
)
from media_harvester.core.plugins.contracts import PluginContext
from media_harvester.core.plugins.testing import assert_plugin_contract_compliance


@pytest.mark.asyncio
async def test_media_cron_push_plugin_contract_and_hmac_signature(tmp_path: Path) -> None:
    captured: list[tuple[dict[str, str], bytes]] = []
    secret = "MC-WEBHOOK-SIGNING-SECRET-42"

    def _hook_handler(request: httpx.Request) -> httpx.Response:
        captured.append((dict(request.headers), bytes(request.content)))
        return httpx.Response(202, json={"ok": True, "accepted": True})

    await assert_plugin_contract_compliance(
        MediaCronPushNotificationPlugin,
        valid_settings={
            "transport": "webhook",
            "webhook_url": "http://media-cron.local:8990/hooks/harvester",
            "webhook_secret": secret,
            "timeout_seconds": 5,
            "verify_tls": True,
        },
        invalid_settings={
            "transport": "webhook",
            "webhook_url": "not-a-url",
            "webhook_secret": "",
        },
        tmp_path=tmp_path,
        mock_transport=httpx.MockTransport(_hook_handler),
    )

    assert len(captured) >= 1
    headers, raw_body = captured[0]
    assert headers["x-integration-protocol"] == "1"
    assert headers["x-harvester-event"] == "media_cron.test"
    ts = headers["x-harvester-timestamp"]
    expected_sig = sign_media_cron_webhook(secret, ts, raw_body)
    assert headers["x-harvester-signature"] == expected_sig
    assert secret not in redact_string(f"err {secret}")

    # Test job_available event dispatch
    captured.clear()
    plugin = MediaCronPushNotificationPlugin()
    cfg = MediaCronPushConfig.model_validate(
        {
            "transport": "webhook",
            "webhook_url": "http://media-cron.local:8990/hooks/harvester",
            "webhook_secret": secret,
        }
    )
    ev = NotificationEvent(
        trigger="on_delegated_job_ready",
        media_type="movies",
        details={"job_id": "job_01ABC", "instance_id": "harvester-1"},
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_hook_handler)) as client:
        ctx = PluginContext(
            instance_id="mc-push-1",
            plugin_id="notifications.media_cron",
            http_client=client,
            logger=structlog.get_logger("test.mc"),
        )
        res = await plugin.send_event(cfg, ctx, ev)
    assert res["ok"] is True
    assert captured[0][0]["x-harvester-event"] == "media_cron.job_available"
    body = json.loads(captured[0][1].decode("utf-8"))
    assert body["job_id"] == "job_01ABC"
    assert body["media_type"] == "movies"
    assert (
        captured[0][0]["x-harvester-signature"]
        == sign_media_cron_webhook(secret, captured[0][0]["x-harvester-timestamp"], captured[0][1])
    )


@pytest.mark.asyncio
async def test_media_cron_local_cli_validation_and_execution(tmp_path: Path) -> None:
    # Reject relative path and control characters
    with pytest.raises(ValueError, match="absolute executable path"):
        MediaCronPushConfig(transport="local_cli", local_cli_binary="media-cron")
    with pytest.raises(ValueError, match="control characters"):
        MediaCronPushConfig(
            transport="local_cli",
            local_cli_binary="/usr/bin/media-cron",
            local_cli_args=["sync\nrm -rf /"],
        )

    # Executable stub script verifies shell=False argv execution
    marker = tmp_path / "cli_ran.txt"
    script = tmp_path / "fake-media-cron.sh"
    script.write_text(f"#!/bin/sh\necho \"$@|$HARVESTER_JOB_ID\" > '{marker}'\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)

    plugin = MediaCronPushNotificationPlugin()
    cfg = MediaCronPushConfig(
        transport="local_cli",
        local_cli_binary=str(script),
        local_cli_args=["harvester", "sync"],
    )
    ev = NotificationEvent(
        trigger="on_delegated_job_ready",
        media_type="books",
        details={"job_id": "job_cli_9"},
    )
    async with httpx.AsyncClient() as client:
        ctx = PluginContext(
            instance_id="mc-cli-1",
            plugin_id="notifications.media_cron",
            http_client=client,
            logger=structlog.get_logger("test.mc.cli"),
        )
        test_res = await plugin.test_connection(cfg, ctx)
        assert test_res.ok is True
        res = await plugin.send_event(cfg, ctx, ev)
        assert res["ok"] is True

    assert marker.read_text(encoding="utf-8").strip() == "harvester sync|job_cli_9"


@pytest.mark.asyncio
async def test_media_cron_push_requires_admin_and_honors_verify_tls() -> None:
    assert MediaCronPushNotificationPlugin.requires_admin is True

    captured_verify: list[Any] = []

    class _FakeAsyncClient:
        def __init__(self, *, verify: Any = True, timeout: Any = None) -> None:
            captured_verify.append(verify)

        async def __aenter__(self) -> _FakeAsyncClient:
            return self

        async def __aexit__(self, *_args: Any) -> None:
            return None

        async def post(self, *_args: Any, **_kwargs: Any) -> httpx.Response:
            return httpx.Response(202, json={"ok": True, "accepted": True})

    plugin = MediaCronPushNotificationPlugin()
    cfg = MediaCronPushConfig.model_validate(
        {
            "transport": "webhook",
            "webhook_url": "https://media-cron.local:8990/hooks/harvester",
            "webhook_secret": "TLS-TEST-SECRET",
            "verify_tls": False,
        }
    )
    async with httpx.AsyncClient() as real_transport_client:
        ctx = PluginContext(
            instance_id="mc-tls-1",
            plugin_id="notifications.media_cron",
            http_client=real_transport_client,
            logger=structlog.get_logger("test.mc.tls"),
        )
        with patch(
            "media_harvester.core.notifications.plugins.media_cron.httpx.AsyncClient",
            _FakeAsyncClient,
        ):
            res = await plugin.test_connection(cfg, ctx)
    assert res.ok is True
    assert captured_verify == [False]
