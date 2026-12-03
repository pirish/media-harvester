from __future__ import annotations

import os
import tempfile
from collections.abc import Sequence
from typing import cast

from sqlalchemy import select

from media_harvester.core.auth.contracts import AuthProvider
from media_harvester.core.config import InstanceConfig
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import HealthCheckResult
from media_harvester.core.events import EventBus
from media_harvester.core.health.contracts import HealthCheck, HealthCheckOutcome, HealthSeverity
from media_harvester.core.logging import redact_string
from media_harvester.core.notifications.models import NotificationEvent
from media_harvester.core.plugins.contracts import NotificationTrigger
from media_harvester.core.tasks.contracts import TaskQueueBackend


class DataDirWritableCheck:
    check_key = "core.data_dir_writable"
    source = "core.storage"
    media_type = "core"

    def __init__(self, config: InstanceConfig) -> None:
        self._config = config

    async def run(self) -> HealthCheckOutcome:
        data_dir = self._config.data_dir
        if not data_dir.exists():
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="DATA_DIR_MISSING",
                message=f"Configured data directory '{data_dir}' does not exist.",
                remediation=(
                    f"Create '{data_dir}' and grant write permissions "
                    "to the Media Harvester process."
                ),
            )
        try:
            fd, probe_path = tempfile.mkstemp(prefix=".mh_probe_", dir=str(data_dir))
            os.close(fd)
            os.unlink(probe_path)
        except OSError as exc:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="DATA_DIR_UNWRITABLE",
                message=f"Configured data directory '{data_dir}' is not writable: {exc}",
                remediation=(
                    f"Grant read/write permissions on '{data_dir}' "
                    "(e.g., chmod/chown for the service user)."
                ),
            )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="DATA_DIR_OK",
            message=f"Data directory '{data_dir}' is writable.",
            remediation="",
        )


class DatabaseConnectivityCheck:
    check_key = "core.database_connectivity"
    source = "core.database"
    media_type = "core"

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        try:
            await self._db.ping()
        except Exception as exc:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="DATABASE_UNREACHABLE",
                message=f"Database connectivity check failed: {redact_string(str(exc))}",
                remediation=(
                    "Verify database server availability, credentials, and schema permissions."
                ),
            )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="DATABASE_OK",
            message=f"Database ({self._db.dialect}) is reachable.",
            remediation="",
        )


class TaskQueueReadinessCheck:
    check_key = "core.task_queue_readiness"
    source = "core.tasks"
    media_type = "core"

    def __init__(self, backend: TaskQueueBackend) -> None:
        self._backend = backend

    async def run(self) -> HealthCheckOutcome:
        return await self._backend.health_check()


class AuthProviderHealthCheck:
    check_key = "core.auth_provider"
    source = "core.auth"
    media_type = "core"

    def __init__(self, provider: AuthProvider) -> None:
        self._provider = provider

    async def run(self) -> HealthCheckOutcome:
        outcome = await self._provider.health_check()
        if outcome is not None:
            return outcome
        return HealthCheckOutcome(
            check_key="core.auth_security_notice",
            source="core.auth",
            media_type="core",
            severity="ok",
            code="AUTH_OK",
            message=f"Authentication mode '{self._provider.mode}' is active.",
            remediation="",
        )


class HealthService:
    """Runs periodic and on-demand health checks, persisting results and emitting SSE events."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        event_bus: EventBus,
        checks: Sequence[HealthCheck] = (),
    ) -> None:
        self._db = db
        self._event_bus = event_bus
        self._checks: list[HealthCheck] = list(checks)

    def register(self, check: HealthCheck) -> None:
        self._checks.append(check)

    async def run_all(self) -> list[HealthCheckOutcome]:
        outcomes: list[HealthCheckOutcome] = []
        for check in self._checks:
            try:
                outcome = await check.run()
            except Exception as exc:
                outcome = HealthCheckOutcome(
                    check_key=check.check_key,
                    source=check.source,
                    media_type=check.media_type,
                    severity="error",
                    code="HEALTH_CHECK_EXCEPTION",
                    message=f"Health check raised an unexpected error: {redact_string(str(exc))}",
                    remediation="Inspect redacted system logs for details.",
                )
            outcomes.append(outcome)

        prior_severities: dict[str, str | None] = {}
        async with self._db.session() as session:
            for item in outcomes:
                existing = await session.get(HealthCheckResult, item.check_key)
                prior_severities[item.check_key] = existing.severity if existing else None
                if existing is None:
                    session.add(
                        HealthCheckResult(
                            check_key=item.check_key,
                            source=item.source,
                            media_type=item.media_type,
                            severity=item.severity,
                            code=item.code,
                            message=redact_string(item.message),
                            remediation=redact_string(item.remediation),
                            checked_at=item.checked_at,
                        )
                    )
                else:
                    existing.source = item.source
                    existing.media_type = item.media_type
                    existing.severity = item.severity
                    existing.code = item.code
                    existing.message = redact_string(item.message)
                    existing.remediation = redact_string(item.remediation)
                    existing.checked_at = item.checked_at
            await session.commit()

        for item in outcomes:
            await self._event_bus.publish(
                "health.updated",
                item.model_dump(mode="json"),
                media_type=item.media_type,
            )
            prev = prior_severities.get(item.check_key)
            trigger: NotificationTrigger | None = None
            if item.severity in ("warning", "error"):
                if prev in (None, "ok") or (prev == "warning" and item.severity == "error"):
                    trigger = "on_health_issue"
            elif item.severity == "ok" and prev in ("warning", "error"):
                trigger = "on_health_restored"

            if trigger is not None:
                redacted_msg = redact_string(item.message)
                redacted_rem = redact_string(item.remediation)
                notif_event = NotificationEvent(
                    trigger=trigger,
                    media_type=item.media_type,
                    health_check_key=item.check_key,
                    health_severity=item.severity,
                    message=f"[{item.check_key}] {redacted_msg}",
                    details={
                        "code": item.code,
                        "source": item.source,
                        "remediation": redacted_rem,
                        "previous_severity": prev,
                    },
                )
                await self._event_bus.publish(
                    "lifecycle.notification",
                    notif_event.model_dump(mode="json"),
                    media_type=item.media_type,
                )
        return outcomes

    async def list_results(
        self,
        *,
        allowed_media_types: set[str] | None = None,
    ) -> list[HealthCheckOutcome]:
        async with self._db.session() as session:
            stmt = select(HealthCheckResult).order_by(HealthCheckResult.check_key.asc())
            if allowed_media_types is not None:
                stmt = stmt.where(HealthCheckResult.media_type.in_(allowed_media_types))
            rows = (await session.execute(stmt)).scalars().all()
            return [
                HealthCheckOutcome(
                    check_key=r.check_key,
                    source=r.source,
                    media_type=r.media_type,
                    severity=cast(HealthSeverity, r.severity),
                    code=r.code,
                    message=r.message,
                    remediation=r.remediation,
                    checked_at=r.checked_at
                    if r.checked_at.tzinfo
                    else r.checked_at.replace(tzinfo=utcnow().tzinfo),
                )
                for r in rows
            ]

    async def summary(self) -> HealthSeverity:
        results = await self.list_results()
        severities = {r.severity for r in results}
        if "error" in severities:
            return "error"
        if "warning" in severities:
            return "warning"
        return "ok"
