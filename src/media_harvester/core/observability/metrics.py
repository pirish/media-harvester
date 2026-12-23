"""Per-instance Prometheus metrics collector (`FR-010`, `Q1`, `SC-006`)."""

from __future__ import annotations

import re

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from sqlalchemy import func, select

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    PluginHealthState,
    PluginInstance,
    SharedSyncRun,
    TaskRun,
    TrackedDownload,
)
from media_harvester.core.events import SystemEvent
from media_harvester.core.fleet.peers import PeerHealthService
from media_harvester.core.logging import redact_string

_UUID_SEGMENT_RE = re.compile(
    r"/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_NUMERIC_SEGMENT_RE = re.compile(r"/\d+(?=/|$)")


def normalize_path_template(path: str) -> str:
    """Collapse high-cardinality ID segments so Prometheus labels stay strictly bounded."""
    cleaned = _UUID_SEGMENT_RE.sub("/{id}", path)
    cleaned = _NUMERIC_SEGMENT_RE.sub("/{id}", cleaned)
    return cleaned or "/"


class MetricsService:
    """Isolated per-app Prometheus CollectorRegistry tracking fleet & domain telemetry."""

    def __init__(
        self,
        *,
        config: InstanceConfig,
        db: DatabaseManager,
        peer_health_service: PeerHealthService | None = None,
    ) -> None:
        self._config = config
        self._db = db
        self._peer_health_service = peer_health_service
        self._instance_id = config.instance_id
        self.registry = CollectorRegistry(auto_describe=True)

        self.http_requests_total = Counter(
            "harvester_http_requests_total",
            "Total HTTP requests handled by Media Harvester.",
            labelnames=("instance_id", "method", "path_template", "status_code"),
            registry=self.registry,
        )
        self.http_request_duration_seconds = Histogram(
            "harvester_http_request_duration_seconds",
            "HTTP request latency in seconds.",
            labelnames=("instance_id", "method", "path_template"),
            registry=self.registry,
        )
        self.indexer_queries_total = Counter(
            "harvester_indexer_queries_total",
            "Total indexer search/RSS queries executed.",
            labelnames=("instance_id", "media_type", "indexer", "protocol", "outcome"),
            registry=self.registry,
        )
        self.indexer_query_duration_seconds = Histogram(
            "harvester_indexer_query_duration_seconds",
            "Indexer query latency in seconds.",
            labelnames=("instance_id", "media_type", "indexer", "protocol"),
            registry=self.registry,
        )
        self.imports_total = Counter(
            "harvester_imports_total",
            "Total media lifecycle import/upgrade/rename/delete/grab events.",
            labelnames=("instance_id", "media_type", "event_type"),
            registry=self.registry,
        )
        self.task_runs_total = Counter(
            "harvester_task_runs_total",
            "Total background task executions by terminal/transition status.",
            labelnames=("instance_id", "media_type", "task_key", "status"),
            registry=self.registry,
        )
        self.download_queue_depth = Gauge(
            "harvester_download_queue_depth",
            "Current tracked download queue depth grouped by media type and status.",
            labelnames=("instance_id", "media_type", "status"),
            registry=self.registry,
        )
        self.task_queue_depth = Gauge(
            "harvester_task_queue_depth",
            "Current background task queue depth grouped by media type and status.",
            labelnames=("instance_id", "media_type", "status"),
            registry=self.registry,
        )
        self.plugin_circuit_state = Gauge(
            "harvester_plugin_circuit_state",
            "Current plugin circuit breaker state (1 = active state).",
            labelnames=("instance_id", "plugin_id", "display_name", "state"),
            registry=self.registry,
        )
        self.shared_sync_status = Gauge(
            "harvester_shared_sync_status",
            "Latest shared config sync status (1 = current status).",
            labelnames=("instance_id", "status"),
            registry=self.registry,
        )
        self.peer_health = Gauge(
            "harvester_peer_health",
            "Cached peer instance reachability status (1 = current status).",
            labelnames=("instance_id", "peer_instance_id", "status"),
            registry=self.registry,
        )
        self.chatops_commands_total = Counter(
            "harvester_chatops_commands_total",
            "Total interactive ChatOps commands processed across Telegram, WhatsApp, and IRC.",
            labelnames=("instance_id", "platform", "command", "status"),
            registry=self.registry,
        )
        self.media_cron_jobs_total = Counter(
            "media_harvester_media_cron_jobs_total",
            "Total Media-Cron delegated import job lifecycle transitions.",
            labelnames=("instance_id", "media_type", "status"),
            registry=self.registry,
        )
        self.media_cron_adhoc_total = Counter(
            "media_harvester_media_cron_adhoc_total",
            "Total Media-Cron ad-hoc intake submissions by disposition and outcome.",
            labelnames=("instance_id", "media_type", "disposition", "status"),
            registry=self.registry,
        )

    def record_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_seconds: float,
    ) -> None:
        template = normalize_path_template(path)
        self.http_requests_total.labels(
            instance_id=self._instance_id,
            method=method.upper(),
            path_template=template,
            status_code=str(status_code),
        ).inc()
        self.http_request_duration_seconds.labels(
            instance_id=self._instance_id,
            method=method.upper(),
            path_template=template,
        ).observe(max(0.0, duration_seconds))

    def record_indexer_query(
        self,
        *,
        media_type: str,
        indexer: str,
        protocol: str,
        outcome: str,
        duration_seconds: float,
    ) -> None:
        safe_indexer = redact_string(indexer)[:64]
        self.indexer_queries_total.labels(
            instance_id=self._instance_id,
            media_type=media_type,
            indexer=safe_indexer,
            protocol=protocol,
            outcome=outcome,
        ).inc()
        self.indexer_query_duration_seconds.labels(
            instance_id=self._instance_id,
            media_type=media_type,
            indexer=safe_indexer,
            protocol=protocol,
        ).observe(max(0.0, duration_seconds))

    async def handle_system_event(self, evt: SystemEvent) -> None:
        """EventBus listener incrementing domain, task, and sync counters without blocking."""
        payload = evt.payload if isinstance(evt.payload, dict) else {}
        if evt.event == "lifecycle.notification":
            trigger = str(payload.get("trigger") or "unknown")
            media_type = str(payload.get("media_type") or evt.media_type or "core")
            self.imports_total.labels(
                instance_id=self._instance_id,
                media_type=media_type,
                event_type=trigger,
            ).inc()
        elif evt.event in ("task.updated", "task.queued", "task.canceled"):
            task_key = str(payload.get("task_key") or "unknown")
            media_type = str(payload.get("media_type") or evt.media_type or "core")
            status_val = str(payload.get("status") or "unknown")
            self.task_runs_total.labels(
                instance_id=self._instance_id,
                media_type=media_type,
                task_key=task_key,
                status=status_val,
            ).inc()
        elif evt.event == "fleet.sync.completed":
            status_val = str(payload.get("status") or "unknown")
            for candidate in ("succeeded", "failed", "skipped"):
                self.shared_sync_status.labels(
                    instance_id=self._instance_id,
                    status=candidate,
                ).set(1.0 if candidate == status_val else 0.0)
        elif evt.event == "chatops.command":
            platform = str(payload.get("platform") or "unknown")[:16]
            command = str(payload.get("command") or "unknown")[:32]
            status_val = str(payload.get("status") or "unknown")[:16]
            self.chatops_commands_total.labels(
                instance_id=self._instance_id,
                platform=platform,
                command=command,
                status=status_val,
            ).inc()
        elif evt.event in (
            "media_cron.job_created",
            "media_cron.job_completed",
            "media_cron.job_failed",
            "media_cron.job_fallback",
        ):
            media_type = str(payload.get("media_type") or evt.media_type or "core")[:32]
            status_val = str(payload.get("status") or evt.event.split(".")[-1])[:24]
            self.media_cron_jobs_total.labels(
                instance_id=self._instance_id,
                media_type=media_type,
                status=status_val,
            ).inc()
        elif evt.event == "media_cron.adhoc_intake":
            media_type = str(payload.get("media_type") or evt.media_type or "core")[:32]
            disposition = str(payload.get("disposition") or "unknown")[:32]
            status_val = str(payload.get("status") or "unknown")[:32]
            self.media_cron_adhoc_total.labels(
                instance_id=self._instance_id,
                media_type=media_type,
                disposition=disposition,
                status=status_val,
            ).inc()

    async def refresh_gauges(self) -> None:
        """Refresh point-in-time DB & peer cache gauges prior to Prometheus scrape."""
        self.download_queue_depth.clear()
        self.task_queue_depth.clear()
        self.plugin_circuit_state.clear()
        self.peer_health.clear()

        async with self._db.session() as session:
            # 1. Tracked downloads by media_type & status
            dl_stmt = select(
                TrackedDownload.media_type,
                TrackedDownload.status,
                func.count(TrackedDownload.download_id),
            ).group_by(TrackedDownload.media_type, TrackedDownload.status)
            for media_type, dl_status, count in (await session.execute(dl_stmt)).all():
                self.download_queue_depth.labels(
                    instance_id=self._instance_id,
                    media_type=str(media_type),
                    status=str(dl_status),
                ).set(float(count))

            # 2. Task runs queued/running by media_type & status
            tr_stmt = (
                select(
                    TaskRun.media_type,
                    TaskRun.status,
                    func.count(TaskRun.run_id),
                )
                .where(TaskRun.status.in_(["queued", "running"]))
                .group_by(TaskRun.media_type, TaskRun.status)
            )
            for media_type, tr_status, count in (await session.execute(tr_stmt)).all():
                self.task_queue_depth.labels(
                    instance_id=self._instance_id,
                    media_type=str(media_type),
                    status=str(tr_status),
                ).set(float(count))

            # 3. Plugin circuit states
            p_stmt = select(
                PluginInstance.plugin_id,
                PluginInstance.display_name,
                PluginHealthState.circuit_state,
            ).join(
                PluginHealthState,
                PluginHealthState.instance_id == PluginInstance.instance_id,
                isouter=True,
            )
            for plugin_id, display_name, circuit_state in (await session.execute(p_stmt)).all():
                state_val = str(circuit_state or "closed")
                self.plugin_circuit_state.labels(
                    instance_id=self._instance_id,
                    plugin_id=str(plugin_id),
                    display_name=redact_string(str(display_name))[:64],
                    state=state_val,
                ).set(1.0)

            # 4. Latest shared sync status
            last_sync = (
                await session.execute(
                    select(SharedSyncRun).order_by(SharedSyncRun.started_at.desc()).limit(1)
                )
            ).scalar_one_or_none()
            if last_sync is not None:
                for candidate in ("succeeded", "failed", "skipped"):
                    self.shared_sync_status.labels(
                        instance_id=self._instance_id,
                        status=candidate,
                    ).set(1.0 if candidate == last_sync.status else 0.0)

        # 5. Cached peer health badges
        if self._peer_health_service is not None:
            for snap in self._peer_health_service.list_cached_snapshots():
                self.peer_health.labels(
                    instance_id=self._instance_id,
                    peer_instance_id=snap.instance_id,
                    status=snap.status,
                ).set(1.0)

    def render_prometheus(self) -> tuple[bytes, str]:
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
