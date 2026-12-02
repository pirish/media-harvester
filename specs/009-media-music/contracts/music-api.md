# API Contract: Music Media Module (`/api/v1/music/*`)

**Branch**: `009-media-music` | **Date**: 2026-12-02  
**Mount Condition**: Mounted **ONLY** when `music` is listed in `HARVESTER_ENABLED_MEDIA_TYPES`. When disabled, every `/api/v1/music/*` route returns `404 Not Found` (Constitution Principle III).

**RBAC Policy (`FR-010`, Edge Cases)**:
- `readonly`: `GET` endpoints (artists, albums, releases, tracks, calendar, `.ics`, wanted, queue, history, blocklist, naming preview, artwork, root folders list, metadata profiles list).
- `curator` (scoped to `music`) & `admin`: Artist/Album add, edit, bulk-edit, delete, monitor toggle, edition switch, metadata refresh, automatic/interactive search, grab, manual import, blocklist delete, library scan & commit, organize/rename preview & apply, metadata profile CRUD, Music Quality/Release/Naming settings updates.
- `admin` only: Music Root Folder create/delete, filesystem-sensitive Import Settings, MusicBrainz provider/mirror configuration.

---

## 1. Metadata Search & Artwork

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `GET` | `/api/v1/music/search` | `readonly` | Search MusicBrainz (`q`, `entity=artist\|album`, optional `mbid`); returns results with `already_in_library` flag, genres, disambiguation, release type, and cached artwork URL |
| `GET` | `/api/v1/music/artwork/{kind}/{key}` | `readonly` | Serves Cover Art Archive / artist artwork strictly from `<data_dir>/cache/music/artwork/` (never from user Music folders) |

---

## 2. Artists & Discography

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `GET` | `/api/v1/music/artists` | `readonly` | List tracked artists (`search`, `monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `tag`, `sort_by`, `sort_dir`) with album/track ownership stats |
| `POST` | `/api/v1/music/artists` | `curator` | Add artist by `musicbrainz_artist_id` (fetching discography + releases + tracklists from MusicBrainz, applying `metadata_profile_id` and `monitor_policy` in `{all, future, missing, existing, first, latest, none}`, optional `search_for_missing=true`) |
| `GET` | `/api/v1/music/artists/{artist_id}` | `readonly` | Artist detail including discography grouped by release type (`Albums`, `EPs`, `Singles`, `Compilations`, `Live`, `Soundtracks`, `Other`), completion counts, and computed folder path |
| `PATCH` | `/api/v1/music/artists/{artist_id}` | `curator` | Update artist (`monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `move_files=false`, `tags`); changing `metadata_profile_id` re-evaluates existing unowned albums while leaving owned albums untouched (Clarification Q3); changing `root_folder_id` touches disk ONLY if `move_files=true` |
| `DELETE` | `/api/v1/music/artists/{artist_id}` | `curator` | Safe delete (`delete_files=false` default; `delete_files=true` moves tracked audio files to configured Music recycle bin) |
| `POST` | `/api/v1/music/artists/{artist_id}/refresh` | `curator` | Refresh artist discography & releases from MusicBrainz (no-op with info message for `is_local_unlinked=true` artists); newly discovered matching albums inherit monitoring rules |
| `POST` | `/api/v1/music/artists/{artist_id}/search` | `curator` | Trigger rate-limit-aware automatic search for all monitored missing/upgradeable albums of this artist |
| `POST` | `/api/v1/music/artists/bulk-edit` | `curator` | Atomic Bulk Edit across `artist_ids` (`monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `move_files=false`, `tags_add`, `tags_remove`, `tags_replace`); re-evaluates unowned albums if `metadata_profile_id` changed; completes `< 2s` for 100 artists (`SC-005`) |
| `POST` | `/api/v1/music/artists/bulk-delete` | `curator` | Atomic Bulk Delete across `artist_ids` (`delete_files=false` default) |

---

## 3. Albums, Editions & Tracks

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `GET` | `/api/v1/music/albums/{album_id}` | `readonly` | Album detail: active `AlbumRelease`, all available `AlbumRelease` editions, per-disc tracklist with durations, per-track artist credits, linked `TrackFile` probed quality badges (`codec`, `bit_depth`, `sample_rate_hz`, `bitrate_kbps`, `quality_title`), and album History |
| `PATCH` | `/api/v1/music/albums/{album_id}` | `curator` | Toggle album `monitored` flag or switch `selected_release_id` (re-linking existing `TrackFile`s cleanly by disc/track where applicable) |
| `DELETE` | `/api/v1/music/albums/{album_id}/files/{track_file_id}` | `curator` | Remove a tracked file record (`delete_from_disk=false` default; moves to Music recycle bin if `true`) |
| `POST` | `/api/v1/music/albums/{album_id}/search` | `curator` | Automatic search + evaluate + grab best approved candidate for this album |
| `GET` | `/api/v1/music/albums/{album_id}/interactive-search` | `readonly` | Query Music indexers (`3000`/`3010`/`3040`) and return parsed + Decision-Engine-scored candidates (with quality tier, lossless/lossy, source, edition, custom format score, and rejection reasons) |
| `POST` | `/api/v1/music/albums/{album_id}/grab` | `curator` | Grab a specific release candidate into external download client under isolated Music category (`harvester-music`) |

---

## 4. Calendar & Wanted

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `GET` | `/api/v1/music/calendar` | `readonly` | Album release calendar (`start`, `end`, `monitored_only=true`, `primary_types`, `include_unmonitored`) returning artist, album, release type, release date, artwork URL, and status (`unreleased`, `downloading`, `owned`, `partial`, `missing`) |
| `GET` | `/api/v1/music/calendar.ics` | `readonly` (or `?apikey=`) | RFC 5545 read-only iCalendar feed using `require_calendar_access("music")` with mandatory API-key log redaction (`FR-010`) |
| `GET` | `/api/v1/music/wanted/missing` | `readonly` | Paginated list of monitored albums with `0` owned tracks (released or undated) |
| `GET` | `/api/v1/music/wanted/cutoff-unmet` | `readonly` | Paginated list of monitored albums with owned tracks below their Artist's Quality Profile cutoff |
| `POST` | `/api/v1/music/wanted/search` | `curator` | Batch automatic search for specified `album_ids` (or `mode="missing"|"cutoff_unmet"`, `search_all=true`) |

---

## 5. Manual Import, Library Scanner & Organize/Rename

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `POST` | `/api/v1/music/manual-import` | `curator` | Resolve a blocked/local album folder (`source_path`, `artist_id`, `album_id`, optional `album_release_id`, `allow_partial_import=false`, `allow_quality_override=false`, `import_as_local=false`, optional `download_id`); supports Clarification Q2 (`Import Partial Album` override with History audit note) and Q5 (local tag-derived import) |
| `POST` | `/api/v1/music/library-import/scan` | `curator` | **Step 1 (Strictly Read-Only)**: Inspects a Music Root Folder (or subpath) via read-only audio probing + folder grouping; returns proposed MusicBrainz artist/album matches, track counts, probed formats, multi-disc/Various Artists groupings, and `unmatched` folders with zero disk or DB writes |
| `POST` | `/api/v1/music/library-import/commit` | `curator` | **Step 2**: Registers confirmed items (either MusicBrainz-matched with `musicbrainz_artist_id`/`musicbrainz_release_group_id` OR explicit opt-in `import_as_local=true` tag-derived records per Clarification Q5), leaving all existing files untouched on disk |
| `POST` | `/api/v1/music/organize/preview` | `curator` | Dry-run rename preview (`artist_id` and/or `album_id`) computing current vs. target paths using Music's 5 templates & Q4 precedence with zero disk writes |
| `POST` | `/api/v1/music/organize/apply` | `curator` | Applies confirmed atomic renames on disk and updates `music_track_files` paths + History |

---

## 6. Metadata Profiles, Root Folders & Isolated Music Settings

| Method | Path | Role | Description |
|--------|------|------|-------------|
| `GET` | `/api/v1/music/metadata-profiles` | `readonly` | List Music Metadata Profiles |
| `POST` | `/api/v1/music/metadata-profiles` | `curator` | Create a Metadata Profile |
| `PATCH` | `/api/v1/music/metadata-profiles/{profile_id}` | `curator` | Update a Metadata Profile and immediately re-evaluate existing unowned albums of all linked artists (Clarification Q3) |
| `DELETE` | `/api/v1/music/metadata-profiles/{profile_id}` | `curator` | Delete a Metadata Profile (rejects `409 Conflict` if assigned to any Artist or last profile) |
| `GET` | `/api/v1/music/root-folders` | `readonly` | List Music Root Folders with live accessibility check and free/total disk space |
| `POST` | `/api/v1/music/root-folders` | `admin` | Add a Music Root Folder |
| `DELETE` | `/api/v1/music/root-folders/{folder_id}` | `admin` | Delete a Music Root Folder (rejects `409 Conflict` if assigned to any Artist) |
| `GET` | `/api/v1/music/settings` | `readonly` | Fetch Music Naming Templates (5 templates), `colon_replacement`, and companion allowlist |
| `PATCH` | `/api/v1/music/settings` | `curator` (`admin` for companion allowlist) | Update Music Naming Templates and/or companion release-file allowlist (strictly rejects `.nfo`/artwork/executable extensions) |
| `POST` | `/api/v1/music/naming/preview` | `readonly` | Live dry-run preview across Single-Disc, Multi-Disc, Single-Disc Various Artists, and Multi-Disc Various Artists fixture examples |

*(Shared core domain-scoped routes automatically inherited from `FoundationalMediaModule` under `/api/v1/music/`: `quality-definitions`, `quality-profiles`, `custom-formats`, `release-profiles`, `import-settings`, `queue`, `history`, `blocklist`.)*
