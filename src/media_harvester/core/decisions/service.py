"""Per-media Quality, Custom Format, Release Profile & Decision Engine orchestration service."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from media_harvester.core.config import MediaType
from media_harvester.core.db.base import utcnow
from media_harvester.core.db.engine import DatabaseManager
from media_harvester.core.db.models import (
    CustomFormat,
    QualityDefinition,
    QualityProfile,
    ReleaseProfile,
)
from media_harvester.core.decisions.defaults import (
    STARTER_QUALITY_DEFINITIONS,
    STARTER_QUALITY_PROFILES,
    build_profile_items,
)
from media_harvester.core.decisions.engine import DecisionEngine
from media_harvester.core.decisions.models import (
    CustomFormatConditionDTO,
    CustomFormatDTO,
    DecisionContext,
    EvaluatedCandidateDTO,
    PreferredTermDTO,
    QualityDefinitionDTO,
    QualityProfileDTO,
    QualityProfileItemDTO,
    ReleaseProfileDTO,
    SizingMode,
)
from media_harvester.core.decisions.parser import BaselineMediaParser, MediaParser
from media_harvester.core.decisions.specifications import (
    EvaluationSnapshot,
    validate_pattern_syntax,
)
from media_harvester.core.downloads.blocklist import BlocklistService
from media_harvester.core.downloads.service import DownloadOrchestrationService
from media_harvester.core.plugins.contracts import DownloadProtocol, ReleaseCandidate


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _qdef_to_dto(row: QualityDefinition) -> QualityDefinitionDTO:
    return QualityDefinitionDTO(
        definition_id=row.definition_id,
        media_type=cast(MediaType, row.media_type),
        quality_id=row.quality_id,
        title=row.title,
        rank=row.rank,
        sizing_mode=cast(SizingMode, row.sizing_mode),
        fallback_runtime_minutes=row.fallback_runtime_minutes,
        min_size=row.min_size,
        preferred_size=row.preferred_size,
        max_size=row.max_size,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def _qprof_to_dto(row: QualityProfile) -> QualityProfileDTO:
    raw_items = json.loads(row.items_json or "[]")
    items = [QualityProfileItemDTO.model_validate(x) for x in raw_items]
    raw_scores = json.loads(row.format_scores_json or "{}")
    scores = {str(k): int(v) for k, v in raw_scores.items()} if isinstance(raw_scores, dict) else {}
    return QualityProfileDTO(
        profile_id=row.profile_id,
        media_type=cast(MediaType, row.media_type),
        name=row.name,
        is_default=row.is_default,
        upgrade_allowed=row.upgrade_allowed,
        cutoff_quality_id=row.cutoff_quality_id,
        min_custom_format_score=row.min_custom_format_score,
        upgrade_until_custom_format_score=row.upgrade_until_custom_format_score,
        min_upgrade_format_score=row.min_upgrade_format_score,
        preferred_protocol=cast(DownloadProtocol, row.preferred_protocol),
        items=items,
        format_scores=scores,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def _cf_to_dto(row: CustomFormat) -> CustomFormatDTO:
    raw_conds = json.loads(row.conditions_json or "[]")
    conds = [CustomFormatConditionDTO.model_validate(c) for c in raw_conds]
    return CustomFormatDTO(
        format_id=row.format_id,
        media_type=cast(MediaType, row.media_type),
        name=row.name,
        include_when_renaming=row.include_when_renaming,
        conditions=conds,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


def _rp_to_dto(row: ReleaseProfile) -> ReleaseProfileDTO:
    must_c = [str(x) for x in json.loads(row.must_contain_json or "[]")]
    must_nc = [str(x) for x in json.loads(row.must_not_contain_json or "[]")]
    pref = [PreferredTermDTO.model_validate(x) for x in json.loads(row.preferred_json or "[]")]
    tags = [str(x) for x in json.loads(row.tags_json or "[]")]
    return ReleaseProfileDTO(
        profile_id=row.profile_id,
        media_type=cast(MediaType, row.media_type),
        name=row.name,
        enabled=row.enabled,
        must_contain=must_c,
        must_not_contain=must_nc,
        preferred=pref,
        tags=tags,
        created_at=_ensure_utc(row.created_at),
        updated_at=_ensure_utc(row.updated_at),
    )


class DecisionProfileService:
    """Manages per-media quality/format/release profiles and executes DecisionEngine."""

    def __init__(
        self,
        *,
        db: DatabaseManager,
        download_service: DownloadOrchestrationService | None = None,
        parsers: dict[MediaType, MediaParser] | None = None,
        engine: DecisionEngine | None = None,
    ) -> None:
        self._db = db
        self._download_service = download_service
        self._blocklist_service = BlocklistService()
        self._parsers: dict[MediaType, MediaParser] = dict(parsers or {})
        self._engine = engine or DecisionEngine()

    def get_parser(self, media_type: MediaType) -> MediaParser:
        parser = self._parsers.get(media_type)
        if parser is None:
            parser = BaselineMediaParser(media_type)
            self._parsers[media_type] = parser
        return parser

    def register_parser(self, media_type: MediaType, parser: MediaParser) -> None:
        self._parsers[media_type] = parser

    async def seed_defaults_for_media_type(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> None:
        """Idempotently seed starter Quality Definitions & default Quality Profile (FR-002)."""
        existing_defs = (
            await session.execute(
                select(QualityDefinition).where(QualityDefinition.media_type == media_type)
            )
        ).scalars().all()
        now = utcnow()
        if not existing_defs:
            for seed in STARTER_QUALITY_DEFINITIONS[media_type]:
                session.add(
                    QualityDefinition(
                        media_type=media_type,
                        quality_id=seed.quality_id,
                        title=seed.title,
                        rank=seed.rank,
                        sizing_mode=seed.sizing_mode,
                        fallback_runtime_minutes=seed.fallback_runtime_minutes,
                        min_size=seed.min_size,
                        preferred_size=seed.preferred_size,
                        max_size=seed.max_size,
                        created_at=now,
                        updated_at=now,
                    )
                )

        existing_profiles = (
            await session.execute(
                select(QualityProfile).where(QualityProfile.media_type == media_type)
            )
        ).scalars().all()
        if not existing_profiles:
            for pseed in STARTER_QUALITY_PROFILES[media_type]:
                items = build_profile_items(media_type, pseed)
                session.add(
                    QualityProfile(
                        media_type=media_type,
                        name=pseed.name,
                        is_default=pseed.is_default,
                        upgrade_allowed=pseed.upgrade_allowed,
                        cutoff_quality_id=pseed.cutoff_quality_id,
                        min_custom_format_score=0,
                        upgrade_until_custom_format_score=0,
                        min_upgrade_format_score=1,
                        preferred_protocol=pseed.preferred_protocol,
                        items_json=json.dumps([item.model_dump() for item in items]),
                        format_scores_json="{}",
                        created_at=now,
                        updated_at=now,
                    )
                )
        await session.commit()

    # --- Quality Definitions ---

    async def list_quality_definitions(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[QualityDefinitionDTO]:
        await self.seed_defaults_for_media_type(session, media_type)
        rows = (
            await session.execute(
                select(QualityDefinition)
                .where(QualityDefinition.media_type == media_type)
                .order_by(QualityDefinition.rank.asc(), QualityDefinition.quality_id.asc())
            )
        ).scalars().all()
        return [_qdef_to_dto(r) for r in rows]

    async def update_quality_definition(
        self,
        session: AsyncSession,
        media_type: MediaType,
        quality_id: str,
        *,
        title: str | None = None,
        sizing_mode: SizingMode | None = None,
        fallback_runtime_minutes: float | None = None,
        min_size: float,
        preferred_size: float,
        max_size: float,
    ) -> QualityDefinitionDTO | None:
        await self.seed_defaults_for_media_type(session, media_type)
        if max_size > 0.0 and min_size > max_size:
            raise ValueError("min_size cannot exceed max_size when max_size > 0")
        row = (
            await session.execute(
                select(QualityDefinition).where(
                    QualityDefinition.media_type == media_type,
                    QualityDefinition.quality_id == quality_id,
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        if title is not None and title.strip():
            row.title = title.strip()
        if sizing_mode is not None:
            row.sizing_mode = sizing_mode
        if fallback_runtime_minutes is not None:
            row.fallback_runtime_minutes = fallback_runtime_minutes
        row.min_size = min_size
        row.preferred_size = preferred_size
        row.max_size = max_size
        row.updated_at = utcnow()
        await session.commit()
        return _qdef_to_dto(row)

    # --- Quality Profiles ---

    async def list_quality_profiles(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[QualityProfileDTO]:
        await self.seed_defaults_for_media_type(session, media_type)
        rows = (
            await session.execute(
                select(QualityProfile)
                .where(QualityProfile.media_type == media_type)
                .order_by(QualityProfile.is_default.desc(), QualityProfile.name.asc())
            )
        ).scalars().all()
        return [_qprof_to_dto(r) for r in rows]

    async def create_quality_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        name: str,
        is_default: bool = False,
        upgrade_allowed: bool = True,
        cutoff_quality_id: str,
        min_custom_format_score: int = 0,
        upgrade_until_custom_format_score: int = 0,
        min_upgrade_format_score: int = 1,
        preferred_protocol: DownloadProtocol = "usenet",
        items: list[QualityProfileItemDTO],
        format_scores: dict[str, int],
    ) -> QualityProfileDTO:
        await self.seed_defaults_for_media_type(session, media_type)
        if is_default:
            existing = (
                await session.execute(
                    select(QualityProfile).where(
                        QualityProfile.media_type == media_type,
                        QualityProfile.is_default.is_(True),
                    )
                )
            ).scalars().all()
            for r in existing:
                r.is_default = False

        now = utcnow()
        row = QualityProfile(
            media_type=media_type,
            name=name.strip(),
            is_default=is_default,
            upgrade_allowed=upgrade_allowed,
            cutoff_quality_id=cutoff_quality_id,
            min_custom_format_score=min_custom_format_score,
            upgrade_until_custom_format_score=upgrade_until_custom_format_score,
            min_upgrade_format_score=min_upgrade_format_score,
            preferred_protocol=preferred_protocol,
            items_json=json.dumps([i.model_dump() for i in items]),
            format_scores_json=json.dumps({str(k): int(v) for k, v in format_scores.items()}),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        return _qprof_to_dto(row)

    async def update_quality_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
        *,
        name: str,
        is_default: bool,
        upgrade_allowed: bool,
        cutoff_quality_id: str,
        min_custom_format_score: int,
        upgrade_until_custom_format_score: int,
        min_upgrade_format_score: int,
        preferred_protocol: DownloadProtocol,
        items: list[QualityProfileItemDTO],
        format_scores: dict[str, int],
    ) -> QualityProfileDTO | None:
        row = await session.get(QualityProfile, profile_id)
        if row is None or row.media_type != media_type:
            return None
        if is_default and not row.is_default:
            others = (
                await session.execute(
                    select(QualityProfile).where(
                        QualityProfile.media_type == media_type,
                        QualityProfile.is_default.is_(True),
                    )
                )
            ).scalars().all()
            for o in others:
                o.is_default = False
        row.name = name.strip()
        row.is_default = is_default
        row.upgrade_allowed = upgrade_allowed
        row.cutoff_quality_id = cutoff_quality_id
        row.min_custom_format_score = min_custom_format_score
        row.upgrade_until_custom_format_score = upgrade_until_custom_format_score
        row.min_upgrade_format_score = min_upgrade_format_score
        row.preferred_protocol = preferred_protocol
        row.items_json = json.dumps([i.model_dump() for i in items])
        row.format_scores_json = json.dumps({str(k): int(v) for k, v in format_scores.items()})
        row.updated_at = utcnow()
        await session.commit()
        return _qprof_to_dto(row)

    async def delete_quality_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
    ) -> bool:
        row = await session.get(QualityProfile, profile_id)
        if row is None or row.media_type != media_type:
            return False
        if row.is_default:
            raise ValueError("Cannot delete the default Quality Profile.")
        await session.delete(row)
        await session.commit()
        return True

    # --- Custom Formats ---

    async def list_custom_formats(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[CustomFormatDTO]:
        rows = (
            await session.execute(
                select(CustomFormat)
                .where(CustomFormat.media_type == media_type)
                .order_by(CustomFormat.name.asc())
            )
        ).scalars().all()
        return [_cf_to_dto(r) for r in rows]

    async def create_custom_format(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        name: str,
        include_when_renaming: bool = False,
        conditions: list[CustomFormatConditionDTO],
    ) -> CustomFormatDTO:
        for cond in conditions:
            validate_pattern_syntax(cond.pattern, allow_slash_regex=False)
        now = utcnow()
        row = CustomFormat(
            media_type=media_type,
            name=name.strip(),
            include_when_renaming=include_when_renaming,
            conditions_json=json.dumps([c.model_dump() for c in conditions]),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        return _cf_to_dto(row)

    async def update_custom_format(
        self,
        session: AsyncSession,
        media_type: MediaType,
        format_id: str,
        *,
        name: str,
        include_when_renaming: bool,
        conditions: list[CustomFormatConditionDTO],
    ) -> CustomFormatDTO | None:
        for cond in conditions:
            validate_pattern_syntax(cond.pattern, allow_slash_regex=False)
        row = await session.get(CustomFormat, format_id)
        if row is None or row.media_type != media_type:
            return None
        row.name = name.strip()
        row.include_when_renaming = include_when_renaming
        row.conditions_json = json.dumps([c.model_dump() for c in conditions])
        row.updated_at = utcnow()
        await session.commit()
        return _cf_to_dto(row)

    async def delete_custom_format(
        self,
        session: AsyncSession,
        media_type: MediaType,
        format_id: str,
    ) -> bool:
        row = await session.get(CustomFormat, format_id)
        if row is None or row.media_type != media_type:
            return False
        await session.delete(row)
        await session.commit()
        return True

    # --- Release Profiles ---

    async def list_release_profiles(
        self,
        session: AsyncSession,
        media_type: MediaType,
    ) -> list[ReleaseProfileDTO]:
        rows = (
            await session.execute(
                select(ReleaseProfile)
                .where(ReleaseProfile.media_type == media_type)
                .order_by(ReleaseProfile.name.asc())
            )
        ).scalars().all()
        return [_rp_to_dto(r) for r in rows]

    async def create_release_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        *,
        name: str,
        enabled: bool = True,
        must_contain: list[str],
        must_not_contain: list[str],
        preferred: list[PreferredTermDTO],
        tags: list[str],
    ) -> ReleaseProfileDTO:
        for t in [*must_contain, *must_not_contain, *(p.term for p in preferred)]:
            if t.strip():
                validate_pattern_syntax(t, allow_slash_regex=True)
        now = utcnow()
        row = ReleaseProfile(
            media_type=media_type,
            name=name.strip(),
            enabled=enabled,
            must_contain_json=json.dumps([t.strip() for t in must_contain if t.strip()]),
            must_not_contain_json=json.dumps([t.strip() for t in must_not_contain if t.strip()]),
            preferred_json=json.dumps([p.model_dump() for p in preferred]),
            tags_json=json.dumps(sorted({t.strip().lower() for t in tags if t.strip()})),
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        await session.commit()
        return _rp_to_dto(row)

    async def update_release_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
        *,
        name: str,
        enabled: bool,
        must_contain: list[str],
        must_not_contain: list[str],
        preferred: list[PreferredTermDTO],
        tags: list[str],
    ) -> ReleaseProfileDTO | None:
        for t in [*must_contain, *must_not_contain, *(p.term for p in preferred)]:
            if t.strip():
                validate_pattern_syntax(t, allow_slash_regex=True)
        row = await session.get(ReleaseProfile, profile_id)
        if row is None or row.media_type != media_type:
            return None
        row.name = name.strip()
        row.enabled = enabled
        row.must_contain_json = json.dumps([t.strip() for t in must_contain if t.strip()])
        row.must_not_contain_json = json.dumps([t.strip() for t in must_not_contain if t.strip()])
        row.preferred_json = json.dumps([p.model_dump() for p in preferred])
        row.tags_json = json.dumps(sorted({t.strip().lower() for t in tags if t.strip()}))
        row.updated_at = utcnow()
        await session.commit()
        return _rp_to_dto(row)

    async def delete_release_profile(
        self,
        session: AsyncSession,
        media_type: MediaType,
        profile_id: str,
    ) -> bool:
        row = await session.get(ReleaseProfile, profile_id)
        if row is None or row.media_type != media_type:
            return False
        await session.delete(row)
        await session.commit()
        return True

    # --- Batch Decision Engine Evaluation ---

    async def evaluate_candidates(
        self,
        media_type: MediaType,
        candidates: Sequence[ReleaseCandidate],
        *,
        quality_profile_id: str | None = None,
        context: DecisionContext | None = None,
    ) -> tuple[QualityProfileDTO, list[EvaluatedCandidateDTO], float]:
        """Load one batch snapshot and evaluate+rank all candidates deterministically."""
        start = time.perf_counter()
        ctx = context or DecisionContext(media_type=media_type)

        async with self._db.session() as session:
            qdefs = await self.list_quality_definitions(session, media_type)
            profiles = await self.list_quality_profiles(session, media_type)
            cfs = await self.list_custom_formats(session, media_type)
            rps = await self.list_release_profiles(session, media_type)
            bl_entries = await self._blocklist_service.list_entries(session, media_type)

            available_protocols: set[DownloadProtocol] = set()
            if self._download_service is not None:
                clients = await self._download_service.list_clients(
                    session, media_type=media_type
                )
                for c in clients:
                    if c.enabled and c.status == "active":
                        available_protocols.add(c.protocol)

        selected_profile: QualityProfileDTO | None = None
        if quality_profile_id:
            selected_profile = next(
                (p for p in profiles if p.profile_id == quality_profile_id), None
            )
            if selected_profile is None:
                raise KeyError(
                    f"Quality Profile '{quality_profile_id}' not found for {media_type}."
                )
        else:
            selected_profile = next((p for p in profiles if p.is_default), profiles[0])

        snapshot = EvaluationSnapshot.build(
            quality_profile=selected_profile,
            quality_defs=qdefs,
            custom_formats=cfs,
            release_profiles=rps,
            blocklist_entries=bl_entries,
            available_protocols=available_protocols,
            parser=self.get_parser(media_type),
        )
        ranked = self._engine.evaluate_many(candidates, snapshot, ctx)
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 2)
        return selected_profile, ranked, elapsed_ms
