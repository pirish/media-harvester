"""Composable ReleaseSpecification pipeline for the Decision Engine (FR-004, Q1, Q2)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from media_harvester.core.decisions.models import (
    CustomFormatConditionDTO,
    CustomFormatDTO,
    DecisionContext,
    DecisionRejection,
    ParsedReleaseInfo,
    QualityDefinitionDTO,
    QualityProfileDTO,
    ReleaseProfileDTO,
)
from media_harvester.core.decisions.parser import MediaParser
from media_harvester.core.downloads.blocklist import normalize_release_title
from media_harvester.core.downloads.models import BlocklistEntryDTO
from media_harvester.core.plugins.contracts import DownloadProtocol, ReleaseCandidate

_MAX_REGEX_TARGET_LEN = 1024


def compile_term_pattern(term: str) -> re.Pattern[str]:
    """Compile either a `/regex/` expression or a case-insensitive literal substring pattern."""
    raw = term.strip()
    if len(raw) >= 2 and raw.startswith("/") and raw.endswith("/"):
        return re.compile(raw[1:-1], re.IGNORECASE)
    return re.compile(re.escape(raw), re.IGNORECASE)


def validate_pattern_syntax(pattern: str, *, allow_slash_regex: bool = True) -> None:
    """Validate regex syntax at save time so malformed rules fail fast with 422."""
    raw = pattern.strip()
    if not raw:
        raise ValueError("Pattern cannot be empty.")
    try:
        if allow_slash_regex and len(raw) >= 2 and raw.startswith("/") and raw.endswith("/"):
            re.compile(raw[1:-1], re.IGNORECASE)
        elif not allow_slash_regex:
            re.compile(raw, re.IGNORECASE)
    except re.error as exc:
        raise ValueError(f"Invalid regular expression '{raw}': {exc}") from exc


@dataclass(slots=True)
class CompiledCondition:
    dto: CustomFormatConditionDTO
    regex: re.Pattern[str]


@dataclass(slots=True)
class CompiledCustomFormat:
    dto: CustomFormatDTO
    required_conditions: list[CompiledCondition]
    optional_conditions: list[CompiledCondition]


@dataclass(slots=True)
class CompiledReleaseProfile:
    dto: ReleaseProfileDTO
    tags_lower: frozenset[str]
    must_contain: list[tuple[str, re.Pattern[str]]]
    must_not_contain: list[tuple[str, re.Pattern[str]]]
    preferred: list[tuple[str, re.Pattern[str], int]]


@dataclass(slots=True)
class BlocklistSnapshot:
    """In-memory multi-key blocklist index for O(1) per-candidate checks (Feature 004 Q4)."""

    guid_keys: set[tuple[str, str]] = field(default_factory=set)
    info_hashes: set[str] = field(default_factory=set)
    title_proto_size: set[tuple[str, str, int]] = field(default_factory=set)

    @classmethod
    def from_entries(cls, entries: list[BlocklistEntryDTO]) -> BlocklistSnapshot:
        snap = cls()
        for entry in entries:
            if entry.indexer_id and entry.release_guid:
                snap.guid_keys.add((entry.indexer_id, entry.release_guid))
            if entry.info_hash:
                snap.info_hashes.add(entry.info_hash.strip().lower())
            if entry.size_bytes is not None:
                norm_title = normalize_release_title(entry.release_title)
                if norm_title:
                    snap.title_proto_size.add((norm_title, entry.protocol, entry.size_bytes))
        return snap

    def is_blocked(self, candidate: ReleaseCandidate) -> bool:
        if candidate.indexer_id and candidate.guid and (
            candidate.indexer_id,
            candidate.guid,
        ) in self.guid_keys:
            return True
        if candidate.info_hash and candidate.info_hash.strip().lower() in self.info_hashes:
            return True
        if candidate.size_bytes is not None:
            norm = normalize_release_title(candidate.title)
            if (norm, candidate.protocol, candidate.size_bytes) in self.title_proto_size:
                return True
        return False


@dataclass(slots=True)
class EvaluationSnapshot:
    """Pre-loaded, pre-compiled evaluation context for <150ms 500-candidate runs (SC-001)."""

    quality_profile: QualityProfileDTO
    quality_defs: dict[str, QualityDefinitionDTO]
    quality_rank_map: dict[str, int]
    allowed_quality_ids: frozenset[str]
    cutoff_rank: int
    custom_formats: list[CompiledCustomFormat]
    release_profiles: list[CompiledReleaseProfile]
    blocklist: BlocklistSnapshot
    available_protocols: frozenset[DownloadProtocol]
    parser: MediaParser

    @classmethod
    def build(
        cls,
        *,
        quality_profile: QualityProfileDTO,
        quality_defs: list[QualityDefinitionDTO],
        custom_formats: list[CustomFormatDTO],
        release_profiles: list[ReleaseProfileDTO],
        blocklist_entries: list[BlocklistEntryDTO],
        available_protocols: set[DownloadProtocol],
        parser: MediaParser,
    ) -> EvaluationSnapshot:
        def_map = {qd.quality_id: qd for qd in quality_defs}
        rank_map: dict[str, int] = {}
        allowed: set[str] = set()
        cutoff_rank = 0

        for idx, item in enumerate(quality_profile.items, start=1):
            for qid in item.quality_ids:
                rank_map[qid] = idx
                if item.allowed:
                    allowed.add(qid)
            if item.id == quality_profile.cutoff_quality_id or (
                quality_profile.cutoff_quality_id in item.quality_ids
            ):
                cutoff_rank = idx

        compiled_cfs: list[CompiledCustomFormat] = []
        for cf in custom_formats:
            req_list: list[CompiledCondition] = []
            opt_list: list[CompiledCondition] = []
            for cond in cf.conditions:
                try:
                    compiled = re.compile(cond.pattern, re.IGNORECASE)
                except re.error:
                    compiled = re.compile(re.escape(cond.pattern), re.IGNORECASE)
                cc = CompiledCondition(dto=cond, regex=compiled)
                if cond.required:
                    req_list.append(cc)
                else:
                    opt_list.append(cc)
            compiled_cfs.append(
                CompiledCustomFormat(
                    dto=cf,
                    required_conditions=req_list,
                    optional_conditions=opt_list,
                )
            )

        compiled_rps: list[CompiledReleaseProfile] = []
        for rp in release_profiles:
            if not rp.enabled:
                continue
            compiled_rps.append(
                CompiledReleaseProfile(
                    dto=rp,
                    tags_lower=frozenset(t.strip().lower() for t in rp.tags if t.strip()),
                    must_contain=[
                        (t, compile_term_pattern(t)) for t in rp.must_contain if t.strip()
                    ],
                    must_not_contain=[
                        (t, compile_term_pattern(t)) for t in rp.must_not_contain if t.strip()
                    ],
                    preferred=[
                        (p.term, compile_term_pattern(p.term), p.score)
                        for p in rp.preferred
                        if p.term.strip()
                    ],
                )
            )

        return cls(
            quality_profile=quality_profile,
            quality_defs=def_map,
            quality_rank_map=rank_map,
            allowed_quality_ids=frozenset(allowed),
            cutoff_rank=cutoff_rank,
            custom_formats=compiled_cfs,
            release_profiles=compiled_rps,
            blocklist=BlocklistSnapshot.from_entries(blocklist_entries),
            available_protocols=frozenset(available_protocols),
            parser=parser,
        )


@dataclass(slots=True)
class CandidateEvaluationState:
    """Mutable per-candidate scratch state accumulated across specifications."""

    candidate: ReleaseCandidate
    parsed: ParsedReleaseInfo
    matched_custom_formats: list[str] = field(default_factory=list)
    custom_format_score: int = 0
    release_profile_score: int = 0


class ReleaseSpecification(Protocol):
    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]: ...


def _condition_target_value(
    cond: CustomFormatConditionDTO,
    candidate: ReleaseCandidate,
    parsed: ParsedReleaseInfo,
) -> str:
    ctype = cond.condition_type
    if ctype == "release_title":
        return candidate.title[:_MAX_REGEX_TARGET_LEN]
    if ctype == "release_group":
        return parsed.release_group or ""
    if ctype == "source":
        return parsed.source or ""
    if ctype == "resolution":
        return parsed.resolution or ""
    if ctype == "codec":
        return parsed.codec or ""
    if ctype == "edition":
        return parsed.edition or ""
    if ctype == "language":
        return parsed.language or ""
    if ctype == "indexer_flag":
        return " ".join(candidate.flags)
    if ctype == "quality_modifier":
        return parsed.quality_modifier or ""
    return ""


def _evaluate_condition(
    cc: CompiledCondition,
    candidate: ReleaseCandidate,
    parsed: ParsedReleaseInfo,
) -> bool:
    target = _condition_target_value(cc.dto, candidate, parsed)
    raw_match = bool(cc.regex.search(target)) if target else False
    return (not raw_match) if cc.dto.negate else raw_match


def evaluate_custom_format(
    cf: CompiledCustomFormat,
    candidate: ReleaseCandidate,
    parsed: ParsedReleaseInfo,
) -> bool:
    """Clarification Q2: ALL required conditions match AND (>=1 optional if any exist)."""
    if not cf.required_conditions and not cf.optional_conditions:
        return False
    for req in cf.required_conditions:
        if not _evaluate_condition(req, candidate, parsed):
            return False
    if cf.optional_conditions:
        return any(_evaluate_condition(opt, candidate, parsed) for opt in cf.optional_conditions)
    return True


class EntityMatchSpecification:
    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        ok, reason = snapshot.parser.matches_target(
            state.parsed,
            expected_title=context.expected_title,
            expected_year=context.expected_year,
            expected_external_ids=context.expected_external_ids,
        )
        if not ok:
            return [
                DecisionRejection(
                    code="ENTITY_MISMATCH",
                    message=reason or "Release does not match requested media item.",
                    severity="permanent",
                )
            ]
        return []


class BlocklistSpecification:
    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        if snapshot.blocklist.is_blocked(state.candidate):
            return [
                DecisionRejection(
                    code="BLOCKLISTED",
                    message="Release is on the media domain Blocklist.",
                    severity="permanent",
                )
            ]
        return []


class ProtocolClientAvailabilitySpecification:
    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        if not context.enforce_client_availability:
            return []
        if state.candidate.protocol not in snapshot.available_protocols:
            return [
                DecisionRejection(
                    code="NO_DOWNLOAD_CLIENT",
                    message=(
                        f"No healthy enabled {state.candidate.protocol} download client "
                        f"is configured for {context.media_type}."
                    ),
                    severity="temporary",
                )
            ]
        return []


class QualityAllowedSpecification:
    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        qid = state.parsed.quality_id
        if qid == "unknown" or qid not in snapshot.allowed_quality_ids:
            return [
                DecisionRejection(
                    code="QUALITY_NOT_ALLOWED",
                    message=(
                        f"Quality '{state.parsed.quality_title}' is not allowed by "
                        f"profile '{snapshot.quality_profile.name}'."
                    ),
                    severity="permanent",
                )
            ]
        return []


class CustomFormatScoreSpecification:
    """Computes matched Custom Formats & scores, then checks min_custom_format_score."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        matched_names: list[str] = []
        total_cf_score = 0
        weights = snapshot.quality_profile.format_scores
        for cf in snapshot.custom_formats:
            if evaluate_custom_format(cf, state.candidate, state.parsed):
                matched_names.append(cf.dto.name)
                total_cf_score += int(weights.get(cf.dto.format_id, 0))

        state.matched_custom_formats = matched_names
        state.custom_format_score = total_cf_score

        min_score = snapshot.quality_profile.min_custom_format_score
        if total_cf_score < min_score:
            return [
                DecisionRejection(
                    code="CUSTOM_FORMAT_SCORE_BELOW_MIN",
                    message=(
                        f"Custom Format score ({total_cf_score}) is below profile minimum "
                        f"({min_score})."
                    ),
                    severity="permanent",
                )
            ]
        return []


class UpgradeCutoffSpecification:
    """Evaluates upgrade eligibility against existing quality & Custom Format cutoff."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        if not context.existing_quality_id:
            return []

        profile = snapshot.quality_profile
        existing_rank = snapshot.quality_rank_map.get(context.existing_quality_id, 0)
        cand_rank = snapshot.quality_rank_map.get(state.parsed.quality_id, 0)

        if not profile.upgrade_allowed:
            return [
                DecisionRejection(
                    code="UPGRADES_DISABLED",
                    message=f"Upgrades are disabled in profile '{profile.name}'.",
                    severity="permanent",
                )
            ]

        existing_cf = context.existing_custom_format_score or 0
        cf_upgrade_allowed = (
            profile.upgrade_until_custom_format_score > 0
            and existing_cf < profile.upgrade_until_custom_format_score
            and state.custom_format_score - existing_cf >= profile.min_upgrade_format_score
        )

        # Already at or above quality cutoff
        if snapshot.cutoff_rank > 0 and existing_rank >= snapshot.cutoff_rank:
            if cand_rank >= existing_rank and cf_upgrade_allowed:
                return []
            return [
                DecisionRejection(
                    code="CUTOFF_ALREADY_MET",
                    message=(
                        f"Existing quality already meets cutoff '{profile.cutoff_quality_id}' "
                        f"without a Custom Format score upgrade."
                    ),
                    severity="permanent",
                )
            ]

        if cand_rank > existing_rank:
            return []
        if cand_rank == existing_rank and (
            cf_upgrade_allowed or state.parsed.is_proper or state.parsed.is_repack
        ):
            return []

        return [
            DecisionRejection(
                code="NOT_AN_UPGRADE",
                message=(
                    f"Quality '{state.parsed.quality_title}' is not an upgrade over "
                    f"existing quality '{context.existing_quality_id}'."
                ),
                severity="permanent",
            )
        ]


class SizeBoundsSpecification:
    """Clarification Q1: mb_per_minute (with fallback runtime) or total_mb."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        size_bytes = state.candidate.size_bytes
        if size_bytes is None:
            return []
        qdef = snapshot.quality_defs.get(state.parsed.quality_id)
        if qdef is None:
            return []

        multiplier = 1.0
        if qdef.sizing_mode == "mb_per_minute":
            runtime = context.duration_minutes or qdef.fallback_runtime_minutes
            if runtime is None or runtime <= 0.0:
                return []
            multiplier = runtime
        elif qdef.sizing_mode == "mb_per_hour":
            runtime = context.duration_minutes or qdef.fallback_runtime_minutes
            if runtime is None or runtime <= 0.0:
                return []
            multiplier = runtime / 60.0

        size_mb = size_bytes / 1_048_576.0
        min_mb = qdef.min_size * multiplier
        max_mb = qdef.max_size * multiplier

        rejections: list[DecisionRejection] = []
        if qdef.min_size > 0.0 and size_mb < min_mb:
            rejections.append(
                DecisionRejection(
                    code="SIZE_BELOW_MIN",
                    message=(
                        f"Size {size_mb:.1f} MB is below quality minimum {min_mb:.1f} MB "
                        f"for {qdef.title}."
                    ),
                    severity="permanent",
                )
            )
        if qdef.max_size > 0.0 and size_mb > max_mb:
            rejections.append(
                DecisionRejection(
                    code="SIZE_EXCEEDS_MAX",
                    message=(
                        f"Size {size_mb:.1f} MB exceeds quality maximum {max_mb:.1f} MB "
                        f"for {qdef.title}."
                    ),
                    severity="permanent",
                )
            )
        return rejections


class ReleaseProfileSpecification:
    """Evaluates tag-scoped must_contain, must_not_contain, and additive preferred terms."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        item_tags = {t.strip().lower() for t in context.tags if t.strip()}
        title = state.candidate.title[:_MAX_REGEX_TARGET_LEN]
        rejections: list[DecisionRejection] = []
        rp_score = 0

        for rp in snapshot.release_profiles:
            if rp.tags_lower and not rp.tags_lower.intersection(item_tags):
                continue

            if rp.must_contain and not any(pat.search(title) for _, pat in rp.must_contain):
                terms_str = ", ".join(term for term, _ in rp.must_contain)
                rejections.append(
                    DecisionRejection(
                        code="RELEASE_PROFILE_MUST_CONTAIN",
                        message=(
                            f"Release does not contain any required term from "
                            f"'{rp.dto.name}': [{terms_str}]."
                        ),
                        severity="permanent",
                    )
                )

            for term, pat in rp.must_not_contain:
                if pat.search(title):
                    rejections.append(
                        DecisionRejection(
                            code="RELEASE_PROFILE_MUST_NOT_CONTAIN",
                            message=(
                                f"Release matches rejected term '{term}' in "
                                f"Release Profile '{rp.dto.name}'."
                            ),
                            severity="permanent",
                        )
                    )

            for _, pat, score in rp.preferred:
                if pat.search(title):
                    rp_score += score

        state.release_profile_score = rp_score
        return rejections


class SeederRetentionSpecification:
    """Checks torrent minimum seeders and optional Usenet max retention age."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        cand = state.candidate
        rejections: list[DecisionRejection] = []

        if cand.protocol == "torrent":
            min_seeders = cand.minimum_seeders
            if (
                min_seeders is not None
                and min_seeders > 0
                and cand.seeders is not None
                and cand.seeders < min_seeders
            ):
                rejections.append(
                    DecisionRejection(
                        code="INSUFFICIENT_SEEDERS",
                        message=f"Below minimum seeders ({cand.seeders} < {min_seeders}).",
                        severity="temporary",
                    )
                )
        elif (
            cand.protocol == "usenet"
            and context.max_usenet_age_days is not None
            and context.max_usenet_age_days > 0
            and cand.age_hours is not None
        ):
            age_days = cand.age_hours / 24.0
            if age_days > context.max_usenet_age_days:
                rejections.append(
                    DecisionRejection(
                        code="EXCEEDS_RETENTION",
                        message=(
                            f"Usenet age ({age_days:.1f}d) exceeds retention limit "
                            f"({context.max_usenet_age_days}d)."
                        ),
                        severity="permanent",
                    )
                )

        return rejections


_LANGUAGE_ALIASES: dict[str, tuple[str, str]] = {
    "en": ("en", "English"),
    "eng": ("en", "English"),
    "english": ("en", "English"),
    "es": ("es", "Spanish"),
    "spa": ("es", "Spanish"),
    "spanish": ("es", "Spanish"),
    "espanol": ("es", "Spanish"),
    "español": ("es", "Spanish"),
    "de": ("de", "German"),
    "deu": ("de", "German"),
    "ger": ("de", "German"),
    "german": ("de", "German"),
    "deutsch": ("de", "German"),
    "fr": ("fr", "French"),
    "fra": ("fr", "French"),
    "fre": ("fr", "French"),
    "french": ("fr", "French"),
    "francais": ("fr", "French"),
    "français": ("fr", "French"),
    "it": ("it", "Italian"),
    "ita": ("it", "Italian"),
    "italian": ("it", "Italian"),
    "italiano": ("it", "Italian"),
    "pt": ("pt", "Portuguese"),
    "por": ("pt", "Portuguese"),
    "portuguese": ("pt", "Portuguese"),
    "ru": ("ru", "Russian"),
    "rus": ("ru", "Russian"),
    "russian": ("ru", "Russian"),
    "ja": ("ja", "Japanese"),
    "jp": ("ja", "Japanese"),
    "jpn": ("ja", "Japanese"),
    "japanese": ("ja", "Japanese"),
    "zh": ("zh", "Chinese"),
    "zho": ("zh", "Chinese"),
    "chi": ("zh", "Chinese"),
    "chinese": ("zh", "Chinese"),
    "nl": ("nl", "Dutch"),
    "nld": ("nl", "Dutch"),
    "dut": ("nl", "Dutch"),
    "dutch": ("nl", "Dutch"),
    "pl": ("pl", "Polish"),
    "pol": ("pl", "Polish"),
    "polish": ("pl", "Polish"),
    "sv": ("sv", "Swedish"),
    "swe": ("sv", "Swedish"),
    "swedish": ("sv", "Swedish"),
    "ko": ("ko", "Korean"),
    "kor": ("ko", "Korean"),
    "korean": ("ko", "Korean"),
}


def canonicalize_language(raw: str) -> tuple[str, str]:
    """Return `(iso2_code, display_name)` for a language code or name."""
    cleaned = raw.strip().lower().replace("_", "-")
    if "-" in cleaned:
        cleaned = cleaned.split("-", 1)[0]
    if cleaned in _LANGUAGE_ALIASES:
        return _LANGUAGE_ALIASES[cleaned]
    return (cleaned or "en", raw.strip().title() if raw.strip() else "English")


class LanguageAllowedSpecification:
    """Enforces optional allowed_languages filter (e.g., Books profiles, Q3)."""

    def evaluate(
        self,
        state: CandidateEvaluationState,
        snapshot: EvaluationSnapshot,
        context: DecisionContext,
    ) -> list[DecisionRejection]:
        if not context.allowed_languages:
            return []
        # Q3: untagged releases are compatible with the profile's default language.
        if state.parsed.extra_tokens.get("language_explicit") is False:
            return []
        allowed_codes = {
            canonicalize_language(lang)[0]
            for lang in context.allowed_languages
            if lang.strip()
        }
        if not allowed_codes or "any" in allowed_codes or "*" in allowed_codes:
            return []
        cand_code, cand_display = canonicalize_language(state.parsed.language)
        if cand_code not in allowed_codes:
            domain_label = "Books" if context.media_type == "books" else context.media_type.title()
            return [
                DecisionRejection(
                    code="LANGUAGE_NOT_ALLOWED",
                    message=f"Language {cand_display} not allowed by {domain_label} profile",
                    severity="permanent",
                )
            ]
        return []


DEFAULT_SPECIFICATIONS: tuple[ReleaseSpecification, ...] = (
    EntityMatchSpecification(),
    LanguageAllowedSpecification(),
    BlocklistSpecification(),
    ProtocolClientAvailabilitySpecification(),
    QualityAllowedSpecification(),
    CustomFormatScoreSpecification(),
    UpgradeCutoffSpecification(),
    SizeBoundsSpecification(),
    ReleaseProfileSpecification(),
    SeederRetentionSpecification(),
)
