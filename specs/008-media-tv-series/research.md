# Research & Architectural Decisions: TV Series Media Module (`008-media-tv-series`)

**Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

## R-01: Pluggable TV Metadata Providers (TMDB TV + TVDB v4) with Priority Failover & Cross-ID Deduplication

- **Decision**: Implement two built-in `MetadataProviderPlugin` classes in `src/media_harvester/media/tv/metadata_providers.py`, exposed strictly via `TvMediaModule.get_builtin_plugins()` (never imported or registered when `tv` is disabled — Principle III):
  1. `TmdbTvMetadataProviderPlugin` (`plugin_id="builtin.metadata.tmdb_tv"`): Config schema (`TmdbTvConfig`) with write-only `SecretStr` `api_key` / `read_access_token`, `language` (`en-US`), `cache_ttl_hours` (`24`), querying `/3/search/tv`, `/3/tv/{id}?append_to_response=external_ids`, and `/3/tv/{id}/season/{n}` (synthesizing sequential `absolute_episode_number` across regular seasons `>= 1` when TMDB omits explicit absolute numbers).
  2. `TvdbV4MetadataProviderPlugin` (`plugin_id="builtin.metadata.tvdb_v4"`): Config schema (`TvdbV4Config`) with write-only `SecretStr` `api_key`, optional `SecretStr` `pin`, `language` (`eng`), `cache_ttl_hours` (`24`), authenticating via `POST /v4/login` (caching bearer JWT in memory per instance) and querying `/v4/search?type=series`, `/v4/series/{id}/extended`, and `/v4/series/{id}/episodes/default` + `/v4/series/{id}/episodes/absolute` (merging native `absoluteNumber` directly).
- **Provider Resolution & Deduplication (Clarification Q1)**:
  - Resolve all enabled `category="metadata"`, `media_type="tv"` instances ordered by plugin `priority` (ascending); try the highest-priority enabled provider first under `PluginExecutionGuard` (never holding open SQLite write transactions across `PluginExecutionGuard.execute(...)`) and automatically fall back to the next enabled provider on outage/circuit-open.
  - Deduplicate tracked `Series` across any matching non-null `tvdb_id`, `tmdb_id`, or `imdb_id` so switching providers never creates duplicate shows.
  - Cache poster, banner, and fanart artwork strictly inside `<data_dir>/media_cover/tv/<sha256>.<ext>` served via `/api/v1/tv/artwork/{kind}/{series_id}` (Constitution Principle II).
- **Rationale**: Satisfies `FR-002`, Principle II, Principle III, and Principle V while supporting both TMDB and TVDB ecosystems cleanly.
- **Alternatives Considered**:
  - *Single hardcoded provider*: Rejected because TVDB v4 is preferred for anime/absolute numbering while many homelabs already hold a TMDB key from Feature `006`.

## R-02: TV Release Parser (Standard, Daily, Anime, Multi-Episode, Season & Full Series Packs)

- **Decision**: Implement `TvMediaParser(MediaParser)` in `src/media_harvester/media/tv/parser.py` handling all real-world television and anime release formats:
  - **Standard single & multi-episode**: `S01E05`, `S01E05E06`, `S01E05-E08`, `S01E05-08`, `1x05`, `1x05-06`, `Season 1 Episode 5`.
  - **Daily air-date**: `YYYY.MM.DD`, `YYYY-MM-DD`, `YYYY MM DD` (validated as real calendar dates, rejected as TV quality tokens).
  - **Anime absolute numbering**: `[SubGroup] Show Title - 042 [1080p][Dual-Audio]`, `[SubGroup] Show Title - 042-043`, `[SubGroup] Show Title - 102v2 (1080p)`, extracting fansub group, dual-audio/multi-sub/10-bit flags, and absolute episode range (`absolute_episode_numbers`), while also recognizing standard `SxxExx` anime releases (Clarification Q5).
  - **Season packs & complete series packs**: `Show.S02.1080p.BluRay`, `Show.Season.02.Complete`, `Show.S01-S05.Complete.1080p`, `Show.Complete.Series` → flagged with `is_season_pack=True` / `is_full_series_pack=True` and `season_numbers=[...]`.
  - **Video quality & traits**: Full TV quality ladder (`sdtv`, `dvd`, `webrip_480p`, `webdl_480p`, `hdtv_720p`, `webrip_720p`, `webdl_720p`, `bluray_720p`, `hdtv_1080p`, `webrip_1080p`, `webdl_1080p`, `bluray_1080p`, `remux_1080p`, `hdtv_2160p`, `webrip_2160p`, `webdl_2160p`, `bluray_2160p`, `remux_2160p`), video/audio codecs (`x264`/`x265`/`AV1`, `DDP5.1`/`Atmos`/`DTS-HD MA`/`FLAC`), HDR/Dolby Vision, `PROPER`/`REPACK`, `Dual Audio`, `SubGroup`, and `Release Group`.
  - **Scene Numbering Mapping integration**: Helper `apply_scene_mappings(parsed, mappings)` translates scene `(season, episode)` or `absolute_offset` into canonical `(season_number, episode_numbers)` prior to matching and import.
- **Rationale**: Targets `>= 97%` accuracy on a `>= 200`-item golden regression corpus (`SC-001`) while preserving all 7 pre-existing Feature `005` TV quality IDs (`sdtv`, `webdl_720p`, `bluray_720p`, `webdl_1080p`, `bluray_1080p`, `webdl_2160p`, `bluray_2160p`) in `core/decisions/defaults.py`.

## R-03: Season Pack Eligibility, Runtime-Scaled Size Bounds & Per-Episode Atomic Import

- **Decision**: Register `tv_service.import_completed_download` via the existing `ImportPipelineService.register_domain_importer("tv", ...)` hook (built in Feature `007`).
  - **Season Pack Size Scaling & Eligibility (`FR-007`)**:
    - When evaluating a season pack candidate for Season `N`, compute `effective_runtime_minutes = sum(ep.runtime_minutes or series.runtime_minutes or 45 for ep in season_episodes)` so `DecisionContext(duration_minutes=effective_runtime_minutes)` scales `mb_per_minute` quality bounds accurately across the entire season.
    - Compute season pack eligibility: count aired monitored episodes in Season `N` (excluding Season `0` Specials unless explicitly monitored); approve pack only when `missing_or_upgradeable_count / total_aired_monitored >= preferences.season_pack_min_eligibility_percent / 100.0` (default `75%`, configurable).
  - **Per-Episode Atomic Import & Partial-Pack Queueing (Clarification Q2)**:
    - Walk completed download directory read-only, classify files via `TvImportStrategy` (excluding samples, featurettes, extras, `.nfo`, and artwork clutter; optionally discovering companion subtitles `.srt`/`.ass`/`.sub`/`.idx` matching each episode video stem).
    - Parse each video file into target `(season_number, episode_numbers)` (applying `SceneNumberingMapping` + `series_type` rules: Daily matches `air_date_utc.date()`, Anime matches `absolute_episode_number` first then `(season, episode)` per Q5).
    - For each matched video file: check monitored state (honoring `preferences.import_unmonitored_in_season_pack`, default `False` for packs), probe video metadata strictly read-only via `TvVideoMediaInfoProber`, hardlink (torrent) or atomically move (usenet) into the formatted `Season XX/` path (with companion subtitles if enabled), update/create `EpisodeFile` + link all covered `Episode.episode_file_id` rows atomically, and write immutable `MediaHistoryEvent`.
    - **Reference-Counted Multi-Episode File Retention (Clarification Q3)**: When an Episode's `episode_file_id` moves from `old_file_id` to `new_file_id`, query whether any OTHER `Episode` still references `old_file_id`; ONLY move `old_file` to the recycle bin (and delete the `EpisodeFile` row) when `remaining_refs == 0`.
    - If any non-sample video files in the completed download remain unmatched (or fail validation), keep `TrackedDownload.status = "manual_import_required"` with warnings listing ONLY the remaining unmatched file(s), while all matched episodes remain cleanly imported!
- **Rationale**: Eliminates data loss on partial multi-episode upgrades (Principle VI), cleanly handles 10+ episode season packs (`SC-002`), and avoids blocking an entire season pack due to one stray extra video.

## R-04: TV Naming Templates & Multi-Episode Naming Styles

- **Decision**: Implement `format_episode_path(...)` in `src/media_harvester/media/tv/naming.py` wrapping `NamingTemplateEngine` with:
  - Separate configurable templates stored in `tv_preferences` (alongside core `NamingConfig`):
    - `standard_episode_format`: default `{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]`
    - `daily_episode_format`: default `{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]`
    - `anime_episode_format`: default `{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000} - {Episode Title} [{Quality Full}]`
    - `series_folder_format`: default `{Series Title} ({Series Year})`
    - `season_folder_format`: default `Season {Season:00}`
    - `specials_folder_format`: default `Specials`
    - `multi_episode_style`: `"extend"` | `"duplicate"` | `"repeat"` | `"scene"` | `"range"` (default `"extend"`)
  - Exact multi-episode formatting (`S01`, episodes `[1, 2, 3]`):
    - `extend`: `S01E01-02-03`
    - `duplicate`: `S01E01.S01E02.S01E03`
    - `repeat`: `S01E01E02E03`
    - `scene`: `S01E01-E02-E03`
    - `range`: `S01E01-E03`
  - Live dry-run preview endpoint `POST /api/v1/tv/preferences/naming-preview` returning formatted examples for Standard (single + multi-episode), Daily, Anime, Series Folder, Season Folder, and Specials Folder.
- **Rationale**: Full Sonarr naming parity (`FR-009`), zero eval, 100% preview-to-disk determinism.

## R-05: Monitoring Policies, Monitor New Seasons & Two-Step Read-Only Library Import Scanner

- **Decision**:
  - Implement all 8 Add-time Monitoring Policies (`all`, `future`, `missing`, `existing`, `first_season`, `latest_season`, `pilot_only`, `none`) in `src/media_harvester/media/tv/monitoring.py` + `monitor_new_seasons` (`"all"` | `"none"`) per Clarification Q4 (always defaulting newly discovered `Season 0` Specials to `monitored=False`).
  - Implement two-step read-only `TvLibraryScanner` in `src/media_harvester/media/tv/scanner.py`:
    - Step 1 (`POST /api/v1/tv/import-scan`): walks top-level series directories under a `TvRootFolder`, excludes samples/extras, discovers all video files (including `Season 00`/`Specials` and Anime absolute files), infers series title/year/type, proposes TVDB/TMDB matches, and returns episode file counts + probed video info without writing to DB or disk.
    - Step 2 (`POST /api/v1/tv/import-commit`): registers selected/overridden series, seasons, episodes, and `EpisodeFile` links leaving every file untouched on disk until Organize/Rename is explicitly invoked.
  - Periodic `tv.disk_sync` verifies every `EpisodeFile.absolute_path` exists read-only; vanished files delete the orphaned `EpisodeFile`, clear `Episode.episode_file_id`, and optionally set `Episode.monitored = False` when `tv_preferences.unmonitor_deleted_episodes` is `True`.
- **Rationale**: Strictly satisfies Constitution Principles II & VI and `US4`.

## R-06: Independent Alembic Branch & Domain Persistence Schema

- **Decision**: Place all TV SQLAlchemy 2.x async ORM models in `src/media_harvester/media/tv/db_models.py` and independent Alembic branch migration at `src/media_harvester/media/tv/migrations/tv_0001_initial.py` (`revision = "tv_0001_initial"`, `down_revision = None`, `branch_labels = ("tv",)`), exposed strictly via `TvMediaModule.get_migrations_path()`.
  - Tables (8): `tv_root_folders`, `tv_series`, `tv_seasons`, `tv_episodes`, `tv_episode_files`, `tv_scene_mappings`, `tv_metadata_cache`, `tv_preferences`.
  - Runs cleanly on both SQLite (WAL) and PostgreSQL 16+ with zero tables created when `tv` is disabled.

## R-07: Lazy-Loaded Cyan-Accented React/TypeScript TV Workspace

- **Decision**: Replace placeholder `frontend/src/workspaces/tv/index.tsx` with a full lazy-loaded cyan-accented (`#06b6d4`) TV workspace (`data-testid="workspace-tv"`) with isolated `frontend/src/workspaces/tv/api.ts` and modular sub-views:
  - `SeriesLibraryView.tsx` (Poster Grid, Table, Overview views + filters + atomic Bulk Edit & Bulk Delete)
  - `SeriesDetailView.tsx` (Collapsible Season panels with progress bars, Episode rows with air dates/quality/status/monitoring toggles/search triggers, Scene Numbering Mapping editor, Interactive Search, Organize/Rename preview & apply, Refresh Metadata, Safe Delete)
  - `AddSeriesView.tsx` (Search TVDB/TMDB, pick Series Type, Monitoring Policy, Monitor New Seasons, Season Folders, Quality Profile, Root Folder, Search on Add)
  - `CalendarView.tsx` (Month/Week/Agenda modes, monitored/premiere/finale filters, status colors, Copy `.ics` Feed URL)
  - `WantedView.tsx` (Missing Episodes & Cutoff Unmet tabs with Search Selected and Search All)
  - `LibraryImportView.tsx` (2-step read-only Library Import Scanner preview & commit)
  - `TvQueueView.tsx` (Scoped TV Queue/Activity + Manual Import for unmatched season-pack files)
  - `TvSettingsView.tsx` (Isolated TV Settings: Root Folders, Standard/Daily/Anime/Multi-Episode Naming Templates + live preview, Season Pack / Disk Sync / Companion Subtitle preferences, TV `5000` & Anime `5070` categories, Quality Definitions & Profiles, TVDB/TMDB Metadata Providers)
- **Rationale**: Keeps TV UI isolated in its own lazy Vite chunk (`dist/assets/tv-*.js`), zero bundle footprint when `tv` is disabled.

## R-08: Background Jobs, Health Checks & RBAC Enforcement

- **Decision**:
  - Hook `tv_service.process_rss_candidates(...)` into the existing per-enabled-domain `tv.rss_sync` task callback in `core/app.py`, and register 2 additional TV-only scheduled tasks strictly when `tv` is enabled: `tv.metadata_refresh` (every 24h) and `tv.disk_sync` (every 6h).
  - Register `TvHealthCheck` strictly when `tv` is enabled (accessible TV root folders, configured TVDB/TMDB provider readiness, optional `ffprobe` informational notice).
  - Use `require_calendar_access("tv")` for `/api/v1/tv/calendar.ics` (redacted `?apikey=` + session/header auth) and `require_media_access("tv", ...)` / `require_admin` consistently with Movies & Audiobooks.
