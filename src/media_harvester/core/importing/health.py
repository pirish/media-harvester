"""System Health Check surfacing blocked or manual-import-required downloads (FR-009, SC-004)."""

from __future__ import annotations

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.health.contracts import HealthCheckOutcome


class ImportPipelineHealthCheck:
    """Surfaces storage/collision/archive/manual-import blockers in System Health."""

    check_key = "core.importing.health"
    source = "core.importing.health"
    media_type = "core"

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            rows = (
                await session.execute(
                    select(TrackedDownload).where(
                        TrackedDownload.status.in_(["import_blocked", "manual_import_required"])
                    )
                )
            ).scalars().all()

        if not rows:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="IMPORT_PIPELINE_OK",
                message="All completed downloads are importing cleanly.",
                remediation="",
            )

        summary = "; ".join(f"{r.release_title} ({r.status})" for r in rows[:3])
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="warning",
            code="IMPORT_PIPELINE_BLOCKED",
            message=f"{len(rows)} download(s) require attention before import: {summary}",
            remediation=(
                "Check free disk space, resolve destination conflicts, or use Manual Import "
                "inside the affected media workspace."
            ),
        )
