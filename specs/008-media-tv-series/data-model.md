# Data Model: TV Series Media Module (`008-media-tv-series`)

**Branch**: `008-media-tv-series` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

All TV tables live in an independent Alembic branch (`src/media_harvester/media/tv/migrations/tv_0001_initial.py`, `branch_labels = ("tv",)`, `down_revision = None`) created **only** when `tv` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES`. Primary keys are string UUIDs (`String(36)`), timestamps are timezone-aware UTC (`DateTime(timezone=True)`), and schemas are 100% compatible with SQLite (WAL) and PostgreSQL 16+.

---

## 1. Entity Relationship Diagram

```mermaid
erDiagram
    tv_root_folders ||--o{ tv_series : "assigned root"
    tv_series ||--o{ tv_seasons : "contains"
    tv_series ||--o{ tv_episodes : "contains"
    tv_seasons ||--o{ tv_episodes : "groups"
    tv_series ||--o{ tv_episode_files : "owns files"
    tv_episode_files ||--o{ tv_episodes : "backs 1..N episodes (multi-episode)"
    tv_series ||--o{ tv_scene_mappings : "scene numbering overrides"
```

---

## 2. Tables & Field Specifications

### 2.1 `tv_root_folders`
Dedicated storage roots isolated strictly to TV Series.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `path` | `String(1024)` | NOT NULL, UNIQUE | Canonical normalized filesystem path |
| `label` | `String(128)` | NOT NULL, default `""` | Human-friendly label |
| `is_default` | `Boolean` | NOT NULL, default `False` | Marks default TV root folder |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp (UTC) |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp (UTC) |

### 2.2 `tv_series`
Top-level television or anime show.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `tvdb_id` | `Integer` | NULL, UNIQUE, INDEX | TheTVDB series identifier |
| `tmdb_id` | `Integer` | NULL, UNIQUE, INDEX | TMDB TV series identifier |
| `imdb_id` | `String(32)` | NULL, INDEX | IMDB identifier (`tt...`) |
| `title` | `String(512)` | NOT NULL, INDEX | Canonical series title |
| `sort_title` | `String(512)` | NOT NULL, INDEX | Leading-article-stripped sort title |
| `alternate_titles_json` | `Text` | NOT NULL, default `"[]"` | JSON array of alternate/scene/localized titles |
| `year` | `Integer` | NULL, INDEX | First-air release year |
| `series_type` | `String(16)` | NOT NULL, default `"standard"`, INDEX | `"standard"` \| `"daily"` \| `"anime"` |
| `status` | `String(32)` | NOT NULL, default `"continuing"`, INDEX | `"continuing"` \| `"ended"` \| `"upcoming"` |
| `network` | `String(128)` | NOT NULL, default `""` | Originating network / streaming service |
| `runtime_minutes` | `Integer` | NULL | Typical episode runtime in minutes |
| `overview` | `Text` | NOT NULL, default `""` | Series synopsis |
| `genres_json` | `Text` | NOT NULL, default `"[]"` | JSON list of genre strings |
| `poster_url` | `String(1024)` | NULL | Upstream poster URL |
| `poster_cache_path` | `String(512)` | NULL | Cached poster relative filename under `<data_dir>/media_cover/tv/` |
| `banner_url` | `String(1024)` | NULL | Upstream banner URL |
| `banner_cache_path` | `String(512)` | NULL | Cached banner relative filename under `<data_dir>/media_cover/tv/` |
| `fanart_url` | `String(1024)` | NULL | Upstream fanart/backdrop URL |
| `fanart_cache_path` | `String(512)` | NULL | Cached fanart relative filename under `<data_dir>/media_cover/tv/` |
| `monitored` | `Boolean` | NOT NULL, default `True`, INDEX | Series-level monitoring toggle |
| `monitor_new_seasons` | `String(16)` | NOT NULL, default `"all"` | Policy for newly announced seasons (`"all"` \| `"none"`, Clarification Q4) |
| `season_folder` | `Boolean` | NOT NULL, default `True` | Organize episodes inside `Season XX/` / `Specials/` subfolders |
| `quality_profile_id` | `String(36)` | NULL | Assigned TV Quality Profile ID |
| `root_folder_id` | `String(36)` | FK → `tv_root_folders.id` (SET NULL), NULL | Assigned TV Root Folder |
| `folder_path` | `String(1024)` | NOT NULL, default `""` | Computed series library directory path |
| `tags_json` | `Text` | NOT NULL, default `"[]"` | JSON array of tag strings |
| `added_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `refreshed_at` | `DateTime(tz)` | NULL | Last metadata refresh timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp |

### 2.3 `tv_seasons`
Season container belonging to a Series (`season_number = 0` represents Specials).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `series_id` | `String(36)` | FK → `tv_series.id` (CASCADE), NOT NULL, INDEX | Owning Series |
| `season_number` | `Integer` | NOT NULL | `0` = Specials, `1..N` = Regular seasons |
| `title` | `String(256)` | NOT NULL, default `""` | Optional season display title |
| `overview` | `Text` | NOT NULL, default `""` | Season overview |
| `poster_url` | `String(1024)` | NULL | Upstream season poster URL |
| `monitored` | `Boolean` | NOT NULL, default `True` | Season-level monitoring toggle (`False` by default for Season 0) |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

**Unique Constraint**: `uq_tv_seasons_series_season (series_id, season_number)`.

### 2.4 `tv_episode_files`
Physical video file on disk backing one or more Episodes (many-to-one for multi-episode files `S01E01E02`).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `series_id` | `String(36)` | FK → `tv_series.id` (CASCADE), NOT NULL, INDEX | Owning Series |
| `season_number` | `Integer` | NOT NULL, INDEX | Season number of the file |
| `tracked_file_id` | `String(36)` | NULL, INDEX | Linked core `tracked_library_files.file_id` |
| `relative_path` | `String(1024)` | NOT NULL | Path relative to TV Root Folder |
| `absolute_path` | `String(1024)` | NOT NULL, UNIQUE | Absolute filesystem path |
| `size_bytes` | `BigInteger` | NOT NULL, default `0` | File size in bytes |
| `quality_id` | `String(64)` | NOT NULL, default `"unknown"` | Parsed/probed TV quality tier ID |
| `quality_title` | `String(128)` | NOT NULL, default `"Unknown"` | Human-readable quality title |
| `release_group` | `String(128)` | NULL | Release group |
| `release_title` | `String(512)` | NOT NULL, default `""` | Grabbed release title or source filename |
| `edition` | `String(128)` | NULL | Optional edition / dual-audio / revision tags |
| `custom_format_score` | `Integer` | NOT NULL, default `0` | Custom Format score snapshot |
| `media_info_json` | `Text` | NOT NULL, default `"{}"` | Read-only probed video technical metadata JSON |
| `companion_subtitles_json` | `Text` | NOT NULL, default `"[]"` | JSON array of imported companion subtitle relative paths |
| `imported_at` | `DateTime(tz)` | NOT NULL | Import/scan timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

### 2.5 `tv_episodes`
Individual episode belonging to a Season & Series, with nullable FK to `tv_episode_files.id`.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `series_id` | `String(36)` | FK → `tv_series.id` (CASCADE), NOT NULL, INDEX | Owning Series |
| `season_id` | `String(36)` | FK → `tv_seasons.id` (CASCADE), NOT NULL, INDEX | Owning Season |
| `season_number` | `Integer` | NOT NULL, INDEX | Denormalized season number |
| `episode_number` | `Integer` | NOT NULL | Episode number within season |
| `absolute_episode_number` | `Integer` | NULL, INDEX | Sequential anime absolute episode number |
| `title` | `String(512)` | NOT NULL, default `"TBA"` | Episode title |
| `overview` | `Text` | NOT NULL, default `""` | Episode synopsis |
| `air_date_utc` | `DateTime(tz)` | NULL, INDEX | Original air date/time in UTC |
| `runtime_minutes` | `Integer` | NULL | Episode-specific runtime (falls back to `tv_series.runtime_minutes`) |
| `monitored` | `Boolean` | NOT NULL, default `True`, INDEX | Episode-level monitoring toggle |
| `episode_file_id` | `String(36)` | FK → `tv_episode_files.id` (SET NULL), NULL, INDEX | Linked physical file (shared across episodes for multi-episode files) |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

**Unique Constraint**: `uq_tv_episodes_series_season_ep (series_id, season_number, episode_number)`.

### 2.6 `tv_scene_mappings`
Optional per-series scene-numbering overrides / absolute offsets (`Edge Cases`, `FR-005`).

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(36)` | PK | UUID primary key |
| `series_id` | `String(36)` | FK → `tv_series.id` (CASCADE), NOT NULL, INDEX | Target Series |
| `scene_title` | `String(512)` | NULL | Optional alternate scene release title |
| `scene_season` | `Integer` | NULL | Scene release season number |
| `target_season` | `Integer` | NULL | Canonical metadata season number |
| `episode_offset` | `Integer` | NOT NULL, default `0` | Additive episode offset (`canonical_ep = scene_ep + episode_offset`) |
| `absolute_offset` | `Integer` | NOT NULL, default `0` | Additive anime absolute number offset |
| `note` | `String(256)` | NOT NULL, default `""` | Operator note |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |

### 2.7 `tv_metadata_cache`
Local TTL cache for TVDB v4 & TMDB TV responses.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `cache_key` | `String(256)` | PK | Normalized key (`"tmdb_tv:1399"`, `"tvdb_v4:121361"`, `"search:..."`) |
| `provider` | `String(64)` | NOT NULL | `"tmdb_tv"` \| `"tvdb_v4"` |
| `payload_json` | `Text` | NOT NULL | Cached serialized JSON payload |
| `expires_at` | `DateTime(tz)` | NOT NULL, INDEX | Expiration timestamp (UTC) |
| `created_at` | `DateTime(tz)` | NOT NULL | Cache write timestamp |

### 2.8 `tv_preferences`
Singleton row (`id = "default"`) storing isolated TV Media Management, Naming, Season Pack, and Category settings.

| Column | Type | Constraints | Description |
|--------|------|-------------|-------------|
| `id` | `String(32)` | PK, default `"default"` | Singleton key |
| `standard_episode_format` | `String(512)` | NOT NULL | Default `"{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]"` |
| `daily_episode_format` | `String(512)` | NOT NULL | Default `"{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]"` |
| `anime_episode_format` | `String(512)` | NOT NULL | Default `"{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000} - {Episode Title} [{Quality Full}]"` |
| `series_folder_format` | `String(512)` | NOT NULL | Default `"{Series Title} ({Series Year})"` |
| `season_folder_format` | `String(256)` | NOT NULL | Default `"Season {Season:00}"` |
| `specials_folder_format` | `String(256)` | NOT NULL | Default `"Specials"` |
| `multi_episode_style` | `String(16)` | NOT NULL, default `"extend"` | `"extend"` \| `"duplicate"` \| `"repeat"` \| `"scene"` \| `"range"` |
| `import_unmonitored_in_season_pack` | `Boolean` | NOT NULL, default `False` | Import or skip unmonitored episodes bundled inside a grabbed season pack |
| `season_pack_min_eligibility_percent` | `Integer` | NOT NULL, default `75` | Minimum % of monitored aired season episodes that must be missing/upgradeable |
| `unmonitor_deleted_episodes` | `Boolean` | NOT NULL, default `False` | Unmonitor episodes whose files vanish externally during `tv.disk_sync` |
| `import_extra_subtitles` | `Boolean` | NOT NULL, default `True` | Import companion `.srt`/`.ass`/`.sub`/`.idx` alongside episode video files |
| `extra_subtitle_extensions_json` | `Text` | NOT NULL, default `'[\".srt\",\".ass\",\".sub\",\".idx\"]'` | Allowed companion subtitle extensions |
| `tv_indexer_categories_json` | `Text` | NOT NULL, default `'[\"5000\"]'` | Default indexer categories for Standard & Daily series (Clarification Q5) |
| `anime_indexer_categories_json` | `Text` | NOT NULL, default `'[\"5070\"]'` | Default indexer categories for Anime series (Clarification Q5) |
| `updated_at` | `DateTime(tz)` | NOT NULL | Last update timestamp |

---

## 3. State Transitions & Operational Invariants

### 3.1 Add-Time Monitoring Policy Matrix (`FR-005`, Clarification Q4)

| Policy | Season `0` (Specials) | Regular Seasons & Episodes | Default `monitor_new_seasons` |
|--------|-----------------------|----------------------------|-------------------------------|
| `all` | Unmonitored | All regular episodes monitored | `all` |
| `future` | Unmonitored | Only episodes with `air_date_utc > now` (or `NULL`) monitored | `all` |
| `missing` | Unmonitored | All episodes without a file monitored | `all` |
| `existing` | Unmonitored | Only episodes that already have a linked file monitored | `none` |
| `first_season` | Unmonitored | Only Season 1 episodes monitored | `none` |
| `latest_season` | Unmonitored | Only highest regular season episodes monitored | `all` |
| `pilot_only` | Unmonitored | Only `S01E01` monitored | `none` |
| `none` | Unmonitored | Zero episodes monitored | `none` |

### 3.2 Reference-Counted Multi-Episode File Retention (`FR-007`, Clarification Q3)

```text
On episode E upgrading from old_file_id -> new_file_id:
  1. Update E.episode_file_id = new_file_id
  2. Query COUNT(tv_episodes.id) WHERE episode_file_id == old_file_id
  3. IF count == 0:
       Move old_file (+ companion subtitles) to TV recycle bin (or safe unlink)
       Delete tv_episode_files row for old_file_id
     ELSE:
       Leave old_file completely intact on disk for remaining linked episode(s)
```
