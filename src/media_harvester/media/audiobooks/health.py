"""Audiobooks domain System Health Check (`007-media-audiobooks`, Principle III)."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

from sqlalchemy import select

from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import PluginInstance
from media_harvester.core.health.contracts import HealthCheckOutcome
from media_harvester.media.audiobooks.db_models import AudiobooksRootFolder


def _check_audiobooks_env_sync(paths: list[str]) -> tuple[list[str], bool]:
    inaccessible: list[str] = []
    for raw in paths:
        p = Path(raw)
        if not p.exists() or not p.is_dir():
            inaccessible.append(raw)
    has_ffprobe = shutil.which("ffprobe") is not None
    return inaccessible, has_ffprobe


class AudiobooksHealthCheck:
    """Registered exclusively when `audiobooks` is enabled (Constitution Principle III)."""

    check_key = "audiobooks.health"
    source = "audiobooks"
    media_type = "audiobooks"

    def __init__(self, *, db: DatabaseManager) -> None:
        self._db = db
        self.last_metadata_fallback_warning: str | None = None

    async def run(self) -> HealthCheckOutcome:
        async with self._db.session() as session:
            provider_rows = (
                (
                    await session.execute(
                        select(PluginInstance).where(
                            PluginInstance.plugin_id == "builtin.metadata.audnexus",
                            PluginInstance.enabled.is_(True),
                        )
                    )
                )
                .scalars()
                .all()
            )
            root_rows = (await session.execute(select(AudiobooksRootFolder))).scalars().all()

        inaccessible, has_ffprobe = await asyncio.to_thread(
            _check_audiobooks_env_sync, [r.path for r in root_rows]
        )

        warnings: list[str] = []
        if inaccessible:
            warnings.append(f"Inaccessible Audiobooks root folder(s): {', '.join(inaccessible)}")
        if self.last_metadata_fallback_warning:
            warnings.append(self.last_metadata_fallback_warning)
        if not has_ffprobe:
            warnings.append(
                "Optional ffprobe binary not found on PATH; Mutagen read-only audio inspection "
                "remains active (QuickTime text-track chapter fallback disabled)."
            )

        if inaccessible:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="error",
                code="AUDIOBOOKS_ROOT_FOLDER_INACCESSIBLE",
                message="; ".join(warnings),
                remediation=(
                    "Verify Audiobooks root folder mount points and read/write permissions."
                ),
            )
        if self.last_metadata_fallback_warning:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="warning",
                code="AUDIOBOOKS_METADATA_FALLBACK_ACTIVE",
                message="; ".join(warnings),
                remediation=(
                    "Audnexus/Audible lookup fell back to OpenLibrary; "
                    "check connectivity or region."
                ),
            )
        if warnings:
            return HealthCheckOutcome(
                check_key=self.check_key,
                source=self.source,
                media_type=self.media_type,
                severity="ok",
                code="AUDIOBOOKS_HEALTHY_NO_FFPROBE",
                message="; ".join(warnings),
            )
        provider_label = (
            f"{len(provider_rows)} configured Audnexus instance(s)"
            if provider_rows
            else "default zero-key Audnexus + OpenLibrary ready"
        )
        return HealthCheckOutcome(
            check_key=self.check_key,
            source=self.source,
            media_type=self.media_type,
            severity="ok",
            code="AUDIOBOOKS_HEALTHY",
            message=(
                f"Audiobooks module healthy ({len(root_rows)} root folder(s), {provider_label})."
            ),
        )
