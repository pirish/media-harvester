"""Dedicated TV Series Health Check (`FR-012`, Constitution Principle III).

Registered strictly when `tv` is enabled. Verifies:
1. Accessibility of configured TV Root Folders.
2. Configured & enabled TV Metadata Provider (TMDB TV or TVDB v4) readiness.
3. Optional host `ffprobe` availability (informational notice only; never blocks imports).
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.media.tv.db_models import TvRootFolder


def _check_tv_env_sync(paths: list[str]) -> tuple[list[str], bool]:
    inaccessible: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists() or not p.is_dir():
            inaccessible.append(raw)
    has_ffprobe = shutil.which("ffprobe") is not None
    return inaccessible, has_ffprobe


class TvHealthCheck:
    """Health check scoped strictly to the TV Series domain."""

    check_key = "tv.health"
    source = "tv"
    media_type = "tv"

    def __init__(self, *, db: DatabaseManager) -> None:
        self._db = db
        self._last_metadata_warning: str | None = None

    def set_metadata_warning(self, message: str | None) -> None:
        self._last_metadata_warning = message

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            rf_rows = (await session.execute(select(TvRootFolder))).scalars().all()
            meta_rows = (
                (
                    await session.execute(
                        select(PluginInstance).where(
                            PluginInstance.category == "metadata",
                            PluginInstance.plugin_id.in_(
                                ["builtin.metadata.tmdb_tv", "builtin.metadata.tvdb_v4"]
                            ),
                            PluginInstance.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )

        inaccessible, has_ffprobe = await asyncio.to_thread(
            _check_tv_env_sync, [rf.path for rf in rf_rows]
        )

        if inaccessible:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="TV_ROOT_FOLDER_INACCESSIBLE",
                message=f"Inaccessible TV root folder(s): {', '.join(inaccessible)}",
                remediation="Verify TV root folder mount points and read/write permissions.",
            )

        warnings: list[str] = []
        if not meta_rows:
            warnings.append(
                "No enabled TV metadata provider configured "
                "(add TMDB TV or TheTVDB v4 in TV Settings)"
            )
        if self._last_metadata_warning:
            warnings.append(self._last_metadata_warning)

        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="TV_METADATA_PROVIDER_WARNING",
                message="; ".join(warnings),
                remediation=(
                    "Configure and test TMDB TV or TheTVDB v4 credentials under TV Settings."
                ),
            )

        if not has_ffprobe:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="TV_HEALTHY_NO_FFPROBE",
                message=(
                    f"TV Series module healthy ({len(rf_rows)} root folder(s), "
                    f"{len(meta_rows)} metadata provider(s)); optional ffprobe not found on PATH."
                ),
            )

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="TV_HEALTHY",
            message=(
                f"TV Series module healthy ({len(rf_rows)} root folder(s), "
                f"{len(meta_rows)} metadata provider(s))."
            ),
        )
