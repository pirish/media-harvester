"""DTOs & domain errors for Naming Templates, Safe File Transfer, Manual Import & History."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from media_harvester.core.config import MediaType

ImportExecutionMode = Literal["builtin", "media_cron"]

ColonReplacementMode = Literal["delete", "dash", "space_dash", "space_dash_space", "smart"]
FileClassificationKind = Literal[
    "media",
    "sample",
    "junk",
    "archive",
    "suspicious",
    "unsupported",
]
TransferMode = Literal[
    "hardlink",
    "copy",
    "move",
    "manual_hardlink",
    "manual_copy",
    "manual_move",
]
MediaHistoryEventType = Literal[
    "grabbed",
    "download_failed",
    "imported",
    "upgraded",
    "renamed",
    "deleted",
    "ignored",
]


class ImportBlockedError(Exception):
    """Raised when pre-import safety checks block transfer (disk space, collision, unreadable)."""

    def __init__(self, message: str, *, code: str = "IMPORT_BLOCKED") -> None:
        super().__init__(message)
        self.code = code


class ManualImportRequiredError(Exception):
    """Raised when automated import refuses to guess destructively (ambiguous/archive/sample)."""

    def __init__(self, message: str, *, code: str = "MANUAL_IMPORT_REQUIRED") -> None:
        super().__init__(message)
        self.code = code


class NamingConfigDTO(BaseModel):
    """Per-media-type naming template settings."""

    media_type: MediaType
    rename_enabled: bool = True
    replace_illegal_characters: bool = True
    colon_replacement: ColonReplacementMode = "space_dash"
    folder_format: str
    file_format: str
    updated_at: datetime | None = None


class NamingPreviewResultDTO(BaseModel):
    """Dry-run naming preview output (100% parity with actual import paths)."""

    folder_name: str
    file_name: str
    relative_path: str


class MediaCronOptionsDTO(BaseModel):
    """Per-domain Media-Cron delegated execution & ad-hoc options (`014`, `FR-002`)."""

    validate_integrity: bool = True
    purge_junk: bool = True
    purge_samples: bool = True
    ebook_convert_epub: bool = False
    ebook_inject_opf_udc: bool = False
    relocate_seed_enabled: bool = False
    relocate_seed_target_path: str | None = None
    relocate_seed_completion_tag: str | None = None
    relocate_seed_completion_category: str | None = None
    relocate_seed_pause: bool = False
    auto_add_untracked_adhoc: bool = False
    fallback_to_builtin_after_seconds: int | None = Field(default=None, ge=300, le=604800)
    max_attempts: int = Field(default=3, ge=1, le=20)
    lease_seconds: int = Field(default=900, ge=60, le=7200)

    @model_validator(mode="after")
    def _validate_relocate_path(self) -> MediaCronOptionsDTO:
        if self.relocate_seed_enabled:
            raw = (self.relocate_seed_target_path or "").strip()
            if not raw:
                raise ValueError(
                    "relocate_seed_target_path is required when relocate_seed_enabled=True"
                )
            if "\x00" in raw or ".." in Path(raw).parts:
                raise ValueError("relocate_seed_target_path must not contain traversal or NUL")
            self.relocate_seed_target_path = raw
        elif self.relocate_seed_target_path is not None:
            cleaned = self.relocate_seed_target_path.strip()
            if cleaned and ("\x00" in cleaned or ".." in Path(cleaned).parts):
                raise ValueError("relocate_seed_target_path must not contain traversal or NUL")
            self.relocate_seed_target_path = cleaned or None
        return self


class ImportSettingsDTO(BaseModel):
    """Per-media-type filesystem transfer safety settings (admin-only write per Q5)."""

    media_type: MediaType
    root_folder: str = ""
    use_hardlinks: bool = True
    min_free_space_mb: int = Field(default=500, ge=0)
    recycle_bin_path: str = ""
    recycle_bin_cleanup_days: int = Field(default=0, ge=0)
    file_permissions: str = ""
    folder_permissions: str = ""
    allowed_extensions: list[str] = Field(default_factory=list)
    ignore_samples: bool = True
    execution_mode: ImportExecutionMode = "builtin"
    media_cron_options: MediaCronOptionsDTO = Field(default_factory=MediaCronOptionsDTO)
    updated_at: datetime | None = None


class FileClassification(BaseModel):
    """Read-only classification of a candidate file on disk."""

    source_path: Path
    kind: FileClassificationKind
    reason: str | None = None
    size_bytes: int = Field(default=0, ge=0)


class TrackedLibraryFileDTO(BaseModel):
    """Persisted record of an imported library file."""

    file_id: str
    media_type: MediaType
    media_item_id: str | None = None
    title: str
    year: int | None = None
    relative_path: str
    absolute_path: str
    quality_id: str
    custom_formats: list[str] = Field(default_factory=list)
    release_group: str | None = None
    edition: str | None = None
    release_title: str
    size_bytes: int = Field(default=0, ge=0)
    transfer_mode: TransferMode
    source_download_id: str | None = None
    extra_tokens: dict[str, Any] = Field(default_factory=dict)
    imported_at: datetime
    updated_at: datetime


class ImportPlanItemDTO(BaseModel):
    """Validated single-file transfer plan."""

    source_path: str
    destination_path: str
    relative_path: str
    transfer_mode: TransferMode
    replaces_file_id: str | None = None
    replaces_path: str | None = None
    size_bytes: int = Field(default=0, ge=0)


class ImportResultDTO(BaseModel):
    """Outcome of an automated or manual import execution."""

    status: Literal[
        "imported", "upgraded", "import_blocked", "manual_import_required", "delegated"
    ]
    imported_files: list[TrackedLibraryFileDTO] = Field(default_factory=list)
    recycle_bin_paths: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    history_event_ids: list[str] = Field(default_factory=list)


class ManualImportCandidateDTO(BaseModel):
    """Single scanned file returned by Manual Import folder scan."""

    source_path: str
    file_name: str
    size_bytes: int = Field(default=0, ge=0)
    classification: FileClassificationKind
    parsed_quality_id: str
    parsed_quality_title: str
    suggested_title: str
    suggested_year: int | None = None
    warnings: list[str] = Field(default_factory=list)


class ManualImportExecuteItemDTO(BaseModel):
    """Operator-confirmed Manual Import item."""

    source_path: str
    title: str
    year: int | None = None
    media_item_id: str | None = None
    quality_id: str | None = None
    edition: str | None = None
    release_group: str | None = None
    custom_formats: list[str] = Field(default_factory=list)
    extra_tokens: dict[str, Any] = Field(default_factory=dict)
    download_id: str | None = None


class LibraryRenamePreviewItemDTO(BaseModel):
    """Single dry-run path diff for Library Rename / Organize."""

    file_id: str
    title: str
    current_path: str
    target_path: str
    will_change: bool


class LibraryRenameResultDTO(BaseModel):
    """Execution summary of Library Rename / Organize."""

    renamed_count: int = 0
    skipped_count: int = 0
    results: list[LibraryRenamePreviewItemDTO] = Field(default_factory=list)


class MediaHistoryEventDTO(BaseModel):
    """Immutable per-media-type History audit record."""

    event_id: str
    media_type: MediaType
    event_type: MediaHistoryEventType
    media_item_id: str | None = None
    file_id: str | None = None
    release_title: str
    quality_id: str | None = None
    custom_formats: list[str] = Field(default_factory=list)
    indexer_id: str | None = None
    download_client_id: str | None = None
    source_path: str | None = None
    destination_path: str | None = None
    transfer_mode: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
