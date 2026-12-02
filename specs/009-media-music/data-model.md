# Data Model: Music Media Module (`009-media-music`)

**Branch**: `009-media-music` | **Date**: 2026-12-02  
**Alembic Migration**: `src/media_harvester/media/music/migrations/music_0001_initial.py`  
**Revision**: `music_0001_initial` | **Branch Label**: `("music",)` | **Down Revision**: `None`  
**Storage Compatibility**: Dual SQLAlchemy 2.x async support for SQLite (WAL) and PostgreSQL 16+. Zero Music tables are created when `music` is not enabled (Constitution Principle III).

---

## Entity Relationship Overview

```text
music_root_folders (1) ──────────< (N) music_artists (N) >────────── (1) music_metadata_profiles
                                            │
                                            │ (1:N, CASCADE)
                                            ▼
                                      music_albums (Release Group)
                                       │         │
                     (1:N, CASCADE)    │         │ (1:N, CASCADE)
                                       ▼         ▼
                          music_album_releases   music_track_files
                                       │              ▲
                     (1:N, CASCADE)    │              │ (nullable FK, SET NULL)
                                       ▼              │
                                  music_tracks ───────┘

music_settings (singleton row id="default") — Music naming templates & companion allowlist
```

**Table Creation Order (Avoids Circular FKs across SQLite & PostgreSQL)**:
1. `music_root_folders`
2. `music_metadata_profiles`
3. `music_settings`
4. `music_artists`
5. `music_albums`
6. `music_album_releases`
7. `music_track_files`
8. `music_tracks`

---

## Tables & Validation Rules

### 1. `music_root_folders`
Isolated filesystem storage roots dedicated to Music (`FR-009`).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `path` | `String(1024)` | `NOT NULL, UNIQUE` | Normalized absolute path |
| `label` | `String(128)` | `NOT NULL, DEFAULT ''` | Optional display label |
| `is_default` | `Boolean` | `NOT NULL, DEFAULT false` | At most one default; first folder auto-default |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Validation**: Path must be absolute, exist on disk (or created if parent writable on admin opt-in), and must not be a subdirectory of another Music root folder. Deleting a root folder in use by any Artist is rejected (`409 Conflict`).

---

### 2. `music_metadata_profiles`
Music-scoped Release Group monitoring rules (`FR-003`, Clarification Q3).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `name` | `String(128)` | `NOT NULL, UNIQUE` | Profile display name |
| `primary_types_json` | `Text` | `NOT NULL, DEFAULT '["Album","EP"]'` | Allowed Release Group primary types (`Album`, `EP`, `Single`, `Broadcast`, `Other`) |
| `allowed_secondary_types_json` | `Text` | `NOT NULL, DEFAULT '["Studio"]'` | Explicitly allowed secondary types (`Studio` represents empty secondary types list on MusicBrainz) |
| `excluded_secondary_types_json` | `Text` | `NOT NULL, DEFAULT '["Live","Compilation","Soundtrack","Remix","Demo","DJ-mix"]'` | Excluded secondary types |
| `is_default` | `Boolean` | `NOT NULL, DEFAULT false` | Exactly one default when seeded |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Seeded Profiles (strictly when `music` is enabled)**:
- `Standard (Album + EP)` (`is_default=True`): primary `["Album", "EP"]`, allowed secondary `["Studio"]`, excluded `["Live", "Compilation", "Soundtrack", "Remix", "Demo", "DJ-mix"]`
- `Studio Albums Only`: primary `["Album"]`, allowed secondary `["Studio"]`, excluded `["Live", "Compilation", "Soundtrack", "Remix", "Demo", "DJ-mix"]`
- `All Releases`: primary `["Album", "EP", "Single", "Broadcast", "Other"]`, allowed secondary `["Studio", "Live", "Compilation", "Soundtrack", "Remix", "Demo", "DJ-mix"]`, excluded `[]`

**Matching Rule**: An album matches a Metadata Profile iff:
1. `album.primary_type` is in `primary_types`, AND
2. If `album.secondary_types` is empty: `"Studio"` is in `allowed_secondary_types` (or `excluded_secondary_types` is empty), AND
3. If `album.secondary_types` is non-empty: NONE of `album.secondary_types` are in `excluded_secondary_types`, AND at least one is in `allowed_secondary_types`.

**Retroactivity Rule (Clarification Q3)**: When a Metadata Profile is edited or reassigned to an existing Artist, every existing Album of the affected artist(s) with `0` owned `TrackFile`s (`unowned`) has `monitored` recalculated against the updated profile; albums with `>= 1` owned `TrackFile` remain untouched.

---

### 3. `music_settings`
Singleton Music-specific naming templates and companion release-file policy (`FR-007`, `FR-008`, Clarification Q4).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(32)` | `PRIMARY KEY` | Always `"default"` |
| `artist_folder_format` | `String(512)` | `NOT NULL` | Default: `{Artist Name}` |
| `album_folder_format` | `String(512)` | `NOT NULL` | Default: `{Album Title} ({Release Year})` |
| `standard_track_format` | `String(512)` | `NOT NULL` | Default: `{Track:00} - {Track Title}` |
| `multi_disc_track_format` | `String(512)` | `NOT NULL` | Default: `Disc {Medium:00}/{Track:00} - {Track Title}` |
| `various_artists_track_format` | `String(512)` | `NOT NULL` | Default: `{Track:00} - {Track Artist} - {Track Title}` |
| `colon_replacement` | `String(32)` | `NOT NULL, DEFAULT 'space_dash'` | `delete`, `dash`, `space_dash`, `space_dash_space` |
| `companion_file_extensions_json` | `Text` | `NOT NULL, DEFAULT '[".lrc",".cue",".log"]'` | Pre-existing download companion extensions allowlist (NEVER generates `.nfo`/artwork) |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Validation**: Companion allowlist rejects `.nfo`, `.opf`, `.json`, `.jpg`, `.jpeg`, `.png`, `.webp`, `.exe`, `.bat`, `.sh`, `.cmd` so Constitution Principle II & security guardrails can never be bypassed.

---

### 4. `music_artists`
Tracked musical artist, band, or canonical `Various Artists` entity (`FR-005`, Clarification Q5).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `musicbrainz_artist_id` | `String(36)` | `NULLABLE, UNIQUE` | MusicBrainz UUID (`89ad4ac3-39f7-470e-963a-56509c546377` for VA); `NULL` for opt-in local tag-derived records (SQLite & Postgres allow multiple `NULL`s in `UNIQUE`) |
| `name` | `String(512)` | `NOT NULL` | Canonical artist name |
| `sort_name` | `String(512)` | `NOT NULL` | Sortable name (e.g., `Beatles, The`) |
| `disambiguation` | `String(512)` | `NOT NULL, DEFAULT ''` | MusicBrainz disambiguation subtitle |
| `artist_type` | `String(64)` | `NOT NULL, DEFAULT ''` | `Person`, `Group`, `Orchestra`, `Other` |
| `status` | `String(32)` | `NOT NULL, DEFAULT 'continuing'` | `continuing`, `ended` |
| `overview` | `Text` | `NOT NULL, DEFAULT ''` | Artist bio/notes |
| `genres_json` | `Text` | `NOT NULL, DEFAULT '[]'` | JSON list of genres/tags |
| `tags_json` | `Text` | `NOT NULL, DEFAULT '[]'` | User-assigned tags (Bulk Edit/filtering) |
| `is_various_artists` | `Boolean` | `NOT NULL, DEFAULT false` | True for canonical VA compilation entity |
| `is_local_unlinked` | `Boolean` | `NOT NULL, DEFAULT false` | True for opt-in local tag-derived artists (skipped by automated MB refresh) |
| `monitored` | `Boolean` | `NOT NULL, DEFAULT true` | Master Artist monitoring toggle |
| `monitor_policy` | `String(32)` | `NOT NULL, DEFAULT 'all'` | `all`, `future`, `missing`, `existing`, `first`, `latest`, `none` |
| `quality_profile_id` | `String(36)` | `NOT NULL` | References Music-scoped core `quality_profiles.id` |
| `metadata_profile_id` | `String(36)` | `NOT NULL, FK(music_metadata_profiles.id)` | Assigned Music Metadata Profile |
| `root_folder_id` | `String(36)` | `NOT NULL, FK(music_root_folders.id)` | Assigned Music Root Folder |
| `folder_path` | `String(1024)` | `NOT NULL` | Computed target artist folder path |
| `artwork_cache_key` | `String(255)` | `NULLABLE` | Key into `<data_dir>/cache/music/artwork/` |
| `last_metadata_refresh_at` | `DateTime(tz=True)` | `NULLABLE` | Last MusicBrainz sync timestamp |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Indexes**: `ix_music_artists_sort_name`, `ix_music_artists_monitored`, `ix_music_artists_metadata_profile_id`, `ix_music_artists_root_folder_id`.

---

### 5. `music_albums`
Conceptual Album / Release Group belonging to an Artist (`FR-005`, Clarification Q5).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `artist_id` | `String(36)` | `NOT NULL, FK(music_artists.id, ON DELETE CASCADE)` | Owning artist |
| `musicbrainz_release_group_id` | `String(36)` | `NULLABLE, UNIQUE` | MusicBrainz Release Group UUID; `NULL` for local tag-derived albums |
| `title` | `String(512)` | `NOT NULL` | Album title |
| `sort_title` | `String(512)` | `NOT NULL` | Sortable title |
| `disambiguation` | `String(512)` | `NOT NULL, DEFAULT ''` | Disambiguation subtitle |
| `primary_type` | `String(32)` | `NOT NULL, DEFAULT 'Album'` | `Album`, `EP`, `Single`, `Broadcast`, `Other` |
| `secondary_types_json` | `Text` | `NOT NULL, DEFAULT '[]'` | JSON list e.g. `["Live"]`, `["Compilation"]`, `["Soundtrack"]` |
| `release_date` | `Date` | `NULLABLE` | First release date (`YYYY-MM-DD`) |
| `release_year` | `Integer` | `NULLABLE` | Release year |
| `overview` | `Text` | `NOT NULL, DEFAULT ''` | Album notes |
| `genres_json` | `Text` | `NOT NULL, DEFAULT '[]'` | JSON genres |
| `artwork_cache_key` | `String(255)` | `NULLABLE` | Cached Cover Art Archive key |
| `is_local_unlinked` | `Boolean` | `NOT NULL, DEFAULT false` | True for opt-in local tag-derived albums |
| `monitored` | `Boolean` | `NOT NULL, DEFAULT true` | Album monitoring toggle |
| `selected_release_id` | `String(36)` | `NULLABLE` | Active `music_album_releases.id` |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Indexes**: `ix_music_albums_artist_id`, `ix_music_albums_release_date`, `ix_music_albums_monitored`, `ix_music_albums_primary_type`.

---

### 6. `music_album_releases`
Published edition of an Album (Standard CD, Deluxe Web, Japanese Bonus, 2-Disc Vinyl) (`FR-005`).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `album_id` | `String(36)` | `NOT NULL, FK(music_albums.id, ON DELETE CASCADE)` | Parent Album |
| `musicbrainz_release_id` | `String(36)` | `NULLABLE, UNIQUE` | MusicBrainz Release UUID; `NULL` for local tag-derived release |
| `title` | `String(512)` | `NOT NULL` | Edition title |
| `status` | `String(64)` | `NOT NULL, DEFAULT 'Official'` | `Official`, `Promotion`, `Bootleg`, `Pseudo-Release` |
| `country` | `String(16)` | `NOT NULL, DEFAULT ''` | ISO country code (`US`, `XW`, `JP`, `GB`) |
| `media_format` | `String(64)` | `NOT NULL, DEFAULT 'Digital Media'` | `CD`, `Digital Media`, `12" Vinyl`, `SACD` |
| `label` | `String(256)` | `NOT NULL, DEFAULT ''` | Record label |
| `catalog_number` | `String(128)` | `NOT NULL, DEFAULT ''` | Catalog number |
| `release_date` | `Date` | `NULLABLE` | Edition release date |
| `medium_count` | `Integer` | `NOT NULL, DEFAULT 1` | Disc/medium count (`> 1` triggers Multi-Disc template!) |
| `track_count` | `Integer` | `NOT NULL, DEFAULT 0` | Expected total track count across all media |
| `is_selected` | `Boolean` | `NOT NULL, DEFAULT false` | True on the active edition |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Indexes**: `ix_music_album_releases_album_id`.

---

### 7. `music_track_files`
Physical audio files on disk owned by an Artist and Album (`FR-005`, `FR-007`).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `artist_id` | `String(36)` | `NOT NULL, FK(music_artists.id, ON DELETE CASCADE)` | Parent Artist |
| `album_id` | `String(36)` | `NOT NULL, FK(music_albums.id, ON DELETE CASCADE)` | Parent Album |
| `disc_number` | `Integer` | `NOT NULL, DEFAULT 1` | Medium/disc number |
| `track_number` | `Integer` | `NOT NULL, DEFAULT 1` | Track position on disc |
| `relative_path` | `String(1024)` | `NOT NULL` | Path relative to Artist Root Folder |
| `absolute_path` | `String(1536)` | `NOT NULL, UNIQUE` | Full filesystem path |
| `size_bytes` | `BigInteger` | `NOT NULL` | Exact file byte size |
| `quality_id` | `String(64)` | `NOT NULL` | Real probed quality ID (`flac_16bit`, `flac_24bit`, `mp3_320`, etc.) |
| `quality_title` | `String(64)` | `NOT NULL` | Display quality title (`FLAC`, `FLAC-24bit`, `MP3-320`, etc.) |
| `release_group` | `String(128)` | `NOT NULL, DEFAULT ''` | Parsed release group |
| `source_type` | `String(32)` | `NOT NULL, DEFAULT ''` | `WEB`, `CD`, `Vinyl`, `SACD` |
| `edition_tags_json` | `Text` | `NOT NULL, DEFAULT '[]'` | Parsed edition tags (`Deluxe`, `Remaster`, etc.) |
| `codec` | `String(32)` | `NOT NULL` | Probed codec (`flac`, `mp3`, `alac`, `aac`, `ogg_vorbis`, `opus`, `ape`, `wav`) |
| `is_lossless` | `Boolean` | `NOT NULL, DEFAULT false` | True iff probed codec is lossless |
| `bitrate_kbps` | `Integer` | `NULLABLE` | Real probed bitrate |
| `bitrate_mode` | `String(16)` | `NULLABLE` | `LOSSLESS`, `CBR`, `VBR` |
| `sample_rate_hz` | `Integer` | `NULLABLE` | Real probed sample rate (e.g., `44100`, `96000`) |
| `bit_depth` | `Integer` | `NULLABLE` | Real probed bit depth (e.g., `16`, `24`) |
| `channels` | `Integer` | `NULLABLE` | Channel count (e.g., `2`) |
| `duration_ms` | `Integer` | `NOT NULL, DEFAULT 0` | Real probed track duration |
| `audio_tags_json` | `Text` | `NOT NULL, DEFAULT '{}'` | Read-only snapshot of embedded audio tags |
| `companion_files_json` | `Text` | `NOT NULL, DEFAULT '[]'` | Preserved allowlisted companion paths (`.lrc`, `.cue`, `.log`) |
| `file_sha256` | `String(64)` | `NOT NULL, DEFAULT ''` | SHA-256 checksum recorded on import (verifies byte-identical integrity) |
| `imported_at` | `DateTime(tz=True)` | `NOT NULL` | Import timestamp |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Indexes**: `ix_music_track_files_artist_id`, `ix_music_track_files_album_id`.

---

### 8. `music_tracks`
Individual track entries on an `AlbumRelease` (`FR-005`).

| Column | Type | Constraints | Notes |
|--------|------|-------------|-------|
| `id` | `String(36)` | `PRIMARY KEY` | UUIDv4 |
| `album_release_id` | `String(36)` | `NOT NULL, FK(music_album_releases.id, ON DELETE CASCADE)` | Parent Album Release |
| `album_id` | `String(36)` | `NOT NULL, FK(music_albums.id, ON DELETE CASCADE)` | Parent Album (for fast queries) |
| `musicbrainz_recording_id` | `String(36)` | `NULLABLE` | MusicBrainz Recording UUID |
| `musicbrainz_track_id` | `String(36)` | `NULLABLE` | MusicBrainz Track UUID |
| `medium_number` | `Integer` | `NOT NULL, DEFAULT 1` | Disc number (1-indexed) |
| `medium_format` | `String(64)` | `NOT NULL, DEFAULT 'CD'` | `CD`, `Digital Media`, `Vinyl` |
| `medium_title` | `String(256)` | `NOT NULL, DEFAULT ''` | Optional disc subtitle |
| `track_number` | `Integer` | `NOT NULL` | Track number on disc (1-indexed) |
| `title` | `String(512)` | `NOT NULL` | Track title |
| `track_artist` | `String(512)` | `NOT NULL, DEFAULT ''` | Per-track artist credit (essential for `Various Artists`) |
| `duration_ms` | `Integer` | `NOT NULL, DEFAULT 0` | Expected track duration in ms |
| `track_file_id` | `String(36)` | `NULLABLE, FK(music_track_files.id, ON DELETE SET NULL)` | Linked owned Track File |
| `created_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |
| `updated_at` | `DateTime(tz=True)` | `NOT NULL` | UTC |

**Indexes**: `ix_music_tracks_album_release_id`, `ix_music_tracks_album_id`, `ix_music_tracks_track_file_id`, `uq_music_tracks_release_disc_num` UNIQUE on `(album_release_id, medium_number, track_number)`.

---

## State Transitions

### Album Ownership Status (Derived)
- **`unreleased`**: `release_date > today` AND `owned_tracks == 0`
- **`downloading`**: Active non-failed download tracked in `core.downloads` for this `album_id`
- **`owned`**: `expected_tracks > 0` AND `owned_tracks >= expected_tracks` (or `owned_tracks > 0` on partial import, accompanied by `is_partial=True` & `owned_track_count / total_track_count`)
- **`partial`**: `0 < owned_tracks < expected_tracks` (e.g., after an audited Manual Import `Import Partial Album` override or vanished track detected by `music.disk_sync`)
- **`missing`**: `monitored == True` AND `(release_date is None or release_date <= today)` AND `owned_tracks == 0` AND not downloading
- **`unmonitored`**: `monitored == False` AND `owned_tracks == 0`

### Album Import State Machine (Clarifications Q1 & Q2)
1. **Completed Download Received** → `AudioProbe` reads every audio file strictly read-only (`asyncio.to_thread`).
   - Any corrupt/unreadable audio file → **BLOCK** (`Unreadable Audio File`, routed to Queue / Manual Import).
2. **Release Edition Match** → `MusicEditionMatcher` scores all `AlbumRelease` candidates under the `Album`, picks top-scoring edition, maps tracks.
   - Missing expected tracks (`mapped < expected`) → **BLOCK** (`Incomplete Album`, routed to Queue / Manual Import unless `allow_partial_import=True` in Manual Import).
3. **Real Probed Quality Verification (Q1)** → Computes weakest probed track tier (`effective_quality_id`):
   - Advertised lossless AND probed lossy → **BLOCK** (`Quality Mismatch: Fake/Transcoded Lossy`, routed to Queue / Manual Import).
   - Probed tier disallowed by Artist's Quality Profile OR strict downgrade vs. existing owned files → **BLOCK** (`Quality Mismatch: Disallowed/Downgrade`, routed to Queue / Manual Import).
   - Otherwise (including legitimate lossless variance like 16-bit vs 24-bit FLAC allowed by profile) → **PASS** with `effective_quality_id` recorded.
4. **Atomic Staging & Upgrade**:
   - Stage all mapped tracks (+ allowlisted `.lrc`/`.cue`/`.log` companions present in download) via hardlink (torrent) or atomic move (usenet) into rendered destination paths (using Q4 template precedence).
   - If staging fails on any track → rollback all staged files, preserve existing library untouched.
   - If upgrade → move superseded old `TrackFile`s to configured Music recycle bin, delete superseded `music_track_files` rows, commit new `music_track_files` rows, link `music_tracks.track_file_id`, record History event (with `partial_import_override` flag when applicable).
