"""Per-media Blocklist service with multi-key matching (Clarification Q4)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Literal, cast

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.models import BlocklistEntry
from media_harvester.core.downloads.models import BlocklistEntryDTO
from media_harvester.core.logging import redact_string
from media_harvester.core.plugins.contracts import DownloadProtocol

_WS_RE = re.compile(r"\s+")


def normalize_release_title(title: str) -> str:
    return _WS_RE.sub(" ", title.strip()).lower()


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def blocklist_row_to_dto(row: BlocklistEntry) -> BlocklistEntryDTO:
    return BlocklistEntryDTO(
        entry_id=row.entry_id,
        media_type=cast(MediaType, row.media_type),
        indexer_id=row.indexer_id,
        release_guid=row.release_guid,
        info_hash=row.info_hash,
        release_title=row.release_title,
        size_bytes=row.size_bytes,
        protocol=cast(DownloadProtocol, row.protocol),
        reason=row.reason,
        source=cast(Literal["automatic", "manual"], row.source),
        created_at=_ensure_utc(row.created_at),
    )


class BlocklistService:
    """Manages per-media rejected/failed releases with multi-key cross-indexer matching."""

    async def find_match(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType,
        protocol: DownloadProtocol,
        release_title: str,
        indexer_id: str | None = None,
        release_guid: str | None = None,
        info_hash: str | None = None,
        size_bytes: int | None = None,
    ) -> BlocklistEntryDTO | None:
        """Match within media_type by (indexer_id, guid), info_hash, or (title, protocol, size)."""
        conditions: list[ColumnElement[bool]] = []
        if indexer_id and release_guid:
            conditions.append(
                (BlocklistEntry.indexer_id == indexer_id)
                & (BlocklistEntry.release_guid == release_guid)
            )
        if info_hash and info_hash.strip():
            conditions.append(BlocklistEntry.info_hash == info_hash.strip().lower())
        norm_title = normalize_release_title(release_title)
        if norm_title and size_bytes is not None:
            conditions.append(
                (BlocklistEntry.normalized_title == norm_title)
                & (BlocklistEntry.protocol == protocol)
                & (BlocklistEntry.size_bytes == size_bytes)
            )
        if not conditions:
            return None

        stmt = (
            select(BlocklistEntry)
            .where(BlocklistEntry.media_type == media_type, or_(*conditions))
            .limit(1)
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        return blocklist_row_to_dto(row) if row is not None else None

    async def add_entry(
        self,
        session: AsyncSession,
        *,
        media_type: MediaType,
        protocol: DownloadProtocol,
        release_title: str,
        reason: str,
        source: Literal["automatic", "manual"] = "automatic",
        indexer_id: str | None = None,
        release_guid: str | None = None,
        info_hash: str | None = None,
        size_bytes: int | None = None,
    ) -> BlocklistEntryDTO:
        existing = await self.find_match(
            session,
            media_type=media_type,
            protocol=protocol,
            release_title=release_title,
            indexer_id=indexer_id,
            release_guid=release_guid,
            info_hash=info_hash,
            size_bytes=size_bytes,
        )
        if existing is not None:
            return existing

        row = BlocklistEntry(
            media_type=media_type,
            indexer_id=indexer_id or None,
            release_guid=release_guid or None,
            info_hash=info_hash.strip().lower() if info_hash and info_hash.strip() else None,
            release_title=release_title.strip(),
            normalized_title=normalize_release_title(release_title),
            size_bytes=size_bytes,
            protocol=protocol,
            reason=redact_string(reason),
            source=source,
            created_at=utcnow(),
        )
        session.add(row)
        await session.commit()
        return blocklist_row_to_dto(row)

    async def list_entries(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[BlocklistEntryDTO]:
        stmt = (
            select(BlocklistEntry)
            .where(BlocklistEntry.media_type == media_type)
            .order_by(BlocklistEntry.created_at.desc())
        )
        rows = (await session.execute(stmt)).scalars().all()
        return [blocklist_row_to_dto(r) for r in rows]

    async def delete_entry(
        self,
        session: AsyncSession,
        media_type: MediaType,
        entry_id: str,
    ) -> bool:
        row = await session.get(BlocklistEntry, entry_id)
        if row is None or row.media_type != media_type:
            return False
        await session.delete(row)
        await session.commit()
        return True
