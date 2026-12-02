"""Dedicated Music Health Check (`FR-011`, Constitution Principle III).

Registered strictly when `music` is enabled. Verifies:
1. Accessibility of configured Music Root Folders.
2. Configured & enabled MusicBrainz Metadata Provider readiness.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.media.music.db_models import MusicRootFolder


def _check_music_roots_sync(paths: list[str]) -> list[str]:
    inaccessible: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists() or not p.is_dir():
            inaccessible.append(raw)
    return inaccessible


class MusicHealthCheck:
    """Health check scoped strictly to the Music domain."""

    check_key = "music.health"
    source = "music"
    media_type = "music"

    def __init__(self, *, db: DatabaseManager) -> None:
        self._db = db
        self._last_metadata_warning: str | None = None

    def set_metadata_warning(self, message: str | None) -> None:
        self._last_metadata_warning = message

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            rf_rows = (await session.execute(select(MusicRootFolder))).scalars().all()
            meta_rows = (
                (
                    await session.execute(
                        select(PluginInstance).where(
                            PluginInstance.category == "metadata",
                            PluginInstance.plugin_id == "musicbrainz",
                            PluginInstance.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )

        inaccessible = await asyncio.to_thread(_check_music_roots_sync, [rf.path for rf in rf_rows])
        if inaccessible:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="MUSIC_ROOT_FOLDER_INACCESSIBLE",
                message=f"Inaccessible Music root folder(s): {', '.join(inaccessible)}",
                remediation="Verify Music root folder mount points and read/write permissions.",
            )

        warnings: list[str] = []
        if not meta_rows:
            warnings.append(
                "No enabled MusicBrainz metadata provider found "
                "(enable MusicBrainz in Music Settings)"
            )
        if self._last_metadata_warning:
            warnings.append(self._last_metadata_warning)

        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="MUSIC_METADATA_PROVIDER_WARNING",
                message="; ".join(warnings),
                remediation=("Verify MusicBrainz connectivity or mirror URL under Music Settings."),
            )

        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="MUSIC_HEALTHY",
            message=(
                f"Music module healthy ({len(rf_rows)} root folder(s), "
                f"{len(meta_rows)} MusicBrainz provider(s))."
            ),
        )
