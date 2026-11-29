# Feature Specification: TV Series Media Module (Sonarr Parity)

**Feature Branch**: `008-media-tv-series`  
**Milestone**: M2 — Core Media Expansion & Notifications  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001`, `002`, `003`, `004`, `005`

---

## Overview

Deliver the dedicated **TV Series** module (`media_type="tv"`) with full hierarchical management of **Series -> Seasons -> Episodes**, dedicated TV UI and isolated TV settings, TVDB/TMDB metadata provider plugin, support for **Standard**, **Daily**, and **Anime** (absolute numbering) series types, season pack & multi-episode file handling, granular monitoring policies, and an upcoming episode air-date calendar—strictly focusing on file acquisition and clean folder/file organization without writing downstream metadata sidecars.

---

## User Scenarios & Testing

### User Story 1 — Add, Monitor & Manage Series/Season/Episode Hierarchy (Priority: P1)
As a Homelab Curator, I want to add TV series with tailored monitoring rules (All, Future, Missing, Existing, First Season, Latest Season, Pilot Only, None), toggle monitoring at the series, season, or individual episode level, and see clear per-season completion progress bars in the dedicated TV UI.

**Independent Test**: Boot in `tv`-only (or combined) mode, search and add a multi-season TV series via mocked TVDB/TMDB metadata plugin with `monitor="future"`, verify historical episodes are unmonitored while upcoming episodes are monitored, and toggle monitoring on Season 2 individually.

**Acceptance Scenarios**:
1. **Given** a user adds a TV series selecting `series_type="standard"`, `season_folder=true`, `quality_profile`, `root_folder`, and `monitoring_policy="missing"`, **Then** Media Harvester creates the Series, all Seasons, and all Episodes, setting `monitored` flags strictly per the chosen policy.
2. **Given** a Series Detail page, **When** opened, **Then** seasons appear as collapsible panels showing episode numbers, titles, air dates, quality badges, status icons, and per-episode/per-season automatic and interactive search triggers.

---

### User Story 2 — Standard, Daily & Anime Numbering + Season Packs & Multi-Episode Files (Priority: P1)
As a User tracking diverse shows (network dramas, late-night daily shows, and anime), I want Media Harvester to accurately parse and match `S01E05`, `2026-11-15` daily dates, anime absolute episode numbers (`042` / `[SubGroup] Show - 42 [1080p]`), multi-episode files (`S01E01E02`), and full season packs (`S02 COMPLETE`).

**Independent Test**: Run golden-corpus parsing + decision + import tests covering (a) single standard episode, (b) multi-episode file `S01E01-E02`, (c) full season pack importing 10 episodes into Season 2 folder, (d) daily show by air date, and (e) anime by absolute episode number.

**Acceptance Scenarios**:
1. **Given** a full Season 2 pack release is found and every episode in Season 2 is monitored and missing (or eligible for upgrade), **When** Decision Engine evaluates the season pack, **Then** it approves the season pack and, upon completion, imports and maps each individual episode file to its corresponding `Episode` record.
2. **Given** a multi-episode file `Show.S01E01E02.1080p.mkv` is imported, **When** mapped, **Then** both Episode 1 and Episode 2 link to the single `EpisodeFile` record and format cleanly using the multi-episode naming style setting (`Extend`, `Duplicate`, `Repeat`, `Scene`, `Range`).
3. **Given** an Anime series (`series_type="anime"`), **When** searching indexers and parsing releases, **Then** absolute episode numbering and anime release group/dual-audio custom formats are used cleanly.

---

### User Story 3 — Dedicated TV Calendar, Wanted Views & Isolated TV Settings (Priority: P2)
As a User, I want a TV Air-Date Calendar showing upcoming and recently aired episodes (with iCal export), Wanted views (Missing Episodes & Cutoff Unmet), and completely isolated TV settings (TV root folders, TV naming templates per series type, TV quality profiles, TV download client categories, TV indexer categories).

**Independent Test**: Populate ongoing series with episodes airing across a 30-day window; verify Calendar filters (monitored only, premieres, finales), iCal output, and verify TV settings never overwrite Movies or Audiobooks settings.

**Acceptance Scenarios**:
1. **Given** episodes airing this week, **When** the user opens the TV Calendar, **Then** episodes display show title, `SxxExx`, episode title, air time, and status (Unaired, Downloading, Downloaded, Missing/Overdue).
2. **Given** TV Naming Settings, **When** configured, **Then** separate filename templates exist for Standard Episodes, Daily Episodes, and Anime Episodes, alongside Series Folder and Season Folder formats.

---

### User Story 4 — Existing TV Library Import & Episode Disk Scanning (Priority: P2)
As an Operator with an existing `/media/tv` library, I want to scan existing series folders, match series and existing episode files automatically, probe MediaInfo read-only, and track missing/upgradeable episodes without altering existing filenames or writing `.nfo` sidecars.

**Independent Test**: Run Library Import against a fixture tree with 3 series (Standard + Anime + Season 00 Specials), verify accurate episode mapping and zero file mutation during scan.

**Acceptance Scenarios**:
1. **Given** an existing TV root folder containing `Series Name/Season 01/Show - S01E01.mkv`, **When** Library Scan runs, **Then** episodes are linked to their `EpisodeFile` records with probed resolution/codecs and missing gaps are accurately reflected.

---

## Edge Cases

- **Season 00 (Specials)**: Supported cleanly; excluded from normal season pack completeness checks unless explicitly monitored.
- **Scene vs. TVDB numbering discrepancies**: Support optional per-series numbering offset / scene-exception mappings so shows with split seasons or pilot numbering mismatches still match reliably.
- **Unmonitored episodes inside a grabbed season pack**: Configurable policy (`import_unmonitored_in_season_pack` vs skip) and safeguard against grabbing a season pack when the user already owns most episodes at/above cutoff.
- **Episode file deletion / disk disappearance**: Periodic disk refresh detects missing files and optionally unmonitors deleted episodes (`unmonitor_deleted_episodes` setting).

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST implement `TvMediaModule` (`media_type="tv"`) mounted under `/api/v1/tv/*` and UI workspace `/tv/*`, completely dormant when `tv` is not enabled.
- **FR-002**: System MUST ship a built-in **TV Metadata Provider** plugin (TMDB TV and/or TVDB v4) supporting series search, seasons/episodes refresh, air dates (UTC with timezone display), network, runtime, status (`continuing`, `ended`, `upcoming`), and absolute episode numbers.
- **FR-003**: System MUST ship a **TV Release Parser** handling Standard (`SxxExx`, `1x02`), Daily (`YYYY-MM-DD`), Anime (absolute numbers + subgroup), multi-episode ranges, season packs, full series packs, quality/source/codec, and release group.
- **FR-004**: System MUST support Series-level, Season-level, and Episode-level automatic search, interactive search, and monitoring toggles.
- **FR-005**: System MUST support Season Pack evaluation (calculating aggregate eligibility & size bounds across season episodes) and multi-file season pack import mapping.
- **FR-006**: System MUST provide dedicated TV Naming Templates for Standard, Daily, and Anime episode formats, Season folder format, Series folder format, and Multi-Episode naming style, and MUST NOT write `.nfo` or artwork sidecar files into library folders.
- **FR-007**: System MUST provide a dedicated TV UI: Series Library, Series Detail (collapsible seasons/episodes), Add Series, TV Calendar (+ iCal), Wanted (Missing & Cutoff Unmet), TV Queue, TV History, TV Blocklist, and isolated TV Settings.

### Key Entities
- **Series**: `id`, `tvdb_id`, `tmdb_id`, `imdb_id`, `title`, `year`, `series_type` (`standard` | `daily` | `anime`), `status`, `network`, `runtime_minutes`, `monitored`, `season_folder`, `quality_profile_id`, `root_folder_id`, `folder_path`, `tags`.
- **Season**: `id`, `series_id`, `season_number`, `monitored`.
- **Episode**: `id`, `series_id`, `season_id`, `season_number`, `episode_number`, `absolute_episode_number`, `title`, `air_date_utc`, `monitored`, `episode_file_id`.
- **EpisodeFile**: `id`, `series_id`, `season_number`, `relative_path`, `size_bytes`, `quality`, `release_group`, `media_info_json`, `imported_at`.

---

## Success Criteria

- **SC-001**: TV Release Parser achieves >= 97% accuracy on a 200+ item golden corpus covering Standard, Daily, Anime, Multi-Episode, and Season Pack releases.
- **SC-002**: Season pack import correctly maps and hardlinks/moves all 10 episodes of a fixture season into `Season 02/` and marks all 10 `Episode` rows `Downloaded` in a single atomic import job.
- **SC-003**: Running a dedicated `HARVESTER_ENABLED_MEDIA_TYPES=tv` instance operates completely independently with zero routes/jobs from other media types.

---

## Out of Scope
- External subtitle scraping (Bazarr-style workflow — optional future plugin).
- Writing `.nfo`/artwork sidecars into media library folders (owned by downstream media servers).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Metadata Provider**: Provide both TMDB TV and TVDB v4 as pluggable `MetadataProviderPlugin` implementations so users can choose their preferred source.
- **Season Pack Size Scoring**: Compute effective size bounds by multiplying episode runtime × number of episodes in the season (falling back to average runtime when an episode lacks runtime).
- **Many-to-One Episode -> EpisodeFile**: Model `Episode.episode_file_id` as nullable FK to `EpisodeFile` so multi-episode files cleanly point multiple episodes to one physical file without duplicating file rows.
