# Data Model: Audiobooks Media Module (`007-media-audiobooks`)

**Branch**: `007-media-audiobooks` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

All Audiobooks tables live in an independent Alembic branch (`src/media_harvester/media/audiobooks/migrations/audiobooks_0001_initial.py`, `branch_labels = ("audiobooks",)`, `down_revision = None`) and are created **only** when `audiobooks` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES`. All primary keys are string UUIDs (`String(36)`), timestamps are timezone-aware UTC (`DateTime(timezone=True)`), and JSON blobs store normalized lists/dicts compatible with both SQLite (WAL) and PostgreSQL 16+.

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    audiobooks_root_folders ||--o{ audiobook_authors : "default root"
    audiobooks_root_folders ||--o{ audiobooks : "assigned root"
    audiobook_authors ||--o{ audiobooks : "writes"
    audiobooks ||--o{ audiobook_editions : "has editions"
    audiobooks ||--o| audiobook_editions : "selected_edition_id"
    audiobooks ||--o| audiobook_assets : "owns active asset"
    audiobook_editions ||--o{ audiobook_assets : "matched edition"
```

---

## 2. Tables & Field Specifications

### 2.1 `audiobooks_root_folders`
Dedicated storage roots for Audiobooks (isolated from Movies and other domains).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `path` | `String(1024)` | NOT NULL, UNIQUE | Canonical normalized filesystem path |
| `label` | `String(128)` | NOT NULL, default `""` | Optional human-friendly label |
| `is_default` | `Boolean` | NOT NULL, default `False` | Marks default Audiobooks root folder |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp (UTC) |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp (UTC) |

### 2.2 `audiobook_authors`
First-class Author entity supporting selectable catalog monitoring (`none`, `future`, `all`).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `external_ids_json` | `Text` | NOT NULL, default `"{}"` | JSON dict (e.g. `{"audnexus_asin": "...", "openlibrary_key": "..."}`) |
| `name` | `String(256)` | NOT NULL, INDEX | Canonical display name |
| `sort_name` | `String(256)` | NOT NULL, INDEX | Sort-normalized name (e.g. `"Sanderson, Brandon"`) |
| `overview` | `Text` | NOT NULL, default `""` | Author biography/summary |
| `image_url` | `String(1024)` | NULL | Upstream source image URL |
| `image_cache_path` | `String(512)` | NULL | Relative path under `<data_dir>/media_cover/audiobooks/` |
| `monitored` | `Boolean` | NOT NULL, default `False` | Whether author is actively monitored |
| `monitor_new_books` | `String(16)` | NOT NULL, default `"none"` | Policy: `"none"` \| `"future"` \| `"all"` (Clarification Q1) |
| `quality_profile_id` | `String(36)` | NULL | Default Audiobooks Quality Profile ID |
| `root_folder_id` | `String(36)` | FK → `audiobooks_root_folders.id` (SET NULL), NULL | Default Audiobooks Root Folder |
| `folder_path` | `String(1024)` | NOT NULL, default `""` | Computed author folder path |
| `tags_json` | `Text` | NOT NULL, default `"[]"` | JSON array of tag strings |
| `added_at` | `DateTime(tz)` | NOT NULL | When author was added |
| `refreshed_at` | `DateTime(tz)` | NULL | Last metadata refresh timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp |

### 2.3 `audiobooks`
Logical audiobook work belonging to an Author with optional Series membership & sequence.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `author_id` | `String(36)` | FK → `audiobook_authors.id` (CASCADE), NOT NULL, INDEX | Owning Author |
| `title` | `String(512)` | NOT NULL, INDEX | Canonical audiobook title |
| `sort_title` | `String(512)` | NOT NULL, INDEX | Leading-article-stripped sort title |
| `subtitle` | `String(512)` | NOT NULL, default `""` | Optional subtitle |
| `series_name` | `String(256)` | NULL, INDEX | Optional series name (e.g. `"The Stormlight Archive"`) |
| `series_position` | `String(32)` | NULL | Raw series position string (e.g. `"1"`, `"2.5"`, `"01"`) |
| `series_position_num` | `Float` | NULL, INDEX | Parsed numeric sort value for deterministic series ordering |
| `release_date` | `Date` | NULL, INDEX | Audiobook release date (used for status & Calendar) |
| `release_year` | `Integer` | NULL | Release year |
| `overview` | `Text` | NOT NULL, default `""` | Synopsis/description |
| `genres_json` | `Text` | NOT NULL, default `"[]"` | JSON list of genre strings |
| `cover_url` | `String(1024)` | NULL | Upstream cover image URL |
| `cover_cache_path` | `String(512)` | NULL | Relative cached cover under `<data_dir>/media_cover/audiobooks/` |
| `status` | `String(32)` | NOT NULL, default `"missing"`, INDEX | Lifecycle status: `"upcoming"` \| `"missing"` \| `"downloaded"` \| `"upgraded"` |
| `monitored` | `Boolean` | NOT NULL, default `True`, INDEX | Whether automated search/RSS tracks this audiobook |
| `selected_edition_id` | `String(36)` | NULL | Active preferred `audiobook_editions.id` |
| `quality_profile_id` | `String(36)` | NULL | Assigned Audiobooks Quality Profile ID |
| `root_folder_id` | `String(36)` | FK → `audiobooks_root_folders.id` (SET NULL), NULL | Assigned Audiobooks Root Folder |
| `folder_path` | `String(1024)` | NOT NULL, default `""` | Computed target audiobook folder path |
| `tags_json` | `Text` | NOT NULL, default `"[]"` | JSON array of tag strings |
| `added_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `refreshed_at` | `DateTime(tz)` | NULL | Last metadata refresh timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp |

### 2.4 `audiobook_editions`
Specific recorded edition of an Audiobook (narrator(s), runtime, abridgment, ASIN/ISBN, publisher, language).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `audiobook_id` | `String(36)` | FK → `audiobooks.id` (CASCADE), NOT NULL, INDEX | Parent Audiobook |
| `asin` | `String(32)` | NULL, INDEX | Amazon/Audible ASIN (e.g. `"B003ZWFO7E"`) |
| `isbn` | `String(32)` | NULL, INDEX | ISBN-10 or ISBN-13 |
| `openlibrary_key` | `String(128)` | NULL, INDEX | OpenLibrary work/edition key when sourced from fallback |
| `title` | `String(512)` | NOT NULL | Edition-specific title |
| `narrators_json` | `Text` | NOT NULL, default `"[]"` | JSON list of narrator names (e.g. `["Michael Kramer", "Kate Reading"]`) |
| `duration_minutes` | `Integer` | NULL | Expected runtime in minutes (drives duration-mismatch validation & MB/hour sizing) |
| `is_abridged` | `Boolean` | NOT NULL, default `False` | `False` = Unabridged, `True` = Abridged |
| `language` | `String(64)` | NOT NULL, default `"English"` | Edition spoken language |
| `publisher` | `String(256)` | NOT NULL, default `""` | Publisher / imprint (e.g. `"Macmillan Audio"`) |
| `release_date` | `Date` | NULL | Edition release date |
| `cover_url` | `String(1024)` | NULL | Edition cover image URL |
| `is_manual` | `Boolean` | NOT NULL, default `False` | `True` if user/scanner synthesized edition without upstream ASIN |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

**Uniqueness / Deduplication Rule**: Service layer deduplicates editions within the same `audiobook_id` by `(asin)` when present, then `(isbn)`, then `(openlibrary_key)`, then normalized `(title, narrators, is_abridged, language)`.

### 2.5 `audiobook_assets`
Cohesive single-file (`.m4b`) or multi-file folder audio asset on disk representing one owned Audiobook.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `audiobook_id` | `String(36)` | FK → `audiobooks.id` (CASCADE), NOT NULL, UNIQUE | Owning Audiobook (1 active cohesive asset per Audiobook) |
| `edition_id` | `String(36)` | FK → `audiobook_editions.id` (SET NULL), NULL | Edition matched at import/scan time |
| `tracked_file_id` | `String(36)` | NULL, INDEX | Primary `tracked_library_files.file_id` anchor in shared core table |
| `folder_path` | `String(1024)` | NOT NULL | Absolute folder containing the audiobook file(s) |
| `relative_folder_path` | `String(1024)` | NOT NULL, default `""` | Folder path relative to Audiobooks Root Folder |
| `format` | `String(32)` | NOT NULL | Primary audio format (`"M4B"`, `"M4A"`, `"MP3"`, `"FLAC"`, `"OPUS"`, `"AAC"`, `"OGG"`) |
| `codec` | `String(64)` | NOT NULL, default `""` | Probed audio codec (e.g. `"AAC"`, `"MP3"`, `"FLAC"`, `"OPUS"`) |
| `total_size_bytes` | `BigInteger` | NOT NULL, default `0` | Sum of sizes across all audio files in the asset |
| `total_duration_seconds` | `Float` | NOT NULL, default `0.0` | Aggregated read-only probed duration across all parts |
| `avg_bitrate_kbps` | `Integer` | NOT NULL, default `0` | Duration-weighted average bitrate across all parts |
| `file_count` | `Integer` | NOT NULL, default `1` | Number of audio files (`1` for single M4B, `N` for multi-file set) |
| `has_chapters` | `Boolean` | NOT NULL, default `False` | `True` if embedded MP4/M4B chapters detected read-only |
| `chapter_count` | `Integer` | NOT NULL, default `0` | Count of embedded chapters detected read-only |
| `quality_id` | `String(64)` | NOT NULL, default `"unknown"` | Parsed/probed Audiobooks quality tier ID |
| `quality_title` | `String(128)` | NOT NULL, default `"Unknown"` | Human-readable quality title |
| `release_group` | `String(128)` | NULL | Release group from grabbed release |
| `release_title` | `String(512)` | NOT NULL, default `""` | Original grabbed release title or scanned folder name |
| `custom_format_score` | `Integer` | NOT NULL, default `0` | Custom Format score snapshot for Cutoff Unmet calculation |
| `duration_mismatch_overridden` | `Boolean` | NOT NULL, default `False` | `True` if accepted via Manual Import duration override |
| `files_manifest_json` | `Text` | NOT NULL, default `"[]"` | Ordered JSON list of `AudiobookManifestFile`: `{part_number, relative_path, absolute_path, size_bytes, duration_seconds, codec, bitrate_kbps, sample_rate_hz, channels}` |
| `imported_at` | `DateTime(tz)` | NOT NULL | Import or library scan commit timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

### 2.6 `audiobooks_metadata_cache`
Local TTL cache for Audnexus / Audible catalog / OpenLibrary JSON responses.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `cache_key` | `String(256)` | PK | Normalized key (`"asin:us:B003ZWFO7E"`, `"search:us:..."`, `"author:us:..."`) |
| `provider` | `String(64)` | NOT NULL | `"audnexus"` \| `"audible"` \| `"openlibrary"` |
| `payload_json` | `Text` | NOT NULL | Cached serialized response payload |
| `expires_at` | `DateTime(tz)` | NOT NULL, INDEX | Expiration timestamp (UTC) |
| `created_at` | `DateTime(tz)` | NOT NULL | Cache write timestamp |

### 2.7 `audiobooks_preferences`
Singleton row (`id = "default"`) holding Audiobooks-specific operational preferences isolated from Movies and other domains.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(32)` | PK, default `"default"` | Singleton key |
| `duration_tolerance_percent` | `Float` | NOT NULL, default `15.0` | Allowed `%` deviation between probed & expected duration (`0.0` disables blocking) |
| `multi_file_format` | `String(512)` | NOT NULL, default `"{Book Title} - Part {PartNumber:00}"` | Naming template for flattened multi-file parts (Clarification Q2) |
| `author_folder_format` | `String(512)` | NOT NULL, default `"{Author Name}"` | Naming template for Author directory |
| `default_monitor_mode` | `String(32)` | NOT NULL, default `"selected_book"` | Default UI monitor selection (`"selected_book"` \| `"all_books"` \| `"future_releases"` \| `"none"`) |
| `prefer_unabridged` | `Boolean` | NOT NULL, default `True` | Automatically prefer unabridged edition on initial lookup |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp |

---

## 3. State Transitions

### 3.1 Audiobook Lifecycle (`audiobooks.status`)

```mermaid
stateDiagram-v2
    [*] --> upcoming : release_date > today (no asset)
    [*] --> missing : release_date <= today or unknown (no asset)
    upcoming --> missing : release_date reached (RSS/Refresh/Disk Sync)
    missing --> downloaded : First asset imported or scanned
    upcoming --> downloaded : Early asset imported or scanned
    downloaded --> upgraded : Higher quality/CF asset replaces previous asset atomically
    upgraded --> upgraded : Further upgrade replaces previous asset atomically
    downloaded --> missing : Asset deleted on disk (disk sync or delete asset)
    upgraded --> missing : Asset deleted on disk (disk sync or delete asset)
```

### 3.2 Duration-Validation Import Gate (`FR-008`, Clarification Q4)

1. Compute `probed_seconds = sum(part.duration_seconds for part in sorted_audio_files)`.
2. Look up `expected_minutes = selected_edition.duration_minutes`.
3. If `expected_minutes is None or expected_minutes <= 0` OR `preferences.duration_tolerance_percent <= 0`:
   - Proceed (non-blocking informational note recorded if expected duration is missing).
4. Else compute `deviation_pct = abs(probed_seconds - expected_minutes * 60) / (expected_minutes * 60) * 100.0`:
   - If `deviation_pct <= preferences.duration_tolerance_percent` → **PASS** → proceed to atomic transfer.
   - If `deviation_pct > preferences.duration_tolerance_percent` and `not override_duration_mismatch`:
     - **BLOCK** → zero files transferred → `TrackedDownload.status = "manual_import_required"` with warning `"Duration Mismatch / Possibly Abridged or Incomplete (...)"`.
   - If `deviation_pct > preferences.duration_tolerance_percent` and `override_duration_mismatch is True` (explicit Manual Import action, optionally switching `edition_id`):
     - **ALLOW WITH AUDIT** → set `AudiobookAsset.duration_mismatch_overridden = True` and write `duration_override` details into immutable `MediaHistoryEvent`.

### 3.3 Atomic Upgrade Replacement (`FR-006`)

1. Stage all new audio files (`1` M4B or `N` flattened sequential parts) under `<root_folder>/.harvester-staging-<uuid>/` via `SafeFileTransferEngine` (hardlink for torrents, atomic move/copy for usenet).
2. Move every file listed in `existing_asset.files_manifest_json` to the configured recycle bin (or safe unlink if recycle bin is disabled).
3. Move staged files into their exact target paths inside `target_book_folder` and clean up staging dir and any empty previous book directory.
4. Update `AudiobookAsset`, `TrackedLibraryFile`, `Audiobook.status = "upgraded"`, and write immutable `MediaHistoryEvent(event_type="upgraded")` in a single DB transaction.
5. If step 1 fails, remove staging directory cleanly — existing library files remain 100% intact.
