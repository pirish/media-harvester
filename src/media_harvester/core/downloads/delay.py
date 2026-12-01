"""Per-media Delay Profile management & grab delay evaluation (Clarification Q3)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import DelayProfile
from media_harvester.core.downloads.models import DelayProfileDTO
from media_harvester.core.plugins.contracts import DownloadProtocol


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def delay_row_to_dto(row: DelayProfile) -> DelayProfileDTO:
    raw_tags = json.loads(row.tags_json or "[]")
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    return DelayProfileDTO(
        profile_id=row.profile_id,
        media_type=cast(MediaType, row.media_type),
        name=row.name,
        order_index=row.order_index,
        preferred_protocol=cast(DownloadProtocol, row.preferred_protocol),
        usenet_delay_minutes=row.usenet_delay_minutes,
        torrent_delay_minutes=row.torrent_delay_minutes,
        bypass_if_highest_quality=row.bypass_if_highest_quality,
        bypass_if_above_custom_format_score=row.bypass_if_above_custom_format_score,
        tags=tags,
        enabled=row.enabled,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


@dataclass(frozen=True, slots=True)
class DelayDecision:
    should_delay: bool
    delay_minutes: int
    delay_until: datetime | None
    matched_profile_id: str | None
    preferred_protocol: DownloadProtocol | None
    reason: str


class DelayProfileService:
    """Manages per-media Delay Profiles and evaluates grab wait windows."""

    async def ensure_default_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[DelayProfileDTO]:
        stmt = (
            select(DelayProfile)
            .where(DelayProfile.media_type == media_type)
            .order_by(DelayProfile.order_index.asc(), DelayProfile.created_at.asc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        if rows:
            return [delay_row_to_dto(r) for r in rows]

        now = utcnow()
        default_row = DelayProfile(
            media_type=media_type,
            name="Default",
            order_index=100,
            preferred_protocol="usenet",
            usenet_delay_minutes=0,
            torrent_delay_minutes=0,
            bypass_if_highest_quality=True,
            bypass_if_above_custom_format_score=None,
            tags_json="[]",
            enabled=True,
            created_at=now,
            updated_at=now,
        )
        session.add(default_row)
        await session.commit()
        return [delay_row_to_dto(default_row)]

    async def list_profiles(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[DelayProfileDTO]:
        return await self.ensure_default_profile(session, media_type)

    async def create_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        name: str,
        order_index: int = 10,
        preferred_protocol: DownloadProtocol = "usenet",
        usenet_delay_minutes: int = 0,
        torrent_delay_minutes: int = 0,
        bypass_if_highest_quality: bool = True,
        bypass_if_above_custom_format_score: int | None = None,
        tags: list[str] | None = None,
        enabled: bool = True,
    ) -> DelayProfileDTO:
        now = utcnow()
        cleaned_tags = sorted({t.strip().lower() for t in (tags or []) if t.strip()})
        row = DelayProfile(
            media_type=media_type,
            name=name.strip(),
            order_index=order_index,
            preferred_protocol=preferred_protocol,
            usenet_delay_minutes=usenet_delay_minutes,
            torrent_delay_minutes=torrent_delay_minutes,
            bypass_if_highest_quality=bypass_if_highest_quality,
            bypass_if_above_custom_format_score=bypass_if_above_custom_format_score,
            tags_json=json.dumps(cleaned_tags),
            enabled=enabled,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        return delay_row_to_dto(row)

    async def update_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
        *,
        name: str,
        order_index: int,
        preferred_protocol: DownloadProtocol,
        usenet_delay_minutes: int,
        torrent_delay_minutes: int,
        bypass_if_highest_quality: bool,
        bypass_if_above_custom_format_score: int | None,
        tags: list[str],
        enabled: bool,
    ) -> DelayProfileDTO | None:
        row = await session.get(DelayProfile, profile_id)
        if row is None or row.media_type != media_type:
            return None
        row.name = name.strip()
        row.order_index = order_index
        row.preferred_protocol = preferred_protocol
        row.usenet_delay_minutes = usenet_delay_minutes
        row.torrent_delay_minutes = torrent_delay_minutes
        row.bypass_if_highest_quality = bypass_if_highest_quality
        row.bypass_if_above_custom_format_score = bypass_if_above_custom_format_score
        row.tags_json = json.dumps(sorted({t.strip().lower() for t in tags if t.strip()}))
        row.enabled = enabled
        row.updated_at = utcnow()
        await session.commit()
        return delay_row_to_dto(row)

    async def delete_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
    ) -> bool:
        row = await session.get(DelayProfile, profile_id)
        if row is None or row.media_type != media_type:
            return False
        await session.delete(row)
        await session.commit()
        return True

    @staticmethod
    def evaluate(
        profiles: list[DelayProfileDTO],
        *,
        protocol: DownloadProtocol,
        is_interactive: bool,
        is_highest_quality: bool = False,
        custom_format_score: int | None = None,
        tags: list[str] | None = None,
        now: datetime | None = None,
    ) -> DelayDecision:
        """Evaluate matching Delay Profile (Clarification Q3: manual grabs always bypass)."""
        if is_interactive:
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=None,
                preferred_protocol=None,
                reason="Interactive manual grab bypasses Delay Profiles.",
            )

        enabled = sorted(
            [p for p in profiles if p.enabled],
            key=lambda p: (p.order_index, p.created_at),
        )
        if not enabled:
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=None,
                preferred_protocol=None,
                reason="No enabled Delay Profiles.",
            )

        item_tags = {t.strip().lower() for t in (tags or []) if t.strip()}
        matched: DelayProfileDTO | None = None
        for prof in enabled:
            prof_tags = {t.strip().lower() for t in prof.tags if t.strip()}
            if prof_tags and item_tags.intersection(prof_tags):
                matched = prof
                break
        if matched is None:
            for prof in enabled:
                if not prof.tags:
                    matched = prof
                    break

        if matched is None:
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=None,
                preferred_protocol=None,
                reason="No matching Delay Profile.",
            )

        if matched.bypass_if_highest_quality and is_highest_quality:
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=matched.profile_id,
                preferred_protocol=matched.preferred_protocol,
                reason="Bypassed delay: release meets highest quality cutoff.",
            )

        if (
            matched.bypass_if_above_custom_format_score is not None
            and custom_format_score is not None
            and custom_format_score >= matched.bypass_if_above_custom_format_score
        ):
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=matched.profile_id,
                preferred_protocol=matched.preferred_protocol,
                reason="Bypassed delay: release meets custom format score threshold.",
            )

        delay_min = (
            matched.usenet_delay_minutes
            if protocol == "usenet"
            else matched.torrent_delay_minutes
        )
        if delay_min <= 0:
            return DelayDecision(
                should_delay=False,
                delay_minutes=0,
                delay_until=None,
                matched_profile_id=matched.profile_id,
                preferred_protocol=matched.preferred_protocol,
                reason="Zero configured delay for this protocol.",
            )

        current = _ensure_utc(now) if now is not None else utcnow()
        until = current + timedelta(minutes=delay_min)
        return DelayDecision(
            should_delay=True,
            delay_minutes=delay_min,
            delay_until=until,
            matched_profile_id=matched.profile_id,
            preferred_protocol=matched.preferred_protocol,
            reason=(
                f"Delayed {delay_min}m by profile '{matched.name}' "
                f"(prefers {matched.preferred_protocol})."
            ),
        )
