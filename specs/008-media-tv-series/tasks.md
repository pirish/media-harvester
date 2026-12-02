---
description: "Dependency-ordered implementation tasks for Feature 008 — TV Series Media Module"
---

# Tasks: TV Series Media Module (`008-media-tv-series`)

**Input**: Design documents from `/specs/008-media-tv-series/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/openapi-tv.yaml](contracts/openapi-tv.yaml), [contracts/tv-providers-and-hooks.md](contracts/tv-providers-and-hooks.md), [quickstart.md](quickstart.md)

**Tests**: Required by Constitution Principle VII (golden-corpus TV release parser tests with `>= 200` releases at `>= 97%` accuracy, naming & monitoring unit tests, mocked-HTTP TMDB TV + TVDB v4 plugin contract tests, OpenAPI 3.1 contract tests, end-to-end vertical-slice integration tests covering all 5 core acquisition flows + scanner + calendar + bulk + RBAC, isolation & optional PostgreSQL multi-branch migration tests, and frontend Vitest workspace tests).

**Organization**: Tasks are grouped by User Story (`US1`–`US4`) in priority order so each slice can be built and verified independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Maps task to its user story (`[US1]`, `[US2]`, `[US3]`, `[US4]`); omitted in Setup, Foundational, and Polish phases
- Exact repository file paths are included in every task description

---

## Phase 1: Setup (Shared Project & Domain Package Initialization)

**Purpose**: Prepare the isolated TV Series backend package and migrations layout (zero new external Python or JS runtime dependencies required).

- [X] T001 Create TV Series Alembic migrations directory (`src/media_harvester/media/tv/migrations/`) and verify existing package entrypoint `src/media_harvester/media/tv/__init__.py`
- [X] T002 [P] Create frontend TV workspace test directory (`frontend/src/workspaces/tv/__tests__/`) and verify lazy-route wiring in `frontend/src/App.tsx`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Starter TV quality tiers/profiles, isolated TV SQLAlchemy 2.x schema, independent Alembic branch, Pydantic v2 DTOs, and pure TV naming & monitoring policy helpers that all TV user stories depend on.

**⚠️ CRITICAL**: No user story work can begin until Phase 2 is complete.

- [X] T003 [P] Expand TV starter Quality Definitions to 18 `mb_per_minute` tiers (preserving all 7 existing Feature `005` IDs: `sdtv`, `webdl_720p`, `bluray_720p`, `webdl_1080p`, `bluray_1080p`, `webdl_2160p`, `bluray_2160p`), add 5 starter TV Quality Profiles (`HD-1080p` default, `HD-720p/1080p`, `Ultra-HD`, `SD`, `Any`), and align TV default Naming Config in `src/media_harvester/core/decisions/defaults.py`
- [X] T004 [P] Create SQLAlchemy 2.x async ORM models (`TvRootFolder`, `TvSeries`, `TvSeason`, `TvEpisodeFile`, `TvEpisode`, `TvSceneMapping`, `TvMetadataCache`, `TvPreferences`) in `src/media_harvester/media/tv/db_models.py`
- [X] T005 Create independent Alembic branch migration (`revision="tv_0001_initial"`, `down_revision=None`, `branch_labels=("tv",)`) for all 8 TV tables (SQLite + PostgreSQL 16+ compatible) in `src/media_harvester/media/tv/migrations/tv_0001_initial.py` (depends on T004)
- [X] T006 [P] Define Pydantic v2 request/response DTOs matching `contracts/openapi-tv.yaml` in `src/media_harvester/media/tv/schemas.py`
- [X] T007 [P] Implement TV naming formatter (Standard, Daily, and Anime episode templates, Series/Season/Specials folder templates, all 5 Multi-Episode styles `extend`/`duplicate`/`repeat`/`scene`/`range`, illegal-character sanitization, and live dry-run preview) in `src/media_harvester/media/tv/naming.py`
- [X] T008 [P] Implement TV monitoring policy engine (all 8 Add-time policies `all`/`future`/`missing`/`existing`/`first_season`/`latest_season`/`pilot_only`/`none`, per-series `monitor_new_seasons` default derivation per Clarification Q4, and Season `0` Specials always-unmonitored invariant) in `src/media_harvester/media/tv/monitoring.py`

**Checkpoint**: TV starter quality tiers/profiles, independent `tv_0001_initial` Alembic branch, 8 ORM models, Pydantic v2 DTOs, and pure naming/monitoring engines are ready; User Stories 1–4 can now proceed.

---

## Phase 3: User Story 1 — Search Metadata, Add & Monitor Series, Seasons & Episodes Hierarchy (Priority: P1) 🎯 MVP

**Goal**: Deliver pluggable `TmdbTvMetadataProviderPlugin` and `TvdbV4MetadataProviderPlugin` with priority failover & cross-ID deduplication, the three-level Series → Season (including Season `0` Specials) → Episode hierarchy with all 8 Monitoring Policies + `monitor_new_seasons`, granular monitoring toggles, Scene Numbering Mappings, internal artwork caching under `<data_dir>/media_cover/tv/`, conditional `TvMediaModule` wiring, and the cyan-accented (`#06b6d4`) TV workspace shell + Add Series & Series Detail views.

**Independent Test**: Boot in `HARVESTER_ENABLED_MEDIA_TYPES=tv`, search and add a multi-season TV series via mocked TMDB TV / TVDB v4 providers using the `Future` monitoring policy, verify historical episodes are unmonitored while upcoming episodes are monitored and Season `0` Specials are unmonitored, verify cross-ID deduplication when re-adding via the alternate provider, inspect collapsible season panels with completion progress bars in Series Detail, toggle monitoring on Season 2 and an individual episode independently, and verify cached artwork lives strictly under `<data_dir>/media_cover/tv/` with zero files written into the user's TV library folder.

### Tests for User Story 1

- [X] T009 [P] [US1] Write mocked-HTTP contract tests for `TmdbTvMetadataProviderPlugin` (`builtin.metadata.tmdb_tv`) and `TvdbV4MetadataProviderPlugin` (`builtin.metadata.tvdb_v4`) covering auth/JWT caching, search, full series+seasons+episodes normalization, absolute episode numbers, cross-IDs, priority failover, rate-limit/timeout fault isolation, and write-only secret redaction in `tests/contract/test_tv_metadata_providers_contract.py`
- [X] T010 [P] [US1] Write unit tests for TV naming templates (Standard, Daily, Anime, all 5 Multi-Episode styles `extend`/`duplicate`/`repeat`/`scene`/`range`, Series/Season/Specials folder formatting, sanitization) and monitoring policies (all 8 Add-time policies, `monitor_new_seasons` defaults, Season `0` Specials guard) in `tests/unit/test_tv_naming_and_monitoring.py`

### Implementation for User Story 1

- [X] T011 [P] [US1] Implement `TmdbTvConfig` / `TmdbTvMetadataProviderPlugin` (`builtin.metadata.tmdb_tv`) and `TvdbV4Config` / `TvdbV4MetadataProviderPlugin` (`builtin.metadata.tvdb_v4`) with write-only `SecretStr` credentials, TVDB v4 JWT login caching, and canonical series/seasons/episodes/external-IDs normalization in `src/media_harvester/media/tv/metadata_providers.py`
- [X] T012 [US1] Implement core `TvService` methods for priority-ordered metadata lookup with automatic failover, Series/Season/Episode CRUD with cross-ID deduplication (`tvdb_id`/`tmdb_id`/`imdb_id`), all 8 Add-time Monitoring Policies + `monitor_new_seasons`, granular Series/Season/Episode monitoring toggles, Scene Numbering Mapping CRUD, Refresh Metadata (honoring `monitor_new_seasons` while keeping newly discovered Season `0` Specials unmonitored), safe Delete (opt-in disk delete respecting TV recycle bin), and internal poster/banner/fanart caching under `<data_dir>/media_cover/tv/` (never holding open SQLite write transactions across `PluginExecutionGuard.execute(...)`) in `src/media_harvester/media/tv/service.py` (depends on T004, T006, T007, T008, T011)
- [X] T013 [US1] Implement US1 FastAPI endpoints (`/lookup`, `/series`, `/series/{series_id}`, `/series/{series_id}/refresh`, `/series/{series_id}/seasons/{season_number}/monitor`, `/episodes/{episode_id}/monitor`, `/series/{series_id}/scene-mappings`, `/series/{series_id}/scene-mappings/{mapping_id}`, `/artwork/{kind}/{series_id}`) with RBAC enforcement in `src/media_harvester/media/tv/router.py` (depends on T012)
- [X] T014 [US1] Replace scaffold with full `TvMediaModule` (exposing `get_migrations_path`, `get_builtin_plugins`, and `build_router` stripping generic scaffold `POST /manual-import`) in `src/media_harvester/media/tv/module.py` and wire conditional `TvService` startup in `src/media_harvester/core/app.py` (depends on T005, T011, T013)
- [X] T015 [P] [US1] Implement isolated TV API client helpers and TypeScript DTOs for `/api/v1/tv/*` in `frontend/src/workspaces/tv/api.ts`
- [X] T016 [P] [US1] Replace placeholder with cyan-accented (`#06b6d4`) lazy-loaded `TvWorkspace` shell and navigation router (Library, Add Series, Calendar, Wanted, Import Scanner, Activity/Queue/History/Blocklist, Settings; `data-testid="workspace-tv"`, with defensive `Array.isArray(...)` guards) in `frontend/src/workspaces/tv/index.tsx` (depends on T015)
- [X] T017 [P] [US1] Implement `AddSeriesView` (TVDB/TMDB search, poster/year/network/status/season-count preview, already-tracked badge, Series Type, Monitoring Policy, Monitor New Seasons, Season Folders, Quality Profile, Root Folder, Search on Add) in `frontend/src/workspaces/tv/AddSeriesView.tsx` (depends on T015)
- [X] T018 [P] [US1] Implement `SeriesDetailView` core view (cached artwork, collapsible Season panels with completion progress bars, Episode rows with local timezone air dates/quality/status/monitoring toggles, Scene Numbering Mapping editor, Series History tab, Refresh Metadata, Edit, safe Delete) in `frontend/src/workspaces/tv/SeriesDetailView.tsx` (depends on T015)

**Checkpoint**: User Story 1 is independently functional and testable (TMDB TV + TVDB v4 priority failover, cross-ID dedup, Series→Season→Episode CRUD, all 8 monitoring policies + `monitor_new_seasons`, Scene Mappings, internal artwork proxy, and dedicated cyan UI shell).

---

## Phase 4: User Story 2 — Standard, Daily & Anime Release Acquisition, Season Packs & Multi-Episode Files (Priority: P1)

**Goal**: Deliver the TV Release Parser (`>= 97%` accuracy on `>= 200` real-world releases), self-contained strictly read-only `TvVideoMediaInfoProber`, `TvImportStrategy` (video + optional companion subtitles, zero sidecars/samples), Series/Season/Episode automatic/RSS/interactive search & grab delegation (split TV `5000` & Anime `5070` categories, `harvester-tv`), runtime-scaled Season Pack evaluation & configurable eligibility gating (`75%` default), per-episode atomic Season Pack import with partial-pack `Manual Import Required`, reference-counted multi-episode `EpisodeFile` retention on partial upgrades, Daily air-date matching, Anime dual numbering (absolute first + `SxxExx` with Scene Mappings), and failed-download fallback search.

**Independent Test**: Run end-to-end tests in `tv`-only mode covering all five core acquisition flows: (a) single standard episode (`S01E05`), (b) multi-episode file (`S01E01E02`) linking both Episode 1 and Episode 2 to one `EpisodeFile` formatted with the configured multi-episode style + partial single-episode upgrade (`S01E01`) keeping the shared file intact on disk until Episode 2 also upgrades, (c) full 10-episode Season 2 pack atomic import (plus a partial pack with 1 stray unmatched video leaving only that unmatched video in Queue as `Manual Import Required` and resolving via Manual Import), (d) Daily episode matched by air date (`2026-11-15`), and (e) Anime episode matched by absolute number (`042`) and `SxxExx` with Scene Mapping + Anime category `5070` + subgroup/dual-audio Custom Format scoring — verifying zero `.nfo`/artwork sidecars written into library folders.

### Tests for User Story 2

- [X] T019 [P] [US2] Create golden regression fixture corpus with `>= 200` real-world TV and Anime release names (Standard `SxxExx`/`1x02`, Multi-Episode `S01E01E02`/`S01E01-E03`, Daily `YYYY-MM-DD`, Anime `[SubGroup]` + absolute numbers + `v2` + `Dual-Audio` + `SxxExx`, Season Packs, Full Series Packs, 4K HDR/Dolby Vision, `PROPER`/`REPACK`, all 18 TV quality tiers) in `tests/fixtures/tv_parser_corpus.json`
- [X] T020 [P] [US2] Write unit tests for `TvMediaParser` (`>= 97%` golden corpus accuracy across `>= 200` items, `apply_scene_mappings` translation, and Custom Format field extraction) in `tests/unit/test_tv_parser.py`

### Implementation for User Story 2

- [X] T021 [P] [US2] Implement `TvMediaParser(MediaParser)` and `apply_scene_mappings(...)` (Standard, Multi-Episode, Daily, Anime dual numbering, Season/Full Series Packs, all 18 TV quality tiers, video/audio codecs, HDR/DV, `PROPER`/`REPACK`, subgroup, dual-audio, release group) in `src/media_harvester/media/tv/parser.py`
- [X] T022 [P] [US2] Implement self-contained strictly read-only `TvVideoMediaInfoProber` (optional host `ffprobe` via `asyncio.create_subprocess_exec`, zero Python imports from `media.movies`, graceful fallback when `ffprobe` is absent) in `src/media_harvester/media/tv/mediainfo.py`
- [X] T023 [P] [US2] Implement `TvImportStrategy(ImportStrategy)` (video-only + optional companion `.srt`/`.ass`/`.sub`/`.idx` subtitle classification, automatic sample/featurette/extra/`.nfo`/artwork exclusion) in `src/media_harvester/media/tv/strategy.py` (depends on T021)
- [X] T024 [US2] Wire `TvMediaParser` and `TvImportStrategy` into `TvMediaModule` (`get_media_parser`, `get_import_strategy`) in `src/media_harvester/media/tv/module.py` (depends on T021, T023)
- [X] T025 [US2] Extend `TvService` with Series/Season/Episode Automatic Search, RSS Sync candidate evaluation, Interactive Search (split TV `5000` & Anime `5070` indexer categories, Anime dual absolute + `SxxExx` matching with `SceneNumberingMapping`, runtime-scaled Season Pack `mb_per_minute` size bounds & configurable `75%` eligibility check), Grab delegation (`harvester-tv`), failed-download fallback search, per-episode atomic completed-download importer (honoring `import_unmonitored_in_season_pack`, keeping remaining unmatched non-sample videos as `Manual Import Required`, reference-counted multi-episode `EpisodeFile` retention on partial upgrades, companion subtitle import), Manual Import, and Episode File deletion in `src/media_harvester/media/tv/service.py` (depends on T012, T021, T022, T023)
- [X] T026 [US2] Register `import_service.register_domain_importer("tv", tv_service.import_completed_download)`, hook `tv_service.process_rss_candidates(...)` into `tv.rss_sync`, and wire failed-download fallback listener in `src/media_harvester/core/app.py`; add US2 endpoints (`/series/{series_id}/search`, `/series/{series_id}/interactive-search`, `/series/{series_id}/grab`, `/episode-files/{episode_file_id}`, `/manual-import`) in `src/media_harvester/media/tv/router.py` (depends on T025)
- [X] T027 [P] [US2] Add Interactive Search panel (Series/Season/Episode scope, quality/season-pack/multi-ep/subgroup/CF score badges, Grab/Force Grab) and Season/Episode search triggers to `frontend/src/workspaces/tv/SeriesDetailView.tsx` (depends on T018)
- [X] T028 [P] [US2] Implement `TvQueueView` (scoped TV Queue/Activity via shared `DownloadActivityPanel`, TV History & TV Blocklist views, and Manual Import dialog for unmatched season-pack episode files) in `frontend/src/workspaces/tv/TvQueueView.tsx` (depends on T015)
- [X] T029 [US2] Write end-to-end integration tests covering all 5 core US2 flows (single Standard `S01E05`, Multi-Episode `S01E01E02` + reference-counted partial upgrade retaining shared file until zero refs, 10-episode Season 2 Pack atomic import + partial-pack `Manual Import Required` & Manual Import resolution, Daily air-date import, Anime absolute + `SxxExx` + Scene Mapping + Anime category `5070` + subgroup/dual-audio CF scoring, failed-download fallback, companion subtitles, and zero sidecar files) in `tests/integration/test_tv_vertical_slice.py` (depends on T026)

**Checkpoint**: Full Add → Search → Evaluate → Grab → Download Track → Atomic Episode/Multi-Episode/Season-Pack Import vertical slice passes end-to-end across Standard, Daily, and Anime series.

---

## Phase 5: User Story 3 — Dedicated TV Calendar, Wanted Views, Bulk Management & Isolated TV Settings (Priority: P2)

**Goal**: Deliver the TV Air-Date Calendar (Month/Week/Agenda + premiere/finale/monitored filters + read-only RFC 5545 `.ics` feed with redacted `?apikey=` auth), Wanted Missing & Cutoff Unmet views with rate-limit-aware batch search, Series Library (Poster Grid, Table, Overview views + filters + atomic Bulk Edit & Bulk Delete), and completely isolated TV Settings (multiple TV Root Folders with free space, Standard/Daily/Anime/Folder/Multi-Episode naming templates + live preview, Season Pack / Disk Sync / Companion Subtitle settings, TV `5000` & Anime `5070` categories, TV Quality Definitions & Profiles, TVDB v4 / TMDB TV Metadata Providers).

**Independent Test**: Populate ongoing series with episodes airing across a 30-day window (premiere, regular, finale); verify TV Calendar filters and `.ics` feed export (`?apikey=` redacted in logs), verify Wanted Missing & Cutoff Unmet batch search, verify atomic Bulk Edit across up to 100 series in `< 2s` (moving files only on explicit opt-in), and verify editing TV naming templates, categories, quality profiles, and root folders produces zero changes in Movies or Audiobooks settings.

### Implementation for User Story 3

- [X] T030 [P] [US3] Implement TV episode calendar query (date range, monitored/premiere/finale filters, `unaired`/`downloading`/`downloaded`/`missing` status computation) and RFC 5545 `.ics` serializer in `src/media_harvester/media/tv/calendar.py`
- [X] T031 [US3] Extend `TvService` with Wanted (Missing & Cutoff Unmet queries + rate-limit-aware batch search), atomic Bulk Edit (Quality Profile, Root Folder with opt-in disk move, Monitoring, Monitor New Seasons, Season Folders, Series Type, Tags) & Bulk Delete, TV Root Folders CRUD (accessibility, live free space, in-use delete guard, default fallback), isolated `TvPreferences` CRUD, and live multi-series-type Naming Preview in `src/media_harvester/media/tv/service.py` (depends on T025, T030)
- [X] T032 [US3] Add US3 endpoints (`/calendar`, `/calendar.ics` via `require_calendar_access("tv")`, `/wanted/missing`, `/wanted/cutoff-unmet`, `/wanted/search`, `/series/bulk-edit`, `/series/bulk-delete`, `/root-folders`, `/root-folders/{root_folder_id}`, `/preferences`, `/preferences/naming-preview`) with RBAC in `src/media_harvester/media/tv/router.py` (depends on T031)
- [X] T033 [P] [US3] Implement `SeriesLibraryView` (Poster Grid, Table, Overview views, filters by status/monitored/series_type/network/profile/root_folder/tag, sorting, and atomic Bulk Edit & Bulk Delete controls) in `frontend/src/workspaces/tv/SeriesLibraryView.tsx` (depends on T015)
- [X] T034 [P] [US3] Implement `CalendarView` (Month/Week/Agenda modes, monitored/premiere/finale filters, status color coding, Copy `.ics` Feed URL helper) in `frontend/src/workspaces/tv/CalendarView.tsx` (depends on T015)
- [X] T035 [P] [US3] Implement `WantedView` (Missing Episodes & Cutoff Unmet tabs with Search Selected and Search All triggers) in `frontend/src/workspaces/tv/WantedView.tsx` (depends on T015)
- [X] T036 [P] [US3] Implement isolated `TvSettingsView` (TV Root Folders, Standard/Daily/Anime/Folder/Multi-Episode Naming Templates + live dry-run preview, Season Pack / Disk Sync / Companion Subtitle settings, TV `5000` & Anime `5070` indexer categories, TV Quality Definitions & Profiles, TVDB v4 & TMDB TV Metadata Providers) in `frontend/src/workspaces/tv/TvSettingsView.tsx` (depends on T015)
- [X] T037 [US3] Add Calendar (filters + `.ics` `?apikey=` auth), Wanted batch search, atomic Bulk Edit (including 100-series `< 2s` assertion) & Bulk Delete, Root Folders, Preferences, Naming Preview, and RBAC integration tests to `tests/integration/test_tv_vertical_slice.py` (depends on T032)

**Checkpoint**: TV Calendar (`.ics`), Wanted batch search, Series Library views with atomic Bulk Edit/Delete, and isolated TV Settings work cleanly end-to-end.

---

## Phase 6: User Story 4 — Two-Step Read-Only Existing TV Library Import Scanner, Organize/Rename & Periodic Disk Sync (Priority: P2)

**Goal**: Deliver the two-step read-only Library Import Scanner (Standard, Daily, Anime, and `Season 00` Specials), Series/Season Organize & Rename preview & apply, periodic `tv.metadata_refresh` and `tv.disk_sync` background jobs (honoring `unmonitor_deleted_episodes`), and `TvHealthCheck`.

**Independent Test**: Run the Library Import Scanner against a fixture TV root folder containing three existing series (a multi-season Standard show, an Anime show with absolute numbering, and a show with `Season 00`/`Specials`); verify read-only preview grouping, zero disk mutations during scan and commit, accurate `EpisodeFile` linking with read-only probed video info, explicit Organize/Rename preview & apply (zero `.nfo`/artwork sidecars), and `tv.disk_sync` unmonitoring behavior when an episode file is deleted externally from disk.

### Implementation for User Story 4

- [X] T038 [P] [US4] Implement two-step read-only `TvLibraryScanner` (discover Standard, Daily, Anime, and `Season 00`/`Specials` directories, exclude samples/extras, infer series title/year/type, propose TVDB/TMDB matches, count episode files & probe video technical info read-only without mutating disk or DB) in `src/media_harvester/media/tv/scanner.py` (depends on T021, T022)
- [X] T039 [P] [US4] Implement `TvHealthCheck` (accessible TV root folders, TVDB/TMDB metadata provider readiness/degradation warning, optional `ffprobe` informational notice) in `src/media_harvester/media/tv/health.py`
- [X] T040 [US4] Extend `TvService` with 2-step Library Import Scan & Commit (leaving disk files untouched), Series/Season Organize & Rename preview & apply (zero `.nfo`/artwork sidecars), and scheduled `run_metadata_refresh` + `run_disk_sync` (detect missing episode files on disk, delete orphaned `EpisodeFile` rows, clear `Episode.episode_file_id`, and honor `tv_preferences.unmonitor_deleted_episodes`) in `src/media_harvester/media/tv/service.py` (depends on T031, T038)
- [X] T041 [US4] Add US4 endpoints (`/import-scan`, `/import-commit`, `/series/{series_id}/rename-preview`, `/series/{series_id}/rename`) in `src/media_harvester/media/tv/router.py` and conditionally register `tv.metadata_refresh`, `tv.disk_sync`, and `TvHealthCheck` in `src/media_harvester/core/app.py` (depends on T039, T040)
- [X] T042 [P] [US4] Implement `LibraryImportView` (2-step read-only scan preview, match overrides, batch defaults, Confirm Import Selected) in `frontend/src/workspaces/tv/LibraryImportView.tsx` and wire Organize/Rename preview & apply modal into `frontend/src/workspaces/tv/SeriesDetailView.tsx` (depends on T015, T018)
- [X] T043 [US4] Add Library Import Scanner (Standard + Anime + Season 00 Specials, zero disk mutations), Organize/Rename preview & apply, periodic `tv.disk_sync` (`unmonitor_deleted_episodes` off vs. on), `tv.metadata_refresh` (`monitor_new_seasons`), and `TvHealthCheck` integration tests to `tests/integration/test_tv_vertical_slice.py` (depends on T041)

**Checkpoint**: All 4 user stories (Metadata/Hierarchy, Acquisition/Season-Packs/Multi-Episode/Daily/Anime, Calendar/Wanted/Bulk/Settings, and Scanner/Rename/Disk-Sync) are complete and independently tested.

---

## Phase 7: Polish, Isolation, Contracts & Full Verification

**Purpose**: Verify OpenAPI 3.1 contract parity, strict composable isolation across `tv`-only / `movies`-only / `movies,audiobooks,tv` topologies, frontend Vitest coverage, isolated Vite bundle chunking, and live smoke validation.

- [X] T044 [P] Write OpenAPI 3.1 contract parity tests verifying every `/api/v1/tv/*` endpoint, schema, and RBAC matrix against `specs/008-media-tv-series/contracts/openapi-tv.yaml` in `tests/contract/test_tv_openapi_contract.py`
- [X] T045 [P] Write isolation & multi-branch migration tests (dedicated `tv`-only, disabled-`tv` `movies`-only zero footprint across routes/plugins/jobs/seeds/tables, combined `movies,audiobooks,tv` settings/data isolation, zero `media.movies`/`media.audiobooks` imports inside `media.tv`, plus optional `@pytest.mark.postgres` multi-branch upgrade test) in `tests/integration/test_tv_isolation.py`
- [X] T046 [P] Write frontend Vitest + Testing Library tests covering cyan `TvWorkspace` rendering, navigation across all 8 views, Add Series / Series Detail / Calendar / Wanted / Library Import / Queue / Settings interactions, and isolation in `frontend/src/workspaces/tv/__tests__/TvWorkspace.test.tsx`
- [X] T047 Run full verification gates (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` verifying isolated `dist/assets/tv-*.js`) and execute live smoke validation per `specs/008-media-tv-series/quickstart.md` Scenarios A, B, and C

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: No dependencies — starts immediately (`T001`–`T002`)
- **Phase 2 (Foundational)**: Depends on Phase 1 — **BLOCKS** all user stories (`T003`–`T008`)
- **Phase 3 (`US1` — P1 🎯 MVP)**: Depends on Phase 2 (`T009`–`T018`)
- **Phase 4 (`US2` — P1)**: Depends on Phase 2 + core `TvService` / `TvMediaModule` from US1 (`T019`–`T029`)
- **Phase 5 (`US3` — P2)**: Depends on Phase 2 + US1/US2 `TvService` & `router.py` (`T030`–`T037`)
- **Phase 6 (`US4` — P2)**: Depends on Phase 2 + US2 parser/prober (`T021`, `T022`) & US3 `TvService` (`T038`–`T043`)
- **Phase 7 (Polish & Isolation)**: Depends on Phases 3–6 (`T044`–`T047`)

### Parallel Opportunities

- **Phase 2**: `T003`, `T004`, `T006`, `T007`, `T008` all target distinct files and can run concurrently (`T005` follows `T004`).
- **Phase 3 (`US1`)**: `T009`, `T010`, `T011`, and `T015` can run concurrently; once `T015` is ready, `T016`, `T017`, `T018` can run in parallel alongside backend `T012`–`T014`.
- **Phase 4 (`US2`)**: `T019`, `T020`, `T021`, `T022`, `T023` all target distinct files and can run concurrently; frontend `T027` & `T028` can run in parallel with backend `T025`–`T026`.
- **Phase 5 (`US3`)**: `T030` and all 4 frontend views (`T033`, `T034`, `T035`, `T036`) can run concurrently.
- **Phase 6 (`US4`)**: `T038`, `T039`, and `T042` can run concurrently.
- **Phase 7 (Polish)**: `T044`, `T045`, and `T046` all target separate test files and run cleanly in parallel before `T047`.

### Parallel Example: User Story 2

```bash
# Run parser corpus, unit tests, parser, read-only video prober, and strategy in parallel:
T019: tests/fixtures/tv_parser_corpus.json
T020: tests/unit/test_tv_parser.py
T021: src/media_harvester/media/tv/parser.py
T022: src/media_harvester/media/tv/mediainfo.py
T023: src/media_harvester/media/tv/strategy.py
```

---

## Implementation Strategy

### MVP First (User Story 1 + User Story 2)
1. Complete **Phase 1** (Setup) & **Phase 2** (Foundational: 18 TV quality tiers + 5 starter profiles, 8 ORM tables + `tv_0001_initial`, DTOs, naming & monitoring helpers).
2. Complete **Phase 3 (`US1`)**: Pluggable TMDB TV & TVDB v4 providers, Series→Season→Episode hierarchy, monitoring policies, Scene Mappings, internal artwork proxy, cyan workspace shell.
3. Complete **Phase 4 (`US2`)**: TV Release Parser (`>= 200` corpus, `>= 97%`), Season Packs, Multi-Episode reference-counted upgrades, Daily & Anime dual numbering, atomic per-episode import & Manual Import.
4. **Incremental P2 Delivery**: Add **Phase 5 (`US3`)** (Calendar + `.ics`, Wanted, Bulk Edit/Delete, Isolated Settings) and **Phase 6 (`US4`)** (2-step read-only Library Import Scanner, Organize/Rename, `tv.disk_sync`, `TvHealthCheck`).
5. Finish **Phase 7** (OpenAPI contract parity, tri-media isolation tests, Vitest coverage, full CI gates & `quickstart.md` smoke tests).

---

## Notes

- Never hold open SQLite write transactions across `PluginExecutionGuard.execute(...)` calls.
- Keep `media/tv` 100% free of imports from `media/movies` or `media/audiobooks` (Constitution Principle III).
- Never write `.nfo`, metadata JSON, or artwork sidecar files into user TV library folders and never mutate video container tags (Constitution Principle II).
- In `TvMediaModule.build_router()`, strip the generic scaffold `POST /manual-import` route before including `build_tv_router()` so TV's domain-specific `/api/v1/tv/manual-import` is never shadowed.
