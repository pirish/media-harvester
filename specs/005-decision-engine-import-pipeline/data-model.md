# Data Model: Decision Engine, Quality Profiles & File Import Pipeline

**Feature**: `005-decision-engine-import-pipeline`  
**Migration**: `src/media_harvester/core/db/migrations/versions/0005_decision_engine_and_import.py` (revises `0004_download_clients`)  
**Storage Backends**: SQLite (WAL mode) & PostgreSQL (with optional `db_schema` isolation)

## Entity Relationship Overview

```mermaid
erDiagram
    QualityDefinition ||--o{ QualityProfile : "referenced by quality_id in items_json"
    CustomFormat ||--o{ QualityProfile : "weighted by format_id in format_scores_json"
    QualityProfile ||--o{ MediaHistoryEvent : "evaluated during grab/import"
    TrackedDownload ||--o| TrackedLibraryFile : "imported into"
    TrackedLibraryFile ||--o{ MediaHistoryEvent : "audited in"
    NamingConfig ||--o{ TrackedLibraryFile : "formats destination path"
    ImportSettings ||--o{ TrackedLibraryFile : "governs transfer & recycle bin"
```

All tables below carry a `media_type` column (`movies | audiobooks | tv | music | books`) enforcing strict per-domain namespace isolation (Constitution Principle IV). Disabled media domains seed zero rows and mount zero routes (Principle III).

---

## Relational Tables (Alembic `0005`)

### 1. `quality_definitions`

Per-media-type quality tier definition with domain-scaled size bounds (Clarification Q1).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `definition_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `quality_id` | `String(64)` | NOT NULL | Canonical tier key (e.g., `bluray_1080p`, `flac_24bit`, `epub`, `m4b_hq`) |
| `title` | `String(128)` | NOT NULL | Display label (e.g., `Bluray-1080p`, `FLAC 24bit`) |
| `rank` | `Integer` | NOT NULL, default `0` | Default ascending quality rank (higher = better) |
| `sizing_mode` | `String(32)` | NOT NULL, default `"mb_per_minute"` | `"mb_per_minute"` or `"total_mb"` |
| `fallback_runtime_minutes` | `Float` | NULLABLE | Used when `sizing_mode == "mb_per_minute"` and item duration unknown |
| `min_size` | `Float` | NOT NULL, default `0.0` | Minimum allowed size in sizing_mode units (`>= 0`) |
| `preferred_size` | `Float` | NOT NULL, default `0.0` | Preferred target size (`0` = no preference) |
| `max_size` | `Float` | NOT NULL, default `0.0` | Maximum allowed size (`0` = unlimited) |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

- **Unique Constraint**: `uq_quality_definitions_media_quality (media_type, quality_id)`
- **Validation**: `min_size >= 0`, `preferred_size >= 0`, `max_size >= 0`; if `max_size > 0`, `min_size <= max_size`.

---

### 2. `quality_profiles`

Per-media-type ordered quality tier/group ladder, cutoff policy, and Custom Format score weights.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `profile_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `name` | `String(128)` | NOT NULL | Profile display name (e.g., `HD-1080p`, `Lossless`) |
| `is_default` | `Boolean` | NOT NULL, default `False` | Default profile used when no profile ID is explicitly specified |
| `upgrade_allowed` | `Boolean` | NOT NULL, default `True` | Allow automatic upgrades |
| `cutoff_quality_id` | `String(64)` | NOT NULL | Quality or group ID stopping quality upgrades |
| `min_custom_format_score` | `Integer` | NOT NULL, default `0` | Reject candidates scoring strictly below this threshold |
| `upgrade_until_custom_format_score` | `Integer` | NOT NULL, default `0` | Allow Custom Format score upgrades at/above cutoff until score reached (`0` = disabled) |
| `min_upgrade_format_score` | `Integer` | NOT NULL, default `1` | Minimum positive delta required for a Custom Format upgrade |
| `preferred_protocol` | `String(16)` | NOT NULL, default `"usenet"` | `"usenet"` or `"torrent"` tie-break preference |
| `items_json` | `Text` | NOT NULL | JSON array of ordered `QualityProfileItem`: `{id, name, allowed, quality_ids[]}` (lowest to highest priority; groups contain >1 `quality_ids`) |
| `format_scores_json` | `Text` | NOT NULL, default `"{}"` | JSON map `{format_id: int_weight}` |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

- **Unique Constraint**: `uq_quality_profiles_media_name (media_type, name)`

---

### 3. `custom_formats`

Per-media-type reusable trait matching rules (Clarification Q2).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `format_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `name` | `String(128)` | NOT NULL | Display name (e.g., `HDR`, `FLAC 24bit`, `No CAM`) |
| `include_when_renaming` | `Boolean` | NOT NULL, default `False` | Whether format name may appear in `{Custom Formats}` naming token |
| `conditions_json` | `Text` | NOT NULL | JSON array of `{name, condition_type, pattern, negate, required}` |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

- **Unique Constraint**: `uq_custom_formats_media_name (media_type, name)`
- **Condition Types**: `release_title`, `release_group`, `source`, `resolution`, `codec`, `edition`, `language`, `indexer_flag`, `quality_modifier`.
- **Match Semantics (Q2)**: Matches iff ALL `required=True` conditions match AND (if any `required=False` conditions exist) AT LEAST ONE `required=False` condition matches; each condition respects `negate`.

---

### 4. `release_profiles`

Per-media-type required/rejected/preferred keyword & regex filters.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `profile_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `name` | `String(128)` | NOT NULL | Display name |
| `enabled` | `Boolean` | NOT NULL, default `True` | Toggle without deleting |
| `must_contain_json` | `Text` | NOT NULL, default `"[]"` | JSON array of case-insensitive substring or `/regex/` patterns |
| `must_not_contain_json` | `Text` | NOT NULL, default `"[]"` | JSON array of rejected substring or `/regex/` patterns |
| `preferred_json` | `Text` | NOT NULL, default `"[]"` | JSON array of `{term: str, score: int}` additive terms |
| `tags_json` | `Text` | NOT NULL, default `"[]"` | JSON array of lowercase tags (empty = applies globally within media_type) |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

---

### 5. `naming_configs`

One isolated naming template configuration per enabled media type.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `media_type` | `String(32)` | PK | One row per enabled media type |
| `rename_enabled` | `Boolean` | NOT NULL, default `True` | Enable template renaming on import |
| `replace_illegal_characters` | `Boolean` | NOT NULL, default `True` | Sanitize OS-illegal characters |
| `colon_replacement` | `String(32)` | NOT NULL, default `"space_dash"` | `delete`, `dash`, `space_dash`, `space_dash_space`, `smart` |
| `folder_format` | `String(512)` | NOT NULL | Domain-specific folder template (e.g., `{Title} ({Year})`) |
| `file_format` | `String(512)` | NOT NULL | Domain-specific filename template (without extension) |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

---

### 6. `import_settings`

One isolated filesystem safety configuration per enabled media type (`admin`-only write per Q5).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `media_type` | `String(32)` | PK | One row per enabled media type |
| `root_folder` | `String(1024)` | NOT NULL, default `""` | Default target library root directory |
| `use_hardlinks` | `Boolean` | NOT NULL, default `True` | Hardlink torrents when on same volume (copy fallback across volumes) |
| `min_free_space_mb` | `Integer` | NOT NULL, default `500` | Safety buffer in MB before starting transfers |
| `recycle_bin_path` | `String(1024)` | NOT NULL, default `""` | Optional directory preserving superseded upgrade files (empty = disabled) |
| `recycle_bin_cleanup_days` | `Integer` | NOT NULL, default `0` | `0` = disabled by default (Q4); `> 0` = opt-in auto-purge after N days |
| `file_permissions` | `String(16)` | NOT NULL, default `""` | Optional octal mode string (e.g., `"0644"`) |
| `folder_permissions` | `String(16)` | NOT NULL, default `""` | Optional octal mode string (e.g., `"0755"`) |
| `allowed_extensions_json` | `Text` | NOT NULL | JSON list of lowercase extensions with leading dot (e.g., `[".mkv", ".mp4"]`) |
| `ignore_samples` | `Boolean` | NOT NULL, default `True` | Ignore sample clips and non-media extras |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

---

### 7. `tracked_library_files`

Tracks imported library files per media domain to power upgrade replacement, recycle bin preservation, and Library Rename / Organize previews.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `file_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `media_item_id` | `String(128)` | NULLABLE, indexed | Logical library entity identifier |
| `title` | `String(512)` | NOT NULL | Canonical item title used for naming/rename |
| `year` | `Integer` | NULLABLE | Optional release year |
| `relative_path` | `String(1024)` | NOT NULL | Path relative to `root_folder` |
| `absolute_path` | `String(2048)` | NOT NULL | Full destination path on disk |
| `quality_id` | `String(64)` | NOT NULL | Quality tier ID |
| `custom_formats_json` | `Text` | NOT NULL, default `"[]"` | JSON array of matched Custom Format names |
| `release_group` | `String(128)` | NULLABLE | Parsed release group |
| `edition` | `String(256)` | NULLABLE | Optional edition tags |
| `release_title` | `String(512)` | NOT NULL | Original imported release title |
| `size_bytes` | `BigInteger` | NOT NULL, default `0` | File size in bytes |
| `transfer_mode` | `String(32)` | NOT NULL | `hardlink`, `copy`, `move`, `manual_hardlink`, `manual_copy`, `manual_move` |
| `source_download_id` | `String(36)` | NULLABLE | Optional FK/ref to `tracked_downloads.download_id` |
| `extra_tokens_json` | `Text` | NOT NULL, default `"{}"` | Domain metadata tokens (`Author`, `Artist`, `Album`, `Season`, `Episode`, etc.) |
| `imported_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

- **Unique Constraint**: `uq_tracked_library_files_media_path (media_type, absolute_path)`

---

### 8. `media_history_events`

Immutable per-media-type audit log (`FR-011`).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `event_id` | `String(36)` | PK (UUID) | Surrogate key |
| `media_type` | `String(32)` | NOT NULL, indexed | Domain scope |
| `event_type` | `String(32)` | NOT NULL, indexed | `grabbed`, `download_failed`, `imported`, `upgraded`, `renamed`, `deleted`, `ignored` |
| `media_item_id` | `String(128)` | NULLABLE, indexed | Linked logical media item |
| `file_id` | `String(36)` | NULLABLE | Linked `TrackedLibraryFile.file_id` |
| `release_title` | `String(512)` | NOT NULL | Release title |
| `quality_id` | `String(64)` | NULLABLE | Quality tier ID |
| `custom_formats_json` | `Text` | NOT NULL, default `"[]"` | JSON array of matched Custom Format names |
| `indexer_id` | `String(36)` | NULLABLE | Source indexer instance ID |
| `download_client_id` | `String(36)` | NULLABLE | Source download client instance ID |
| `source_path` | `String(2048)` | NULLABLE | Source path before import/rename |
| `destination_path` | `String(2048)` | NULLABLE | Final destination path |
| `transfer_mode` | `String(32)` | NULLABLE | Transfer mode used |
| `details_json` | `Text` | NOT NULL, default `"{}"` | Structured JSON metadata (e.g., `previous_quality_id`, `recycle_bin_path`) |
| `created_at` | `DateTime(tz)` | NOT NULL, indexed | UTC |

---

## State Transitions

### Tracked Download → Import Lifecycle
```text
completed_pending_import (from Feature 004 Queue Sync)
  ├─ pre-import checks fail (low disk space / destination collision / unreadable)
  │    └─> import_blocked (+ System Health warning core.importing.health)
  ├─ ambiguous / sample-only / archive-only / executable-only folder
  │    └─> manual_import_required (+ System Health warning; resolved via Manual Import)
  └─ validation passes
       └─> importing (mark_importing)
            └─> SafeFileTransferEngine executes (hardlink/copy/move + optional recycle bin)
                 └─> imported (mark_imported + TrackedLibraryFile + MediaHistoryEvent)
```
