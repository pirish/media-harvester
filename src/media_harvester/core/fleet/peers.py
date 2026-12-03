"""Non-blocking server-side peer instance reachability cache (`FR-008`, `Q5`, `SC-005`)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from contextlib import suppress

import httpx
import structlog

from media_harvester.core.config import InstanceConfig, MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.fleet.models import (
    PeerHealthSnapshotDTO,
    PeerHealthStatus,
    PeerInstanceConfig,
)
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.http import create_plugin_http_client

logger = structlog.get_logger(__name__)

_DOMAIN_ACCENTS: dict[MediaType, str] = {
    "movies": "#f59e0b",
    "audiobooks": "#7c3aed",
    "tv": "#0891b2",
    "music": "#059669",
    "books": "#ea580c",
}


def _default_accent(peer: PeerInstanceConfig) -> str:
    if peer.accent_color and peer.accent_color.strip():
        return peer.accent_color.strip()
    if peer.media_types:
        return _DOMAIN_ACCENTS.get(peer.media_types[0], "#3b82f6")
    return "#3b82f6"


class PeerHealthService:
    """Maintains cached, non-blocking reachability badges for configured fleet peers."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        transport_provider: Callable[[], httpx.AsyncBaseTransport | None] | None = None,
    ) -> None:
        self._config = config
        self._transport_provider = transport_provider
        self._peers: list[PeerInstanceConfig] = []
        self._snapshots: dict[str, PeerHealthSnapshotDTO] = {}
        self._loop_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

        seen_ids: set[str] = {config.instance_id}
        for raw in config.peer_instances:
            try:
                peer = PeerInstanceConfig.model_validate(raw)
            except Exception as exc:
                logger.warning("invalid_peer_instance_config", error=redact_string(str(exc)))
                continue
            if peer.instance_id in seen_ids:
                continue
            seen_ids.add(peer.instance_id)
            self._peers.append(peer)
            self._snapshots[peer.instance_id] = PeerHealthSnapshotDTO(
                instance_id=peer.instance_id,
                display_name=peer.display_name,
                media_types=list(peer.media_types),
                public_url=peer.public_url.rstrip("/"),
                accent_color=_default_accent(peer),
                status="unknown",
                latency_ms=None,
                last_checked_at=None,
                detail=None,
            )

    @property
    def has_peers(self) -> bool:
        return len(self._peers) > 0

    def list_cached_snapshots(self) -> list[PeerHealthSnapshotDTO]:
        """Return strictly cached snapshots in O(N) with zero network I/O (`SC-005`)."""
        return [self._snapshots[p.instance_id] for p in self._peers]

    def _get_transport(self) -> httpx.AsyncBaseTransport | None:
        return self._transport_provider() if self._transport_provider is not None else None

    async def probe_peer(self, peer: PeerInstanceConfig) -> PeerHealthSnapshotDTO:
        """Probe a single peer's unauthenticated `/readyz` & `/healthz` endpoints (`Q5`)."""
        probe_base = (peer.internal_health_url or peer.public_url).rstrip("/")
        started = time.monotonic()
        status_val: PeerHealthStatus = "unreachable"
        detail: str | None = None

        try:
            async with create_plugin_http_client(
                self._config,
                timeout_seconds=self._config.peer_health_timeout_seconds,
                transport=self._get_transport(),
            ) as client:
                ready_resp = await client.get(f"{probe_base}/readyz")
                if ready_resp.status_code == 200:
                    status_val = "healthy"
                    detail = "Ready"
                elif ready_resp.status_code == 503:
                    status_val = "degraded"
                    detail = "Alive but readiness check returned 503"
                else:
                    # Fall back to /healthz for older peers or non-standard readiness status
                    live_resp = await client.get(f"{probe_base}/healthz")
                    if live_resp.status_code == 200:
                        status_val = "degraded"
                        detail = f"Liveness OK; readiness HTTP {ready_resp.status_code}"
                    else:
                        status_val = "unreachable"
                        detail = f"Probe returned HTTP {ready_resp.status_code}"
        except Exception as exc:
            status_val = "unreachable"
            detail = redact_string(f"{type(exc).__name__}: {exc}")[:200]

        elapsed_ms = int((time.monotonic() - started) * 1000)
        snap = PeerHealthSnapshotDTO(
            instance_id=peer.instance_id,
            display_name=peer.display_name,
            media_types=list(peer.media_types),
            public_url=peer.public_url.rstrip("/"),
            accent_color=_default_accent(peer),
            status=status_val,
            latency_ms=elapsed_ms,
            last_checked_at=utcnow(),
            detail=detail,
        )
        self._snapshots[peer.instance_id] = snap
        return snap

    async def probe_all_once(self) -> list[PeerHealthSnapshotDTO]:
        """Concurrently probe all configured peers once and update the cache."""
        if not self._peers:
            return []
        results = await asyncio.gather(
            *(self.probe_peer(peer) for peer in self._peers),
            return_exceptions=False,
        )
        return list(results)

    async def start(self) -> None:
        if not self._peers or self._loop_task is not None:
            return
        self._stop_event.clear()

        async def _poll_loop() -> None:
            while not self._stop_event.is_set():
                with suppress(Exception):
                    await self.probe_all_once()
                with suppress(TimeoutError):
                    await asyncio.wait_for(
                        self._stop_event.wait(),
                        timeout=self._config.peer_health_poll_interval_seconds,
                    )

        self._loop_task = asyncio.create_task(_poll_loop(), name="harvester-peer-health-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None
