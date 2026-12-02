"""Movies domain System Health Check (TMDB readiness, root folders, ffprobe notice)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.media.movies.db_models import MoviesRootFolder


def _check_roots_sync(paths: list[str]) -> tuple[list[str], bool]:
    inaccessible: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists() or not p.is_dir():
            inaccessible.append(raw)
    has_ffprobe = shutil.which("ffprobe") is not None
    return inaccessible, has_ffprobe


class MoviesHealthCheck:
    """Registered exclusively when `movies` is enabled (Constitution Principle III)."""

    check_key = "movies.health"
    source = "movies"
    media_type = "movies"

    def __init__(self, *, db: DatabaseManager) -> None:
        self._db = db

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            tmdb_rows = (
                await session.execute(
                    select(PluginInstance).where(
                        PluginInstance.plugin_id == "core.metadata.tmdb",
                        PluginInstance.enabled.is_(True),
                    )
                )
            ).scalars().all()
            root_rows = (await session.execute(select(MoviesRootFolder))).scalars().all()

        inaccessible, has_ffprobe = await asyncio.to_thread(
            _check_roots_sync, [r.path for r in root_rows]
        )

        warnings: list[str] = []
        if not tmdb_rows:
            warnings.append("No enabled TMDB metadata provider configured in Movies Settings.")
        if inaccessible:
            warnings.append(f"Inaccessible Movies root folder(s): {', '.join(inaccessible)}")
        if not has_ffprobe:
            warnings.append(
                "ffprobe binary not found on PATH; video technical probing will degrade gracefully."
            )

        if inaccessible:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="MOVIES_ROOT_FOLDER_INACCESSIBLE",
                message="; ".join(warnings),
                remediation="Verify Movies root folder mount points and read/write permissions.",
            )
        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="MOVIES_CONFIGURATION_INCOMPLETE",
                message="; ".join(warnings),
                remediation="Configure a TMDB Metadata Provider in Movies Settings -> Metadata.",
            )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="MOVIES_HEALTHY",
            message=(
                f"Movies module healthy ({len(root_rows)} root folder(s), TMDB & ffprobe ready)."
            ),
        )
