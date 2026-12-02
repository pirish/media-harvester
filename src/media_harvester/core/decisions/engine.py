"""Stateless, deterministic Release Decision Engine (FR-004, FR-005, SC-001)."""

from __future__ import annotations

from collections.abc import Sequence

from media_harvester.core.decisions.models import (
    DecisionContext,
    DecisionRejection,
    DecisionResult,
    EvaluatedCandidateDTO,
)
from media_harvester.core.decisions.specifications import (
    DEFAULT_SPECIFICATIONS,
    CandidateEvaluationState,
    EvaluationSnapshot,
    ReleaseSpecification,
)
from media_harvester.core.plugins.contracts import ReleaseCandidate


class DecisionEngine:
    """Evaluates and deterministically ranks ReleaseCandidates in <150ms per 500 items."""

    def __init__(
        self,
        specifications: Sequence[ReleaseSpecification] = DEFAULT_SPECIFICATIONS,
    ) -> None:
        self._specifications: tuple[ReleaseSpecification, ...] = tuple(specifications)

    def evaluate_one(
        self,
        candidate: ReleaseCandidate,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> EvaluatedCandidateDTO:
        parsed = snapshot.parser.parse_release(candidate.title, categories=candidate.categories)
        state = CandidateEvaluationState(candidate=candidate, parsed=parsed)
        rejections: list[DecisionRejection] = []

        for spec in self._specifications:
            spec_rejections = spec.evaluate(state, snapshot, context)
            if spec_rejections:
                rejections.extend(spec_rejections)

        total_score = state.custom_format_score + state.release_profile_score
        decision = DecisionResult(
            approved=len(rejections) == 0,
            quality_id=parsed.quality_id,
            quality_title=parsed.quality_title,
            is_proper=parsed.is_proper,
            is_repack=parsed.is_repack,
            matched_custom_formats=state.matched_custom_formats,
            custom_format_score=state.custom_format_score,
            release_profile_score=state.release_profile_score,
            total_score=total_score,
            rejections=rejections,
        )
        return EvaluatedCandidateDTO(candidate=candidate, decision=decision)

    @staticmethod
    def _ranking_key(
        item: EvaluatedCandidateDTO,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> tuple[int, int, int, int, int, float, float, int, str]:
        """Deterministic multi-factor ranking key (higher values sorted first, except final guid).

        Order:
        1. Approved before Rejected
        2. Quality rank
        3. Total Custom Format + Release Profile score
        4. Protocol preference
        5. Proper / Repack revision priority
        6. Seeders (torrent) or freshness (usenet)
        7. Size proximity to preferred_size (closer = higher)
        8. Indexer priority (lower number = higher priority)
        9. Stable tie-breaker on guid/title
        """
        cand = item.candidate
        dec = item.decision
        approved_rank = 1 if dec.approved else 0
        quality_rank = snapshot.quality_rank_map.get(dec.quality_id, 0)
        pref_proto = snapshot.quality_profile.preferred_protocol
        proto_rank = 1 if cand.protocol == pref_proto else 0
        proper_rank = 1 if (dec.is_proper or dec.is_repack) else 0

        if cand.protocol == "torrent":
            swarm_or_age = float(cand.seeders or 0)
        else:
            # Fresher usenet posts rank higher; unknown age treated neutrally
            swarm_or_age = -float(cand.age_hours) if cand.age_hours is not None else -1e9

        size_pref_score = 0.0
        qdef = snapshot.quality_defs.get(dec.quality_id)
        if qdef is not None and qdef.preferred_size > 0.0 and cand.size_bytes is not None:
            mult = 1.0
            if qdef.sizing_mode == "mb_per_minute":
                mult = context.duration_minutes or qdef.fallback_runtime_minutes or 0.0
            elif qdef.sizing_mode == "mb_per_hour":
                rt = context.duration_minutes or qdef.fallback_runtime_minutes or 0.0
                mult = rt / 60.0
            if mult > 0.0:
                target_mb = qdef.preferred_size * mult
                actual_mb = cand.size_bytes / 1_048_576.0
                size_pref_score = -abs(actual_mb - target_mb)
        elif cand.size_bytes is not None:
            size_pref_score = float(cand.size_bytes) / 1e12

        return (
            -approved_rank,
            -quality_rank,
            -dec.total_score,
            -proto_rank,
            -proper_rank,
            -swarm_or_age,
            -size_pref_score,
            cand.indexer_priority,
            f"{cand.guid}|{cand.title}",
        )

    def evaluate_many(
        self,
        candidates: Sequence[ReleaseCandidate],
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[EvaluatedCandidateDTO]:
        evaluated = [self.evaluate_one(c, snapshot, context) for c in candidates]
        evaluated.sort(key=lambda item: self._ranking_key(item, snapshot, context))
        return evaluated
