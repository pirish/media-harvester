"""Media-Cron Worker Staleness Health Check (`014`, `FR-010`, `SC-001`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import ImportSettings, RegisteredIntegrationWorker
from media_harvester.core.health.contracts import HealthCheckOutcome


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class MediaCronWorkerHealthCheck:
    """Reports `ok` silently when unused; warns if delegated domains lack a fresh worker."""

    check_key = "media_cron.worker_health"
    source = "media_cron"
    media_type = "core"

    def __init__(self, *, config: InstanceConfig, db: DatabaseManager) -> None:
        self._config = config
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        enabled = list(self._config.enabled_media_types_tuple)
        async with self._db.session() as session:
            delegated_rows = list(
                (
                    await session.execute(
                        select(ImportSettings.media_type).where(
                            ImportSettings.media_type.in_(enabled),
                            ImportSettings.execution_mode == "media_cron",
                        )
                    )
                )
                .scalars()
                .all()
            )
            if not delegated_rows:
                return HealthCheckOutcome(
                    check_key=self.check_key,
                    source=self.source,
                    media_type=self.media_type,
                    severity="ok",
                    code="MEDIA_CRON_STANDALONE",
                    message=(
                        "Media-Cron delegation is not enabled on any domain (standalone mode)."
                    ),
                )

            now = utcnow()
            stale_cutoff = now - timedelta(seconds=self._config.media_cron_worker_stale_seconds)
            workers = list(
                (await session.execute(select(RegisteredIntegrationWorker))).scalars().all()
            )

        covered: set[str] = set()
        healthy_workers: list[str] = []
        for w in workers:
            if _ensure_utc(w.last_seen_at) < stale_cutoff:
                continue
            healthy_workers.append(w.worker_id)
            raw_mts = json.loads(w.supported_media_types_json or "[]")
            if not raw_mts:
                covered.update(delegated_rows)
            elif isinstance(raw_mts, list):
                covered.update(str(m) for m in raw_mts)

        uncovered = [mt for mt in delegated_rows if mt not in covered]
        if uncovered:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="MEDIA_CRON_WORKER_STALE",
                message=(
                    f"No healthy Media-Cron worker has checked in within "
                    f"{self._config.media_cron_worker_stale_seconds}s for delegated domain(s): "
                    f"{', '.join(uncovered)}."
                ),
                remediation=(
                    "Verify your Media-Cron worker is running and able to reach "
                    "/api/v1/integrations/media-cron/workers/heartbeat, or trigger built-in "
                    "fallback from Settings → Media-Cron Integration."
                ),
            )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="MEDIA_CRON_WORKERS_HEALTHY",
            message=(
                f"{len(healthy_workers)} healthy Media-Cron worker(s) covering "
                f"{', '.join(delegated_rows)}."
            ),
        )
