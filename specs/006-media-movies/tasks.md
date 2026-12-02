---
description: "Dependency-ordered task list for Feature 006: Movies Media Module"
---

# Tasks: Movies Media Module (`006-media-movies`)

**Input**: Design documents from `/specs/006-media-movies/`  
**Prerequisites**: `plan.md`, `spec.md` (with 5 resolved clarifications), `research.md`, `data-model.md`, `contracts/openapi-movies.yaml`, `contracts/tmdb-and-movies-hooks.md`, `quickstart.md`

**Tests**: Required by Constitution Principle VII and Success Criteria `SC-001`–`SC-005` (160-release golden parser corpus, mocked-HTTP TMDB & OpenAPI 3.1 contract tests, full single-instance & isolation integration suites, optional PostgreSQL branch migration test, and Vitest frontend component tests).

**Organization**: Tasks are grouped by user story (P1 → P2) so each story is independently implementable, testable, and deliverable.

## Format: `[ID] [P?] [Story?] Description`

- **[P]**: Can run in parallel (distinct files, no incomplete dependencies)
- **[Story]**: Maps task to its user story (`[US1]`, `[US2]`, `[US3]`, `[US4]`) — omitted on Setup, Foundational, and Polish phases
- Exact file paths are included in every task description

---

## Phase 1: Setup (Shared Core Extensions)

**Purpose**: Minimal domain-agnostic extensions to shared core services required by Movies (and reusable by Features `007`–`010`) without breaking Features `001`–`005`.

- [X] T001 Expand Movies 21 MB/min starter Quality Definitions, 5 starter Quality Profiles (`HD-720p/1080p` default, `Any`, `SD`, `Ultra-HD`, `HD-1080p Remux`), and `FR-005` starter Movies Naming Config in `src/media_harvester/core/decisions/defaults.py` and update multi-profile seeding & default-first ordering in `src/media_harvester/core/decisions/service.py`
- [X] T002 [P] Add `apikey=` query-parameter redaction to structured/access logging in `src/media_harvester/core/logging.py` and `src/media_harvester/core/app.py`, and add read-only `get_calendar_principal` dependency (supporting `apikey` query auth alongside header/session auth) in `src/media_harvester/core/auth/dependencies.py`
- [X] T003 [P] Add `CompanionFileSpec`, `DomainImportContext`, `register_import_context_resolver`, companion-file transfer support via `SafeFileTransferEngine`, `register_post_import_listener`, and `register_post_rename_listener` hooks to `src/media_harvester/core/importing/service.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core Movies database schema, independent Alembic branch, Pydantic schemas, availability engine, TMDB Metadata Provider plugin, and Movies health check that all Movies user stories depend on.

**⚠️ CRITICAL**: Complete Phase 2 before starting User Story phases.

- [X] T004 Create Movies SQLAlchemy 2.x ORM models (`MoviesRootFolder`, `MovieCollection`, `Movie`, `MovieFile`, `MovieImportExclusion`, `MoviesMetadataCache`) in `src/media_harvester/media/movies/db_models.py`
- [X] T005 Create independent Movies Alembic migration branch (`revision="movies_0001_initial"`, `branch_labels=("movies",)`, `down_revision=None`, SQLite WAL & PostgreSQL `db_schema` compatible) in `src/media_harvester/media/movies/migrations/movies_0001_initial.py`
- [X] T006 [P] Define all 35 Pydantic v2 request/response DTOs matching `contracts/openapi-movies.yaml` in `src/media_harvester/media/movies/schemas.py`
- [X] T007 [P] Implement pure minimum-availability (`announced` / `in_cinemas` / `released` with configurable post-cinema delay defaulting to 90 days and past-year `Released` fallback) and cutoff-unmet evaluation in `src/media_harvester/media/movies/availability.py`
- [X] T008 [P] Implement `TmdbMetadataProviderPlugin` (`core.metadata.tmdb` dogfooding `MetadataProviderPlugin` with `SecretStr` masking, search/find/movie/collection/test methods), local TTL metadata cache helpers, and `MoviesArtworkCache` (`<data_dir>/media_cover/movies/`) in `src/media_harvester/media/movies/tmdb.py` (registered conditionally only when `movies` is enabled, never unconditionally in `core/plugins/builtins.py`)
- [X] T009 Implement `MoviesHealthCheck` (TMDB plugin readiness, Movies root folder accessibility, and optional `ffprobe` availability notice) in `src/media_harvester/media/movies/health.py`

**Checkpoint**: Movies schema branch, DTO contracts, availability logic, TMDB plugin, and health check are ready for User Story implementation.

---

## Phase 3: User Story 1 — Search Metadata, Add & Monitor Movies in Dedicated Movies Workspace (Priority: P1) 🎯 MVP

**Goal**: Enable curators to boot a Movies-enabled instance, configure Movies Root Folders & TMDB credentials, search TMDB/IMDB for films, add and monitor movies with availability gating and locally cached artwork, and browse/manage them in a dedicated Movies workspace.

**Independent Test**: Boot Media Harvester in `movies`-only mode, search `"The Matrix"` via mocked TMDB plugin, add it monitored with `minimum_availability="released"`, verify it appears in the Movies Library poster grid and detail page with status `Missing` (and cached cover artwork under `<data_dir>/media_cover/movies/`, zero files written to library root), and confirm an unreleased movie is skipped by availability gating.

### Implementation & Verification for User Story 1

- [X] T010 [US1] Implement `MoviesLibraryService` (TMDB/IMDB lookup with `in_library` flags, Add Movie with folder path calculation & `search_on_add` hook, List/Filter/Sort Library, Get Detail, Update with opt-in `move_files` on Root Folder change, Safe Delete with opt-in `delete_files` & `add_import_exclusion`, Refresh Metadata with `force_refresh=True` cache bypass + collection linking + lazy artwork caching, Movies Root Folders CRUD with live disk space & `ImportSettings.root_folder` fallback sync, Preferences & Exclusions CRUD) in `src/media_harvester/media/movies/service.py`
- [X] T011 [US1] Implement US1 FastAPI endpoints (`/lookup`, `/library`, `/library/{movie_id}`, `/library/{movie_id}/refresh`, `/root-folders`, `/root-folders/{root_folder_id}`, `/exclusions`, `/exclusions/{exclusion_id}`, `/settings/preferences`, `/media-cover/{entity_type}/{tmdb_id}/{kind}`) with RBAC (`readonly`/`curator`/`admin`) in `src/media_harvester/media/movies/router.py`
- [X] T012 [US1] Implement `MoviesMediaModule` (exposing `get_migrations_path()`, `get_health_checks()`, `get_scheduled_tasks()`, baseline parser/strategy initially until Phase 4 swap, conditional `TmdbMetadataProviderPlugin` registration, and `build_router()` extending `FoundationalMediaModule`) in `src/media_harvester/media/movies/module.py` and wire enabled-only Movies service initialization, conditional TMDB plugin discovery, and import/rename/fallback hooks in `src/media_harvester/core/app.py`
- [X] T013 [P] [US1] Add typed Movies API client interfaces and methods matching `contracts/openapi-movies.yaml` in `frontend/src/api/client.ts`
- [X] T014 [P] [US1] Build dedicated amber-themed Movies Workspace shell in `frontend/src/workspaces/movies/index.tsx`, Library views (Poster Grid / Table / Overview with filters & sort) in `frontend/src/workspaces/movies/MoviesLibraryView.tsx`, TMDB Search & Add Movie flow in `frontend/src/workspaces/movies/AddMovieView.tsx`, and Movie Detail view (metadata hero, refresh, edit, safe delete modal) in `frontend/src/workspaces/movies/MovieDetailView.tsx`
- [X] T015 [P] [US1] Write `TmdbMetadataProviderPlugin` mocked-HTTP contract tests, US1 OpenAPI route validation, and disabled-Movies route/migration/plugin exclusion checks (asserting `core.metadata.tmdb` is absent when `movies` is disabled) in `tests/contract/test_movies_contract.py`

**Checkpoint**: User Story 1 is independently runnable and testable end-to-end (MVP vertical catalog slice).

---

## Phase 4: User Story 2 — End-to-End Automatic, RSS & Interactive Release Acquisition (Priority: P1)

**Goal**: Complete the full Radarr-parity acquisition loop: Movies Release Parser (`>= 98%` golden corpus accuracy), Automatic/RSS/Interactive Search with Decision Engine evaluation, Grab delegation to qBittorrent & SABnzbd under the Movies category, hardlink/atomic-move Import with Movies naming templates & optional companion subtitles, read-only `ffprobe` video technical metadata probing, immutable History, and failed-download fallback search.

**Independent Test**: With mocked Torznab + Newznab indexers and mocked qBittorrent + SABnzbd clients, trigger Automatic Search for a missing movie, confirm grab delegation under `harvester-movies`, simulate download completion with companion `.en.srt` subtitle and sample clip, verify hardlink/move import into Movies naming layout with `MovieFile.media_info` populated, zero sidecar files written, movie status updated to `Downloaded` (and `Upgraded` on quality upgrade), and automatic fallback grab on download failure.

### Implementation & Verification for User Story 2

- [X] T016 [P] [US2] Create golden regression fixture corpus containing 160+ real-world movie release titles (editions, international/year-in-title films, 4K HDR/DV, REMUX, anime movies, CAM/TS/WP/3D/HC, PROPER/REPACK, multi-part) in `tests/fixtures/movies_parser_golden.json`
- [X] T017 [US2] Implement deterministic `MoviesMediaParser` (implementing `MediaParser`: title/year extraction, embedded IMDB/TMDB IDs, all 21 Movies quality tiers, video/audio codecs & channels, HDR/DV/HLG dynamic range, edition tags, 3D/HC/multi-part flags, languages, proper/repack, release group) in `src/media_harvester/media/movies/parser.py`
- [X] T018 [P] [US2] Implement read-only `VideoMediaInfoProber` (`ffprobe -v quiet -print_format json -show_format -show_streams` via `asyncio.to_thread`, bounded `Semaphore(4)`, 15s timeout, graceful degradation when `ffprobe` is absent or file unreadable) in `src/media_harvester/media/movies/mediainfo.py`
- [X] T019 [P] [US2] Implement `MoviesImportStrategy` (implementing `ImportStrategy`: Movies bonus/extras/sample exclusion, companion subtitle discovery for `.srt`/`.ass`/`.sub`/`.idx` preserving language/forced/SDH suffix tags, and all `FR-005` naming tokens) in `src/media_harvester/media/movies/strategy.py`
- [X] T020 [US2] Implement `MoviesAcquisitionService` (IMDB/TMDB-first indexer search with title+year fallback, Decision Engine evaluation with movie runtime & profile, minimum availability gate, Automatic Search, Interactive Search, Grab with `force_bypass_blocklist`, scheduled `movies.rss_sync`, failed-download automatic fallback search, `ImportPipelineService` context resolver + post-import `MovieFile`/`Movie.status` updater + post-rename `MovieFile` sync listener, and single-movie Organize/Rename preview & apply) in `src/media_harvester/media/movies/service.py`, and wire `MoviesMediaParser` & `MoviesImportStrategy` into `src/media_harvester/media/movies/module.py`
- [X] T021 [US2] Mount US2 endpoints (`/library/{movie_id}/search/auto`, `/library/{movie_id}/search/interactive`, `/library/{movie_id}/grab`, `/library/{movie_id}/rename/preview`, `/library/{movie_id}/rename`) in `src/media_harvester/media/movies/router.py`
- [X] T022 [P] [US2] Add Movies Interactive Search table (protocol/indexer/quality/size/seeders/CFs/score/rejections/Grab/Force Manual Grab), Auto Search trigger, probed MediaInfo technical card, and Organize/Rename preview/apply workflow to `frontend/src/workspaces/movies/MovieDetailView.tsx`
- [X] T023 [P] [US2] Write unit tests verifying `>= 98%` golden corpus accuracy (`SC-001`) in `tests/unit/test_movies_parser.py` and read-only `VideoMediaInfoProber` + `MoviesImportStrategy` (subtitles, extras exclusion, `FR-005` naming tokens) in `tests/unit/test_movies_mediainfo_strategy.py`
- [X] T024 [US2] Write full end-to-end vertical slice integration tests (`SC-002`, `SC-003`: Add -> Auto/RSS Search -> Torznab/Newznab + qBittorrent/SABnzbd Grab -> Hardlink/Move Import + companion subtitles + MediaInfo + zero sidecars + Upgrade + Failed Fallback + RBAC + Disabled-Movies zero-tables/404 + optional PostgreSQL branch migration) in `tests/integration/test_movies_vertical_slice.py`

**Checkpoint**: User Stories 1 & 2 deliver the complete end-to-end Movies MVP vertical slice.

---

## Phase 5: User Story 3 — Isolated Movies Settings, Existing Library Import Scanner & Movie Collections (Priority: P2)

**Goal**: Give curators migrating existing movie folders a 2-step read-only Library Import Scanner, TMDB Movie Collections tracking with automatic missing-sequel addition, and completely isolated Movies Settings tabs.

**Independent Test**: Populate a Movies Root Folder with 5 cleanly named existing movie folders plus a `Featurettes/` bonus subfolder and sample clip; run Step 1 Library Import Scan (verifying TMDB matching, probed MediaInfo, extras ignored, and zero DB/disk mutations) then Step 2 Commit (verifying DB registration with zero disk moves); verify Collections displays owned vs. missing entries and adds missing non-excluded sequels; verify Movies Settings tabs are 100% isolated from other enabled media types.

### Implementation & Verification for User Story 3

- [X] T025 [P] [US3] Implement two-step read-only `MoviesLibraryScanner` (folder discovery excluding samples/extras, TMDB matching via embedded IDs or normalized title + ±1 year tolerance + alternate/original titles, read-only video probing, confidence scoring, zero DB/disk mutations on scan, and batch commit without moving files on disk) in `src/media_harvester/media/movies/scanner.py`
- [X] T026 [US3] Implement Movie Collections management (`list_collections`, `update_collection`, `add_missing_collection_movies` respecting `MovieImportExclusion`) and scheduled `movies.metadata_refresh` & `movies.disk_sync` jobs (preserving `"upgraded"` status while the tracked `MovieFile` remains on disk) in `src/media_harvester/media/movies/service.py`
- [X] T027 [US3] Mount US3 endpoints (`/library-import/scan`, `/library-import/commit`, `/collections`, `/collections/{collection_id}`, `/collections/{collection_id}/add-missing`) in `src/media_harvester/media/movies/router.py`
- [X] T028 [P] [US3] Build Collections management view in `frontend/src/workspaces/movies/CollectionsView.tsx` and two-step Library Import Scanner preview/override/commit view in `frontend/src/workspaces/movies/LibraryImportView.tsx`
- [X] T029 [P] [US3] Build isolated Movies Settings view (tabs: Media Management [Movies Root Folders, Naming Templates, Companion Subtitles, Import Settings], Profiles & Custom Formats, Quality Definitions [MB/min], Indexers, Download Clients, Metadata Provider [TMDB dynamic plugin form + availability delay]) in `frontend/src/workspaces/movies/MoviesSettingsView.tsx` and wire Activity (Queue/History/Blocklist), Collections, Library Import, and Settings navigation into `frontend/src/workspaces/movies/index.tsx`

**Checkpoint**: User Stories 1, 2, and 3 are complete and independently verified.

---

## Phase 6: User Story 4 — Movies Calendar, Wanted Views (Missing & Cutoff Unmet) & Bulk Library Management (Priority: P2)

**Goal**: Provide Movies Calendar (month/week/agenda + RFC 5545 `.ics` feed with query API-key auth & log redaction), Wanted Missing & Cutoff Unmet views with rate-limit-aware batch search, and atomic Bulk Edit / Bulk Delete across large movie libraries.

**Independent Test**: Seed movies across announced, upcoming digital/physical, missing, below-cutoff, and at-cutoff states; verify Calendar JSON & `.ics` feed (with `apikey` query auth redacted in logs), Wanted Missing and Cutoff Unmet filtering + Search Selected, and atomic Bulk Edit across 100 selected movies in under 2 seconds (verifying opt-in `move_files` behavior).

### Implementation & Verification for User Story 4

- [X] T030 [P] [US4] Implement Movies Calendar milestone extractor and zero-dependency RFC 5545 `.ics` iCalendar feed builder (cinema, digital, physical events with CRLF escaping & status/monitored filtering) in `src/media_harvester/media/movies/calendar.py`
- [X] T031 [US4] Implement Wanted Missing, Wanted Cutoff Unmet, rate-limit-aware Wanted Batch Search (`selected`/`missing`/`cutoff_unmet`), atomic Bulk Edit (including opt-in `move_files` and `replace`/`add`/`remove` tag modes), and atomic Bulk Delete in `src/media_harvester/media/movies/service.py`
- [X] T032 [US4] Mount US4 endpoints (`/library/bulk-edit`, `/library/bulk-delete`, `/wanted/missing`, `/wanted/cutoff-unmet`, `/wanted/search`, `/calendar`, `/calendar.ics` using `get_calendar_principal`) in `src/media_harvester/media/movies/router.py`
- [X] T033 [P] [US4] Build Wanted (Missing & Cutoff Unmet + Search Selected / Search All) in `frontend/src/workspaces/movies/WantedView.tsx`, Movies Calendar (Month / Week / Agenda + `.ics` subscription bar) in `frontend/src/workspaces/movies/CalendarView.tsx`, and atomic Bulk Edit / Bulk Delete toolbar & modal in `frontend/src/workspaces/movies/MoviesLibraryView.tsx`
- [X] T034 [P] [US4] Write unit tests for availability computation (`Q2`), cutoff-unmet rules, RFC 5545 `.ics` generation, and `apikey` log redaction (`Q3`) in `tests/unit/test_movies_availability_calendar.py`
- [X] T035 [US4] Write integration tests covering Movies Root Folders, 2-step Library Import Scanner (`>= 95%` clean folder match, zero disk writes), Collections + `add-missing` + import exclusions, Wanted Missing/Cutoff Unmet batch search, Calendar JSON + `.ics` query auth + log redaction, atomic Bulk Edit (100 movies `< 2s`, `SC-005`), Safe Delete, single-movie and domain-wide Organize/Rename `MovieFile` sync, and full 27-path OpenAPI 3.1 live parity against `contracts/openapi-movies.yaml` in `tests/integration/test_movies_library_collections_calendar.py` (and `tests/contract/test_movies_contract.py`)
- [X] T036 [P] [US4] Write Vitest component tests for the Movies workspace (Library views + Bulk Edit, Add Movie, Movie Detail + Interactive Search, Collections, Wanted, Calendar, Library Import, isolated Movies Settings) in `frontend/src/MoviesWorkspace.test.tsx`

**Checkpoint**: All 4 User Stories (US1–US4) are implemented and verified independently.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentation alignment, full-stack static analysis & test gates, and live quickstart validation.

- [X] T037 [P] Document built-in `core.metadata.tmdb` plugin and `ImportPipelineService` domain import context / post-import hooks in `docs/plugin-sdk.md`
- [X] T038 Run all backend & frontend verification gates (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`) and fix any lint, strict typing, warning, or build issues
- [X] T039 Execute live single-instance `movies` and disabled-`movies` smoke validation per `specs/006-media-movies/quickstart.md` (verifying bootstrap isolation, 5 starter profiles, Movies Root Folders, 2-step Library Import scan, `.ics` query-auth log redaction, and disabled-domain zero-tables/404)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: No dependencies — starts immediately (`T001`–`T003`, with `T002`/`T003` parallel).
- **Phase 2 (Foundational)**: Depends on Phase 1 — **BLOCKS** all User Stories (`T004` → `T005`; `T006`, `T007`, `T008` run in parallel; `T009` follows `T004`/`T008`).
- **Phase 3 (US1 — P1 MVP)**: Depends on Phase 2 (`T010` → `T011` → `T012`; `T013`, `T014`, `T015` run in parallel once contracts/schemas from `T006` are in place).
- **Phase 4 (US2 — P1 Vertical Slice)**: Depends on Phase 2 + US1 (`T010`–`T012`) for Movie records & router wiring; `T016`, `T018`, `T019` can run in parallel before `T020` → `T021` → `T024`.
- **Phase 5 (US3 — P2 Settings, Scanner & Collections)**: Depends on Phase 2 + US1 (`T010`–`T012`) + `MoviesMediaParser` (`T017`) & `VideoMediaInfoProber` (`T018`); `T025`, `T028`, `T029` run in parallel.
- **Phase 6 (US4 — P2 Calendar, Wanted & Bulk Edit)**: Depends on Phase 2 + US1 (`T010`–`T012`) + US2 (`T020` for Wanted Batch Search); `T030`, `T033`, `T034`, `T036` run in parallel.
- **Phase 7 (Polish)**: Depends on Phases 3–6 completion.

### Parallel Opportunities Per Story

```bash
# Phase 1 parallel:
T002 (logging/auth .ics apikey) || T003 (ImportPipelineService domain hooks)

# Phase 2 parallel (after T004):
T006 (schemas.py) || T007 (availability.py) || T008 (tmdb.py + artwork cache)

# Phase 3 (US1) parallel:
T013 (client.ts) || T014 (Movies UI shell/Library/Add/Detail) || T015 (contract tests)

# Phase 4 (US2) parallel:
T016 (160-release golden JSON) || T018 (mediainfo.py) || T019 (strategy.py)
# then:
T022 (Detail Interactive Search UI) || T023 (parser/mediainfo/strategy unit tests)

# Phase 5 (US3) parallel:
T025 (scanner.py) || T028 (Collections & LibraryImport UI) || T029 (MoviesSettings UI)

# Phase 6 (US4) parallel:
T030 (calendar.py) || T033 (Wanted/Calendar/BulkEdit UI) || T034 (unit tests) || T036 (Vitest tests)
```

---

## Implementation Strategy

### MVP First (Phases 1–4: US1 + US2)
1. Complete **Phase 1** + **Phase 2** (shared core hooks, Movies migration branch, TMDB plugin, availability engine).
2. Complete **Phase 3 (US1)** — validate TMDB search, Add Movie, Library browsing, and cached artwork independently.
3. Complete **Phase 4 (US2)** — validate the full Radarr-parity acquisition vertical slice (`SC-001` & `SC-002`).

### Incremental Delivery (Phases 5–7: US3 + US4 + Polish)
4. Complete **Phase 5 (US3)** — read-only Library Import Scanner, Collections, and isolated Movies Settings.
5. Complete **Phase 6 (US4)** — Movies Calendar (+ `.ics` feed), Wanted Missing/Cutoff Unmet, and atomic Bulk Edit.
6. Complete **Phase 7 (Polish)** — docs, full backend/frontend verification gates, and live `quickstart.md` smoke test.
