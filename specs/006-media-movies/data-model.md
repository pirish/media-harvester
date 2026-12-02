# Phase 1 Data Model: Movies Media Module (`006-media-movies`)

**Date**: 2026-12-01  
**Spec**: [spec.md](spec.md)  
**Migration Branch**: `src/media_harvester/media/movies/migrations/movies_0001_initial.py` (`branch_labels = ("movies",)`, `down_revision = None`)  
**ORM Module**: `src/media_harvester/media/movies/db_models.py`  
**Database Compatibility**: SQLite (WAL mode) & PostgreSQL 16+ (including `db_schema` isolation)

---

## Entity-Relationship Overview

```mermaid
erDiagram
    movies_root_folders ||--o{ movies : "stores"
    movies_root_folders ||--o{ movie_collections : "default_root"
    movie_collections ||--o{ movies : "groups"
    movies ||--o{ movie_files : "owns"
    movies }o--o| quality_profiles : "uses (logical FK)"
    movie_collections }o--o| quality_profiles : "default_profile (logical FK)"
    movies_metadata_cache {
        string cache_key PK
        string payload_json
        datetime expires_at
    }
    movie_import_exclusions {
        string exclusion_id PK
        int tmdb_id UK
        string title
        int year
    }
```

> **Note on cross-branch foreign keys**: Because `movies` lives in an independent Alembic branch (`branch_labels = ("movies",)`), references to core Feature `005` tables (`quality_profiles.profile_id`, `tracked_library_files.file_id`) are stored as indexed string columns validated at the service layer rather than hard cross-branch DDL foreign keys, ensuring clean standalone branch upgrade/downgrade on both SQLite and PostgreSQL.

---

## Entities & Schemas

### 1. `movies_root_folders` (`MoviesRootFolder`)

Isolated storage root folders dedicated strictly to Movies (`FR-009`, Clarification Q1).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `root_folder_id` | `String(36)` | `PK` (UUID) | Unique identifier |
| `path` | `String(1024)` | `NOT NULL`, `UNIQUE` | Normalized absolute path |
| `label` | `String(120)` | `NOT NULL`, default `""` | Optional operator label (e.g., `"HD Movies"`, `"4K Remux"`) |
| `is_default` | `Boolean` | `NOT NULL`, default `False` | Default root folder for Add Movie & fallback sync with `import_settings.root_folder` |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

**Validation & Computed Fields**:
- `path` MUST be non-empty; creation checks path readability/writability and returns live `accessible: bool`, `free_space_bytes: int | None`, `total_space_bytes: int | None`, and `movie_count: int`.
- Cannot delete a root folder while Movies or monitored Collections still reference it (unless reassigned first — returns `409 Conflict`).
- When the first `MoviesRootFolder` is created (or marked `is_default=True`), `ImportSettings(media_type="movies").root_folder` is kept in sync if empty, and if `ImportSettings.root_folder` was pre-configured before any `MoviesRootFolder` existed, a default `MoviesRootFolder` is auto-bootstrapped for backward compatibility (Clarification Q1).

---

### 2. `movie_collections` (`MovieCollection`)

Franchise/series grouping backed by TMDB Collections (`FR-010`).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `collection_id` | `String(36)` | `PK` (UUID) | Internal identifier |
| `tmdb_collection_id` | `Integer` | `NOT NULL`, `UNIQUE`, `INDEX` | Canonical TMDB Collection ID |
| `title` | `String(255)` | `NOT NULL` | Collection display name (e.g., `"The Matrix Collection"`) |
| `sort_title` | `String(255)` | `NOT NULL` | Normalized sort key (leading articles stripped) |
| `overview` | `Text` | `NOT NULL`, default `""` | TMDB collection synopsis |
| `poster_url` | `String(1024)` | `NULL` | Upstream TMDB poster URL |
| `backdrop_url` | `String(1024)` | `NULL` | Upstream TMDB backdrop URL |
| `poster_cached` | `Boolean` | `NOT NULL`, default `False` | Cached at `<data_dir>/media_cover/movies/collections/{tmdb_collection_id}/poster.jpg` |
| `backdrop_cached` | `Boolean` | `NOT NULL`, default `False` | Cached at `<data_dir>/media_cover/movies/collections/{tmdb_collection_id}/backdrop.jpg` |
| `monitored` | `Boolean` | `NOT NULL`, default `False` | Auto-add missing movies during refresh when `True` |
| `search_on_add` | `Boolean` | `NOT NULL`, default `False` | Queue automatic search when missing movies are auto-added |
| `quality_profile_id` | `String(36)` | `NULL`, `INDEX` | Default Movies Quality Profile for added movies |
| `root_folder_id` | `String(36)` | `FK -> movies_root_folders.root_folder_id`, `NULL` | Default Movies Root Folder |
| `minimum_availability` | `String(32)` | `NOT NULL`, default `"released"` | `"announced"` \| `"in_cinemas"` \| `"released"` |
| `parts_json` | `Text` | `NOT NULL`, default `"[]"` | JSON array of known TMDB collection entries (`tmdb_id`, `title`, `year`, `overview`, `poster_url`, `release_date`) |
| `last_refreshed_at` | `DateTime(tz=True)` | `NULL` | Last TMDB collection refresh timestamp |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

---

### 3. `movies` (`Movie`)

Core Movies library entity (`FR-001`–`FR-012`).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `movie_id` | `String(36)` | `PK` (UUID) | Internal identifier (also passed as `media_item_id` into Features `004`/`005`) |
| `tmdb_id` | `Integer` | `NOT NULL`, `UNIQUE`, `INDEX` | Canonical TMDB Movie ID |
| `imdb_id` | `String(32)` | `NULL`, `INDEX` | Canonical IMDB ID (e.g., `"tt0133093"`) |
| `title` | `String(255)` | `NOT NULL`, `INDEX` | Primary display title |
| `sort_title` | `String(255)` | `NOT NULL`, `INDEX` | Lowercased sort title with leading `"The "` / `"A "` / `"An "` stripped |
| `original_title` | `String(255)` | `NOT NULL`, default `""` | Original language title from TMDB |
| `alternate_titles_json` | `Text` | `NOT NULL`, default `"[]"` | JSON list of localized/alternate titles for release matching |
| `year` | `Integer` | `NULL`, `INDEX` | Primary release year |
| `overview` | `Text` | `NOT NULL`, default `""` | Plot overview |
| `runtime_minutes` | `Integer` | `NULL` | Runtime in minutes (used by Decision Engine MB/min sizing!) |
| `certification` | `String(32)` | `NOT NULL`, default `""` | Content rating (e.g., `"R"`, `"PG-13"`) |
| `genres_json` | `Text` | `NOT NULL`, default `"[]"` | JSON array of genre strings |
| `ratings_json` | `Text` | `NOT NULL`, default `"{}"` | JSON dict (`tmdb_score`, `tmdb_votes`) |
| `tmdb_status` | `String(64)` | `NOT NULL`, default `"Released"` | Upstream TMDB release status (`"Rumored"`, `"Planned"`, `"In Production"`, `"Post Production"`, `"Released"`) |
| `status` | `String(32)` | `NOT NULL`, `INDEX`, default `"missing"` | Computed lifecycle status: `"announced"` \| `"in_cinemas"` \| `"released"` \| `"missing"` \| `"downloaded"` \| `"upgraded"` |
| `minimum_availability` | `String(32)` | `NOT NULL`, default `"released"` | `"announced"` \| `"in_cinemas"` \| `"released"` |
| `monitored` | `Boolean` | `NOT NULL`, `INDEX`, default `True` | Eligible for RSS Sync, Wanted Search, and upgrades |
| `quality_profile_id` | `String(36)` | `NOT NULL`, `INDEX` | Assigned Movies Quality Profile ID |
| `root_folder_id` | `String(36)` | `FK -> movies_root_folders.root_folder_id`, `NULL`, `INDEX` | Assigned Movies Root Folder |
| `folder_path` | `String(1024)` | `NOT NULL`, default `""` | Computed target movie folder path (`{root_folder}/{formatted_folder}`) |
| `collection_id` | `String(36)` | `FK -> movie_collections.collection_id`, `NULL`, `INDEX` | Optional TMDB Collection membership |
| `in_cinemas_at` | `Date` | `NULL`, `INDEX` | Theatrical release date |
| `digital_release_at` | `Date` | `NULL`, `INDEX` | Digital/streaming release date |
| `physical_release_at` | `Date` | `NULL`, `INDEX` | Blu-ray/DVD physical release date |
| `poster_url` | `String(1024)` | `NULL` | Upstream TMDB poster URL |
| `backdrop_url` | `String(1024)` | `NULL` | Upstream TMDB backdrop URL |
| `poster_cached` | `Boolean` | `NOT NULL`, default `False` | Local cache presence under `<data_dir>/media_cover/movies/movies/{tmdb_id}/poster.jpg` |
| `backdrop_cached` | `Boolean` | `NOT NULL`, default `False` | Local cache presence under `<data_dir>/media_cover/movies/movies/{tmdb_id}/backdrop.jpg` |
| `tags_json` | `Text` | `NOT NULL`, default `"[]"` | JSON array of normalized lowercase tag strings |
| `last_refreshed_at` | `DateTime(tz=True)` | `NULL` | Last TMDB metadata refresh |
| `added_at` | `DateTime(tz=True)` | `NOT NULL` | When movie was added to library |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

**State Transitions (`Movie.status`)**:
- When a Movie has **no** `MovieFile`:
  - Meets `minimum_availability` -> `"missing"` (or `"released"` if unmonitored and released)
  - Has `in_cinemas_at <= today` (not yet meeting `released`) -> `"in_cinemas"`
  - Otherwise -> `"announced"`
- When a Movie **has** a `MovieFile`:
  - First import or Library Import Scan -> `"downloaded"`
  - Upgraded via Decision Engine + Import Pipeline -> `"upgraded"` (preserved by `movies.disk_sync` while the tracked file remains present on disk)
  - If its `MovieFile` is deleted (or disappears during Disk Sync) -> recomputed to `"missing"` / `"in_cinemas"` / `"announced"`.

**Cutoff Unmet Computation (Wanted -> Cutoff Unmet)**:
- A movie is **Cutoff Unmet** iff `monitored == True`, it has a `MovieFile`, its assigned `QualityProfile.upgrade_allowed == True`, and its current `MovieFile.quality_id` ranks strictly below `QualityProfile.cutoff_quality_id` (or its current Custom Format score is below `upgrade_until_custom_format_score` when configured).

---

### 4. `movie_files` (`MovieFile`)

Tracked video file on disk belonging to a `Movie` (`FR-007`, `FR-008`).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `movie_file_id` | `String(36)` | `PK` (UUID) | Unique identifier |
| `movie_id` | `String(36)` | `FK -> movies.movie_id` (`ON DELETE CASCADE`), `NOT NULL`, `INDEX` | Owning Movie |
| `tracked_library_file_id` | `String(36)` | `NULL`, `INDEX` | Link to core Feature `005` `TrackedLibraryFile.file_id` |
| `relative_path` | `String(1024)` | `NOT NULL` | Path relative to Movie's root folder |
| `absolute_path` | `String(2048)` | `NOT NULL`, `UNIQUE` | Resolved absolute path on disk |
| `size_bytes` | `BigInteger` | `NOT NULL`, default `0` | File size in bytes |
| `quality_id` | `String(64)` | `NOT NULL`, default `"unknown"` | Parsed/probed quality ID (e.g., `"bluray_1080p"`) |
| `quality_title` | `String(128)` | `NOT NULL`, default `"Unknown"` | Human-readable quality title |
| `edition` | `String(128)` | `NULL` | Parsed edition tag (e.g., `"Director's Cut"`) |
| `release_group` | `String(128)` | `NULL` | Release group name |
| `original_file_path` | `String(2048)` | `NULL` | Source path before import |
| `media_info_json` | `Text` | `NOT NULL`, default `"{}"` | Read-only probed technical metadata (`VideoMediaInfoDTO`: `probe_status`, `resolution`, `width`, `height`, `video_codec`, `video_bit_depth`, `video_dynamic_range`, `audio_codec`, `audio_channels`, `audio_languages`, `subtitle_languages`, `runtime_seconds`, `container`) |
| `subtitle_paths_json` | `Text` | `NOT NULL`, default `"[]"` | JSON list of imported companion subtitle relative paths |
| `imported_at` | `DateTime(tz=True)` | `NOT NULL` | Import / library scan registration timestamp |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

---

### 5. `movie_import_exclusions` (`MovieImportExclusion`)

Prevents deleted/excluded TMDB movies from being auto-re-added by Collection monitoring (`Assumptions`, `User Story 4`).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `exclusion_id` | `String(36)` | `PK` (UUID) | Unique identifier |
| `tmdb_id` | `Integer` | `NOT NULL`, `UNIQUE`, `INDEX` | Excluded TMDB Movie ID |
| `title` | `String(255)` | `NOT NULL` | Movie title at time of exclusion |
| `year` | `Integer` | `NULL` | Release year |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

---

### 6. `movies_metadata_cache` (`MoviesMetadataCache`)

Local TTL cache for TMDB movie details, search queries, and collections (`FR-002`). Explicit manual `Refresh Metadata` (`POST /api/v1/movies/library/{movie_id}/refresh`) bypasses cached reads (`force_refresh=True`) and overwrites the cache entry with fresh TMDB data.

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `cache_key` | `String(255)` | `PK` | Deterministic key (e.g., `"movie:603:en-US:US"`, `"collection:2344:en-US"`) |
| `payload_json` | `Text` | `NOT NULL` | Serialized normalized TMDB payload |
| `expires_at` | `DateTime(tz=True)` | `NOT NULL`, `INDEX` | Expiration timestamp (`now + cache_ttl_hours`) |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC timestamp |

---

## Movies Starter Seeds (Seeded Strictly When `movies` Is Enabled)

1. **Movies Quality Definitions (`mb_per_minute`, fallback runtime `110.0` min)** — 21 tiers preserving all 10 Feature `005` IDs plus full Radarr tiers:
   - `workprint` (5), `cam` (10), `telesync` (15), `telecine` (18), `sdtv` (20), `dvd` (22), `webrip_480p` (25), `webdl_480p` (28), `hdtv_720p` (30), `webrip_720p` (32), `webdl_720p` (35), `bluray_720p` (40), `hdtv_1080p` (45), `webrip_1080p` (48), `webdl_1080p` (50), `bluray_1080p` (60), `remux_1080p` (70), `webrip_2160p` (75), `webdl_2160p` (80), `bluray_2160p` (90), `remux_2160p` (100).
2. **Movies Starter Quality Profiles** (`FR-004`, seeded idempotently when zero profiles exist; `HD-720p/1080p` marked `is_default=True` and returned first by `list_quality_profiles` for Feature `005` compatibility):
   - `HD-720p/1080p` (**default**, cutoff `bluray_1080p`, allows 720p/1080p HDTV/WEBRip/WEBDL/Bluray)
   - `Any` (cutoff `bluray_1080p`, allows all non-CAM/TS/WP tiers)
   - `SD` (cutoff `dvd`, allows `sdtv`, `dvd`, `webrip_480p`, `webdl_480p`)
   - `Ultra-HD` (cutoff `bluray_2160p`, allows `webrip_2160p`, `webdl_2160p`, `bluray_2160p`, `remux_2160p`)
   - `HD-1080p Remux` (cutoff `remux_1080p`, allows `webdl_1080p`, `bluray_1080p`, `remux_1080p`)
3. **Movies Naming Config Defaults** (`FR-005`):
   - `folder_format`: `{Movie Title} ({Release Year})`
   - `file_format`: `{Movie Title} ({Release Year}) {[Edition Tags]} [{Quality Full}]{ [MediaInfo VideoDynamicRange]}{ [MediaInfo VideoCodec]}{ [MediaInfo AudioCodec]}{ - Release Group}`
4. **Movies Scoped Settings (`movies:*`)**:
   - `movies:availability.release_delay_days` = `90`
   - `movies:subtitles.import_extra_files` = `true`
   - `movies:subtitles.extra_extensions` = `[".srt", ".ass", ".sub", ".idx"]`
   - `movies:download_client.category` = `"harvester-movies"`
   - `movies:indexers.default_categories` = `["2000", "2010", "2020", "2030", "2040", "2045", "2050", "2060"]`
