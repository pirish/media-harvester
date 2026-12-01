from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from media_harvester.core.config import InstanceConfig


class PluginRateLimitError(RuntimeError):
    """Raised when an external service responds with HTTP 429 or explicit rate-limit backoff."""

    def __init__(self, retry_after_seconds: float, message: str | None = None) -> None:
        self.retry_after_seconds = max(1.0, float(retry_after_seconds))
        super().__init__(
            message
            or f"Remote service rate-limited request (retry after {self.retry_after_seconds:.0f}s)"
        )


def parse_retry_after(header_value: str | None, *, default_seconds: float = 60.0) -> float:
    """Parse HTTP Retry-After header (numeric delta-seconds or IMF-fixdate HTTP-date)."""
    if not header_value or not header_value.strip():
        return default_seconds
    cleaned = header_value.strip()
    try:
        numeric = float(cleaned)
        return max(1.0, numeric)
    except ValueError:
        pass
    try:
        parsed_dt = parsedate_to_datetime(cleaned)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        delta = (parsed_dt - datetime.now(UTC)).total_seconds()
        return max(1.0, delta)
    except (TypeError, ValueError):
        return default_seconds


async def _handle_rate_limit_response(response: httpx.Response) -> None:
    if response.status_code == 429:
        retry_after = parse_retry_after(response.headers.get("Retry-After"))
        raise PluginRateLimitError(
            retry_after_seconds=retry_after,
            message=f"HTTP 429 Too Many Requests (Retry-After: {retry_after:.0f}s)",
        )


def create_plugin_http_client(
    config: InstanceConfig,
    *,
    timeout_seconds: float | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Build a shared pre-configured async HTTP client enforcing proxy, TLS, UA, and 429 hooks."""
    effective_timeout = (
        timeout_seconds if timeout_seconds is not None else config.plugin_default_timeout_seconds
    )
    proxy_url = (
        config.plugin_http_proxy_url.get_secret_value()
        if config.plugin_http_proxy_url is not None
        and config.plugin_http_proxy_url.get_secret_value().strip()
        else None
    )

    headers = {"User-Agent": config.plugin_http_user_agent}
    event_hooks = {"response": [_handle_rate_limit_response]}

    if transport is not None:
        return httpx.AsyncClient(
            transport=transport,
            timeout=httpx.Timeout(effective_timeout),
            headers=headers,
            event_hooks=event_hooks,
            follow_redirects=True,
        )

    return httpx.AsyncClient(
        proxy=proxy_url,
        verify=config.plugin_http_verify_tls,
        timeout=httpx.Timeout(effective_timeout),
        headers=headers,
        event_hooks=event_hooks,
        follow_redirects=True,
    )
