"""DTOs & contracts for Decision Engine, Quality Profiles, Custom Formats & Release Profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from media_harvester.core.config import MediaType
from media_harvester.core.plugins.contracts import DownloadProtocol, ReleaseCandidate

SizingMode = Literal["mb_per_minute", "mb_per_hour", "total_mb"]
RejectionSeverity = Literal["permanent", "temporary"]
CustomFormatConditionType = Literal[
    "release_title",
    "release_group",
    "source",
    "resolution",
    "codec",
    "edition",
    "language",
    "indexer_flag",
    "quality_modifier",
]


class QualityDefinitionDTO(BaseModel):
    """Per-media-type quality tier definition with domain-scaled size bounds (Q1)."""

    definition_id: str
    media_type: MediaType
    quality_id: str
    title: str
    rank: int = 0
    sizing_mode: SizingMode = "mb_per_minute"
    fallback_runtime_minutes: float | None = None
    min_size: float = Field(default=0.0, ge=0.0)
    preferred_size: float = Field(default=0.0, ge=0.0)
    max_size: float = Field(default=0.0, ge=0.0)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> QualityDefinitionDTO:
        if self.max_size > 0.0 and self.min_size > self.max_size:
            raise ValueError("min_size cannot exceed max_size when max_size > 0")
        return self


class QualityProfileItemDTO(BaseModel):
    """Single quality tier or quality group entry in a Quality Profile ladder."""

    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    allowed: bool = True
    quality_ids: list[str] = Field(min_length=1)


class QualityProfileDTO(BaseModel):
    """Per-media-type ordered quality ladder, upgrade cutoff, and Custom Format weights."""

    profile_id: str
    media_type: MediaType
    name: str
    is_default: bool = False
    upgrade_allowed: bool = True
    cutoff_quality_id: str
    min_custom_format_score: int = 0
    upgrade_until_custom_format_score: int = 0
    min_upgrade_format_score: int = 1
    preferred_protocol: DownloadProtocol = "usenet"
    items: list[QualityProfileItemDTO] = Field(default_factory=list)
    format_scores: dict[str, int] = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CustomFormatConditionDTO(BaseModel):
    """Single trait matcher inside a Custom Format (Q2)."""

    name: str = Field(min_length=1, max_length=128)
    condition_type: CustomFormatConditionType
    pattern: str = Field(min_length=1, max_length=512)
    negate: bool = False
    required: bool = False


class CustomFormatDTO(BaseModel):
    """Reusable per-media-type Custom Format rule."""

    format_id: str
    media_type: MediaType
    name: str
    include_when_renaming: bool = False
    conditions: list[CustomFormatConditionDTO] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class PreferredTermDTO(BaseModel):
    """Additive preferred term score inside a Release Profile."""

    term: str = Field(min_length=1, max_length=256)
    score: int


class ReleaseProfileDTO(BaseModel):
    """Per-media-type must/must-not/preferred release filters."""

    profile_id: str
    media_type: MediaType
    name: str
    enabled: bool = True
    must_contain: list[str] = Field(default_factory=list)
    must_not_contain: list[str] = Field(default_factory=list)
    preferred: list[PreferredTermDTO] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ParsedReleaseInfo(BaseModel):
    """Canonical structured traits parsed from a release title by a MediaParser."""

    media_type: MediaType
    raw_title: str
    normalized_title: str
    quality_id: str
    quality_title: str
    source: str | None = None
    resolution: str | None = None
    codec: str | None = None
    edition: str | None = None
    release_group: str | None = None
    language: str = "english"
    year: int | None = None
    is_proper: bool = False
    is_repack: bool = False
    quality_modifier: str | None = None
    extra_tokens: dict[str, Any] = Field(default_factory=dict)


class DecisionRejection(BaseModel):
    """Single human- and machine-readable reason why a candidate failed evaluation."""

    code: str
    message: str
    severity: RejectionSeverity = "permanent"


class DecisionResult(BaseModel):
    """Deterministic Decision Engine evaluation output for a single ReleaseCandidate."""

    approved: bool
    quality_id: str
    quality_title: str
    is_proper: bool = False
    is_repack: bool = False
    matched_custom_formats: list[str] = Field(default_factory=list)
    custom_format_score: int = 0
    release_profile_score: int = 0
    total_score: int = 0
    rejections: list[DecisionRejection] = Field(default_factory=list)


class DecisionContext(BaseModel):
    """Target media item and operational context passed to DecisionEngine."""

    media_type: MediaType
    expected_title: str | None = None
    expected_year: int | None = None
    expected_external_ids: dict[str, str] = Field(default_factory=dict)
    existing_quality_id: str | None = None
    existing_custom_format_score: int | None = None
    duration_minutes: float | None = Field(default=None, gt=0.0)
    tags: list[str] = Field(default_factory=list)
    allowed_languages: list[str] = Field(default_factory=list)
    max_usenet_age_days: int | None = Field(default=None, ge=0)
    enforce_client_availability: bool = False


class EvaluatedCandidateDTO(BaseModel):
    """ReleaseCandidate paired with its DecisionResult."""

    candidate: ReleaseCandidate
    decision: DecisionResult
