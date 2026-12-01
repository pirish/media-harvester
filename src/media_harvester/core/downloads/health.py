"""Health Check surfacing unmapped/unreachable remote download paths (SC-004)."""

from __future__ import annotations

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import TrackedDownload
from media_harvester.core.health.contracts import HealthCheckOutcome


class DownloadPathsHealthCheck:
    """Reports TrackedDownload items blocked by unreachable local paths after path mapping."""

    check_key = "core.downloads.paths"
    source = "core.downloads.paths"
    media_type = "core"

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            blocked = (
                await session.execute(
                    select(TrackedDownload).where(TrackedDownload.status == "import_blocked")
                )
            ).scalars().all()

        if not blocked:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="DOWNLOAD_PATHS_OK",
                message="All completed download paths are accessible locally.",
                remediation="",
            )

        sample = "; ".join(
            f"{b.release_title} ({b.mapped_local_path or b.remote_output_path})"
            for b in blocked[:3]
        )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="warning",
            code="DOWNLOAD_PATH_UNMAPPED",
            message=(
                f"{len(blocked)} completed download(s) blocked by unreachable local path: {sample}"
            ),
            remediation=(
                "Configure a Remote Path Mapping under Plugins or verify container volume mounts "
                "so the download client output path is reachable by Media Harvester."
            ),
        )
