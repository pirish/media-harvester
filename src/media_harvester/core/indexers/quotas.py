"""Persisted per-instance UTC-midnight daily query/grab quota enforcement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import IndexerQuotaState
from media_harvester.core.indexers.models import (
    IndexerQuotaExceededError,
    IndexerQuotaStateDTO,
)
from media_harvester.core.logging import redact_string


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def next_utc_midnight(now: datetime | None = None) -> datetime:
    """Compute the next UTC midnight boundary (00:00:00Z of the following UTC day)."""
    current = _ensure_utc(now) or utcnow()
    next_day = (current + timedelta(days=1)).date()
    return datetime(next_day.year, next_day.month, next_day.day, tzinfo=UTC)


def quota_row_to_dto(
    row: IndexerQuotaState | None,
    instance_id: str,
    *,
    max_daily_queries: int | None = None,
    max_daily_grabs: int | None = None,
    now: datetime | None = None,
) -> IndexerQuotaStateDTO:
    current = _ensure_utc(now) or utcnow()
    if row is None:
        return IndexerQuotaStateDTO(
            instance_id=instance_id,
            queries_today=0,
            grabs_today=0,
            max_daily_queries=max_daily_queries,
            max_daily_grabs=max_daily_grabs,
            quota_reset_at=next_utc_midnight(current),
        )
    reset_at = _ensure_utc(row.quota_reset_at) or next_utc_midnight(current)
    if current >= reset_at:
        return IndexerQuotaStateDTO(
            instance_id=instance_id,
            queries_today=0,
            grabs_today=0,
            max_daily_queries=max_daily_queries,
            max_daily_grabs=max_daily_grabs,
            quota_reset_at=next_utc_midnight(current),
            paused_until=None,
            pause_reason=None,
        )
    paused = _ensure_utc(row.paused_until)
    if paused is not None and current >= paused:
        paused = None
        reason = None
    else:
        reason = row.pause_reason
    return IndexerQuotaStateDTO(
        instance_id=instance_id,
        queries_today=row.queries_today,
        grabs_today=row.grabs_today,
        max_daily_queries=max_daily_queries,
        max_daily_grabs=max_daily_grabs,
        quota_reset_at=reset_at,
        paused_until=paused,
        pause_reason=reason,
    )


class IndexerQuotaService:
    """Tracks per-indexer-instance daily query/grab usage with UTC midnight reset."""

    def __init__(self, db: DatabaseManager) -> None:
        self._db = db

    async def _get_or_reset_row(
        self,
        session: AsyncSession,
        instance_id: str,
        *,
        now: datetime,
    ) -> IndexerQuotaState:
        row = await session.get(IndexerQuotaState, instance_id)
        if row is None:
            row = IndexerQuotaState(
                instance_id=instance_id,
                queries_today=0,
                grabs_today=0,
                quota_reset_at=next_utc_midnight(now),
                updated_at=now,
            )
            session.add(row)
            return row

        reset_at = _ensure_utc(row.quota_reset_at)
        if reset_at is None or now >= reset_at:
            row.queries_today = 0
            row.grabs_today = 0
            row.quota_reset_at = next_utc_midnight(now)
            row.paused_until = None
            row.pause_reason = None
            row.updated_at = now
        elif row.paused_until is not None:
            paused = _ensure_utc(row.paused_until)
            if paused is not None and now >= paused:
                row.paused_until = None
                row.pause_reason = None
                row.updated_at = now
        return row

    async def get_quota(
        self,
        instance_id: str,
        *,
        max_daily_queries: int | None = None,
        max_daily_grabs: int | None = None,
        now: datetime | None = None,
    ) -> IndexerQuotaStateDTO:
        current = _ensure_utc(now) or utcnow()
        async with self._db.session() as session:
            row = await session.get(IndexerQuotaState, instance_id)
            return quota_row_to_dto(
                row,
                instance_id,
                max_daily_queries=max_daily_queries,
                max_daily_grabs=max_daily_grabs,
                now=current,
            )

    async def check_and_consume_query(
        self,
        instance_id: str,
        *,
        max_daily_queries: int | None,
        now: datetime | None = None,
    ) -> IndexerQuotaStateDTO:
        """Check pause & daily query cap, incrementing queries_today if allowed."""
        current = _ensure_utc(now) or utcnow()
        async with self._db.session() as session:
            row = await self._get_or_reset_row(session, instance_id, now=current)
            paused = _ensure_utc(row.paused_until)
            if paused is not None and current < paused:
                await session.commit()
                raise IndexerQuotaExceededError(
                    instance_id,
                    row.pause_reason
                    or f"Indexer quota paused until {paused.isoformat()}",
                    paused_until=paused,
                )
            if max_daily_queries is not None and row.queries_today >= max_daily_queries:
                reset_at = _ensure_utc(row.quota_reset_at) or next_utc_midnight(current)
                reason = (
                    f"Daily query limit reached ({row.queries_today}/{max_daily_queries}); "
                    f"resets at {reset_at.isoformat()}."
                )
                row.paused_until = reset_at
                row.pause_reason = reason
                row.updated_at = current
                await session.commit()
                raise IndexerQuotaExceededError(
                    instance_id, reason, paused_until=reset_at
                )

            row.queries_today += 1
            row.updated_at = current
            await session.commit()
            return quota_row_to_dto(
                row,
                instance_id,
                max_daily_queries=max_daily_queries,
                now=current,
            )

    async def check_and_consume_queries_batch(
        self,
        requests: list[tuple[str, int | None]],
        *,
        now: datetime | None = None,
    ) -> dict[str, IndexerQuotaExceededError]:
        """Batch-check & consume daily queries in one transaction to avoid write contention."""
        if not requests:
            return {}
        current = _ensure_utc(now) or utcnow()
        errors: dict[str, IndexerQuotaExceededError] = {}
        async with self._db.session() as session:
            for instance_id, max_daily_queries in requests:
                row = await self._get_or_reset_row(session, instance_id, now=current)
                paused = _ensure_utc(row.paused_until)
                if paused is not None and current < paused:
                    errors[instance_id] = IndexerQuotaExceededError(
                        instance_id,
                        row.pause_reason
                        or f"Indexer quota paused until {paused.isoformat()}",
                        paused_until=paused,
                    )
                    continue
                if max_daily_queries is not None and row.queries_today >= max_daily_queries:
                    reset_at = _ensure_utc(row.quota_reset_at) or next_utc_midnight(current)
                    reason = (
                        f"Daily query limit reached ({row.queries_today}/{max_daily_queries}); "
                        f"resets at {reset_at.isoformat()}."
                    )
                    row.paused_until = reset_at
                    row.pause_reason = reason
                    row.updated_at = current
                    errors[instance_id] = IndexerQuotaExceededError(
                        instance_id, reason, paused_until=reset_at
                    )
                    continue
                row.queries_today += 1
                row.updated_at = current
            await session.commit()
        return errors

    async def check_and_consume_grab(
        self,
        instance_id: str,
        *,
        max_daily_grabs: int | None,
        now: datetime | None = None,
    ) -> IndexerQuotaStateDTO:
        """Check pause & daily grab cap, incrementing grabs_today if allowed."""
        current = _ensure_utc(now) or utcnow()
        async with self._db.session() as session:
            row = await self._get_or_reset_row(session, instance_id, now=current)
            paused = _ensure_utc(row.paused_until)
            if paused is not None and current < paused:
                await session.commit()
                raise IndexerQuotaExceededError(
                    instance_id,
                    row.pause_reason
                    or f"Indexer quota paused until {paused.isoformat()}",
                    paused_until=paused,
                )
            if max_daily_grabs is not None and row.grabs_today >= max_daily_grabs:
                reset_at = _ensure_utc(row.quota_reset_at) or next_utc_midnight(current)
                reason = (
                    f"Daily grab limit reached ({row.grabs_today}/{max_daily_grabs}); "
                    f"resets at {reset_at.isoformat()}."
                )
                row.paused_until = reset_at
                row.pause_reason = reason
                row.updated_at = current
                await session.commit()
                raise IndexerQuotaExceededError(
                    instance_id, reason, paused_until=reset_at
                )

            row.grabs_today += 1
            row.updated_at = current
            await session.commit()
            return quota_row_to_dto(
                row,
                instance_id,
                max_daily_grabs=max_daily_grabs,
                now=current,
            )

    async def record_upstream_pause(
        self,
        instance_id: str,
        *,
        reason: str,
        retry_after_seconds: float | None = None,
        now: datetime | None = None,
    ) -> IndexerQuotaStateDTO:
        """Pause an indexer after an upstream quota error code (500/501/429)."""
        current = _ensure_utc(now) or utcnow()
        async with self._db.session() as session:
            row = await self._get_or_reset_row(session, instance_id, now=current)
            reset_at = _ensure_utc(row.quota_reset_at) or next_utc_midnight(current)
            if retry_after_seconds is not None and retry_after_seconds > 0:
                pause_until = min(reset_at, current + timedelta(seconds=retry_after_seconds))
            else:
                pause_until = reset_at
            row.paused_until = pause_until
            row.pause_reason = redact_string(reason)
            row.updated_at = current
            await session.commit()
            return quota_row_to_dto(row, instance_id, now=current)
