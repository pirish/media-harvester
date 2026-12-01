from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path

import httpx
import pytest
from tests.conftest import make_config

from media_harvester.core.logging import configure_logging, redact_string
from media_harvester.core.plugins.http import (
    PluginRateLimitError,
    create_plugin_http_client,
    parse_retry_after,
)


@pytest.mark.unit
def test_parse_retry_after_numeric_and_http_date() -> None:
    assert parse_retry_after("45") == 45.0
    assert parse_retry_after("0") == 1.0  # clamped to >= 1s
    assert parse_retry_after(None, default_seconds=30.0) == 30.0
    assert parse_retry_after("not-a-date", default_seconds=22.0) == 22.0

    future = datetime.now(UTC) + timedelta(seconds=120)
    http_date = format_datetime(future, usegmt=True)
    parsed = parse_retry_after(http_date)
    assert 100.0 <= parsed <= 130.0


@pytest.mark.unit
async def test_shared_http_client_enforces_ua_custom_transport_and_429_hook(
    tmp_path: Path,
) -> None:
    seen_ua: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("User-Agent", ""))
        if request.url.path == "/limited":
            return httpx.Response(429, headers={"Retry-After": "18"})
        if request.url.path == "/limited-date":
            future = datetime.now(UTC) + timedelta(seconds=90)
            return httpx.Response(
                429, headers={"Retry-After": format_datetime(future, usegmt=True)}
            )
        return httpx.Response(200, json={"ok": True})

    cfg = make_config(
        tmp_path,
        instance_id="http-unit",
        plugin_http_user_agent="CustomHarvester/9.9",
        plugin_http_proxy_url="http://proxyuser:proxysecret99@proxy.internal:8080",
        plugin_http_verify_tls=False,
    )
    configure_logging(cfg)

    # Proxy secret MUST be registered for log/error redaction
    assert "proxysecret99" not in redact_string(
        "Proxy failed: http://proxyuser:proxysecret99@proxy.internal:8080"
    )

    # Direct client honors verify_tls and proxy configuration without crashing
    async with create_plugin_http_client(cfg, timeout_seconds=5.0) as default_client:
        assert default_client.headers["User-Agent"] == "CustomHarvester/9.9"

    # Custom transport hook honors UA and translates 429 Retry-After into PluginRateLimitError
    async with create_plugin_http_client(
        cfg,
        timeout_seconds=5.0,
        transport=httpx.MockTransport(handler),
    ) as client:
        ok = await client.get("https://tracker.test/ok")
        assert ok.status_code == 200
        assert seen_ua == ["CustomHarvester/9.9"]

        with pytest.raises(PluginRateLimitError) as exc1:
            await client.get("https://tracker.test/limited")
        assert exc1.value.retry_after_seconds == 18.0

        with pytest.raises(PluginRateLimitError) as exc2:
            await client.get("https://tracker.test/limited-date")
        assert 75.0 <= exc2.value.retry_after_seconds <= 95.0
