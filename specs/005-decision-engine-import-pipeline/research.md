# Phase 0 Research: Decision Engine, Quality Profiles & File Import Pipeline

**Feature**: `005-decision-engine-import-pipeline`  
**Date**: 2026-12-01

## 1. Decision Engine Architecture & Performance (`SC-001`)

- **Decision**: Implement the Decision Engine as a stateless, synchronous-CPU composable `ReleaseSpecification` pipeline (`evaluate_one` / `evaluate_many`) backed by pre-loaded in-memory profile snapshots (`QualityDefinition`, `QualityProfile`, `CustomFormat`, `ReleaseProfile`, pre-compiled regex patterns, and batch-queried `Blocklist` + healthy client protocol set).
- **Rationale**:
  - Keeping all database I/O in a single upfront batch fetch (`DecisionProfileService.build_evaluation_snapshot(...)`) before running the pure-Python specification pipeline eliminates per-candidate DB queries and allows evaluating 500 candidates in ~5–25ms (well under the 150ms `SC-001` target).
  - Pre-compiling regexes in `CustomFormat` and `ReleaseProfile` specs avoids repeated `re.compile()` overhead while guarding against catastrophic backtracking by rejecting invalid patterns at save time and enforcing bounded input length.
  - Using an explicit deterministic 6-part ranking tuple `(quality_rank, custom_format_score, protocol_rank, proper_repack_rank, seeder_or_age_rank, size_proximity_rank, -indexer_priority, guid)` guarantees 100% deterministic ordering regardless of input shuffle order.
- **Alternatives Considered**:
  - *Async DB query inside each specification*: Rejected because 500 candidates × multiple specs would issue hundreds of SQLite/PostgreSQL queries and blow past the 150ms latency budget.
  - *Single monolithic scoring function*: Rejected because composable `ReleaseSpecification` objects map 1:1 to unit tests and structured `DecisionRejection(code, message, severity)` UI badges.

## 2. Quality Definition Sizing Modes (Clarification Q1)

- **Decision**: Store `sizing_mode: Literal["mb_per_minute", "total_mb"]` and `fallback_runtime_minutes: float | None` on `QualityDefinition` (with `min_size`, `preferred_size`, `max_size` as non-negative floats; `max_size=0` or `None` meaning unlimited).
- **Rationale**:
  - Duration-based media types (`movies`, `tv`, `music`, `audiobooks`) default to `mb_per_minute` with domain-appropriate fallback runtimes (e.g., 110m for movies, 45m for TV, 45m for music album, 600m for audiobooks) when the wanted item's exact duration is unknown.
  - Non-duration media types (`books`) default to `total_mb` so e-book/comic size bounds are configured naturally in megabytes without synthetic runtimes.
  - `SizeBoundsSpecification` computes effective byte bounds deterministically as `threshold * (runtime_minutes if sizing_mode == "mb_per_minute" else 1.0) * 1_048_576`.
- **Alternatives Considered**:
  - *Uniform `total_mb` across all media types*: Rejected because a 30-minute comedy episode and a 3-hour movie cannot share fixed absolute MB bounds meaningfully.

## 3. Custom Format Condition Grammar (Clarification Q2)

- **Decision**: Model each `CustomFormat` with `conditions: list[CustomFormatCondition]` where each condition has `condition_type` (`release_title`, `release_group`, `source`, `resolution`, `codec`, `edition`, `language`, `indexer_flag`, `quality_modifier`), `pattern`, `negate: bool = False`, and `required: bool = False`. Evaluation rule:
  1. Every `required=True` condition MUST evaluate to `True` (after applying `negate`).
  2. If one or more `required=False` conditions exist, AT LEAST ONE MUST evaluate to `True` (after applying `negate`).
  3. Empty condition lists evaluate to `False`.
- **Rationale**: Matches established *arr / TRaSH-Guides Custom Format semantics, allowing concise expression of rules like `required(not CAM)` + `optional(HDR10)` + `optional(Dolby Vision)` without needing a recursive AST editor in the UI.
- **Alternatives Considered**:
  - *Pure AND across all conditions*: Rejected because expressing "HDR10 OR DV" would force duplicating Custom Formats and score weights.

## 4. Safe Naming Template Engine (`FR-006`, `SC-003`)

- **Decision**: Build a dedicated zero-dependency lexer/parser in `src/media_harvester/core/importing/naming.py` supporting:
  - Simple tokens: `{Movie Title}`, `{Title}`, `{Year}`, `{Quality Title}`, `{Quality Full}`, `{Release Group}`, `{Author}`, `{Artist}`, `{Album}`, `{Series Title}`, `{Season}`, `{Episode}`, `{Edition Tags}`, `{Original Title}`, etc.
  - Safe format modifiers: `{Season:00}` / `{Season:02d}` (zero-padding integers), `{Title:upper}`, `{Title:lower}`, `{Title:clean}` (alphanumeric/space sanitized).
  - Conditional optional separator blocks: `{[Edition Tags]}`, `{(Year)}`, `{ - Release Group}` — rendered ONLY if at least one inner token resolves to a non-empty string, collapsing completely with zero stray brackets or hyphens when empty.
  - Configurable colon replacement (`delete`, `dash`, `space_dash`, `space_dash_space`, `smart`), OS-illegal character replacement (`<>:"/\|?*` and control chars), trailing dot/space stripping, Unicode NFC normalization, and per-path-segment 240-byte safety truncation preserving file extension.
- **Rationale**: Eliminates all code-injection and attribute-traversal risks of Python `eval()` or `str.format()`, guarantees identical output between live preview (`POST /naming/preview`), actual import, and Library Rename preview/apply (`SC-003`).
- **Alternatives Considered**:
  - *Python `str.format_map()`*: Rejected because format specifiers allow object attribute/index traversal and do not support collapsing optional separator blocks cleanly.
  - *Jinja2*: Rejected to avoid introducing a new external template dependency and SSTI attack surface.

## 5. Safe Non-Destructive File Transfer Engine (`FR-007`, `FR-008`, `SC-002`, Principle VI)

- **Decision**: Execute all blocking filesystem operations (`os.stat`, `os.link`, `shutil.copy2`, `os.replace`, `shutil.disk_usage`, `os.chmod`, `os.unlink`, `os.rmdir`) inside `asyncio.to_thread(...)` guarded by a bounded `asyncio.Semaphore` (default concurrency `4`, configurable via `HARVESTER_IMPORT_IO_CONCURRENCY`).
  - **Write-stability check**: Stat source file twice across a short configurable interval (default 50ms in production, 0ms overrideable in unit tests if desired) and confirm size > 0 and unchanged before transferring.
  - **Pre-transfer disk space check**: Query `shutil.disk_usage(dest_dir)` and verify `free_bytes >= min_free_space_mb * 1024 * 1024 + copy_bytes_needed` (where `copy_bytes_needed = 0` for same-device hardlink/move and `source_size` for cross-device copy).
  - **Torrent import**: Attempt `os.link(src, dst)` when `use_hardlinks=True`; on `EXDEV` / `OSError` (or `use_hardlinks=False`), stage via `dst.parent / f".{dst.name}.mh_partial_{uuid4().hex[:8]}"`, copy with `shutil.copy2`, verify `partial.stat().st_size == src_size`, then `os.replace(partial, dst)`. Always unlink `partial` in `except`/`finally` on failure. Source file is NEVER removed or mutated.
  - **Usenet import**: Attempt `os.replace(src, dst)`; on `EXDEV`, perform staged `.mh_partial_*` copy + exact size verify + `os.replace(partial, dst)` + `os.unlink(src)`. Prune empty leftover parent subdirectories strictly below the download root.
  - **Upgrade Recycle Bin (Clarification Q4)**: Before moving/linking the new file into `dst`, move the superseded tracked file to `Path(recycle_bin_path) / relative_path` (appending `.YYYYMMDDHHMMSS` before extension if destination already exists in recycle bin). Automatic purge is disabled when `recycle_bin_cleanup_days == 0` (default).
  - **Principle II Compliance**: Strictly transfer allowlisted media file extensions only; never generate `.nfo`, `.opf`, `.json`, or artwork files, and never open media files for write/tag mutation.
- **Rationale**: Prevents event-loop starvation and NAS I/O thrashing (Principle VII), guarantees zero broken torrent hardlinks (`st_ino` preserved), zero partial files on interrupted copies, and 100% upgrade recoverability (`SC-002`, `SC-004`, `SC-005`).

## 6. Integration With Feature 003 & Feature 004

- **Decision**:
  - **Feature 003 Search Integration (Clarification Q3)**: Extend `MediaSearchRequest` with optional evaluation hints (`evaluate: bool = True`, `quality_profile_id: str | None = None`, `existing_quality_id: str | None = None`, `existing_custom_format_score: int | None = None`, `duration_minutes: float | None = None`, `tags: list[str] = []`) and attach optional `decision: DecisionResultResponse | None = None` on each returned candidate in `MediaSearchResponse`. Existing Feature `003` tests remain 100% backward compatible!
  - **Feature 004 Download Handoff**: Register `import_service.handle_completed_download` via `download_service.register_completion_listener(...)` during app wiring in `app.py`. Extend `TrackedDownloadStatus` with `"manual_import_required"` so ambiguous/archive-only completed downloads surface clearly in Queue UI and `ImportPipelineHealthCheck`.
- **Rationale**: Zero duplicated endpoints, zero regressions in Features `001`–`004`, and a complete end-to-end Search → Decision → Grab → Queue Sync → Safe Import → History vertical slice.

## 7. Security & RBAC Boundaries (Clarification Q5)

- **Decision**:
  - `PUT /api/v1/{media_type}/import-settings`: requires **`admin`** role (`require_admin` + media domain check), because it controls host filesystem paths (`recycle_bin_path`), permission modes (`file_permissions`/`folder_permissions`), allowed extensions, and free-space buffers. `GET /api/v1/{media_type}/import-settings` is permitted for any authenticated user with read access to `{media_type}`.
  - All other write endpoints (`quality-definitions`, `quality-profiles`, `custom-formats`, `release-profiles`, `naming`, `manual-import`, `library/rename`): require `require_media_access(media_type, write=True)` (`admin` or media-scoped `curator`).
  - All read/preview/evaluate endpoints (`GET` profiles/definitions/naming/history, `POST /decisions/evaluate`, `POST /naming/preview`, `POST /manual-import/scan`, `POST /library/rename/preview`): require `require_media_access(media_type, write=False)`.
- **Rationale**: Matches Feature `004`'s Remote Path Mapping RBAC boundary and protects host filesystem configuration from non-admin modification.
