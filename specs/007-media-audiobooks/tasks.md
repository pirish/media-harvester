---
description: "Dependency-ordered implementation tasks for Feature 007 — Audiobooks Media Module"
---

# Tasks: Audiobooks Media Module (`007-media-audiobooks`)

**Input**: Design documents from `/specs/007-media-audiobooks/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/openapi-audiobooks.yaml](contracts/openapi-audiobooks.yaml), [contracts/audnexus-and-audiobooks-hooks.md](contracts/audnexus-and-audiobooks-hooks.md), [quickstart.md](quickstart.md)

**Tests**: Required by Constitution Principle VII (golden-corpus release parser tests, mocked-HTTP plugin contract tests, OpenAPI contract tests, end-to-end single-M4B & multi-file-MP3 integration tests, isolation & PostgreSQL migration tests, and frontend Vitest workspace tests).

**Organization**: Tasks are grouped by User Story (`US1`–`US4`) in priority order so each slice can be built and verified independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Maps task to its user story (`[US1]`, `[US2]`, `[US3]`, `[US4]`); omitted in Setup, Foundational, and Polish phases
- Exact repository file paths are included in every task description

---

## Phase 1: Setup (Shared Project & Dependency Initialization)

**Purpose**: Add pure-Python read-only audio header inspection dependency and create the isolated Audiobooks domain package structure.

- [X] T001 Add `mutagen>=1.47,<2` dependency and `mutagen.*` mypy override in `pyproject.toml` and sync environment via `uv sync --extra dev`
- [X] T002 [P] Create Audiobooks domain package and migrations directories (`src/media_harvester/media/audiobooks/migrations/`) and verify existing `src/media_harvester/media/audiobooks/__init__.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core domain-agnostic extensions (`mb_per_hour` sizing, `{Token:00}` padding fix, `register_domain_importer` hook) plus the isolated Audiobooks schema, Alembic branch, and Pydantic v2 DTOs that all Audiobooks user stories depend on.

**⚠️ CRITICAL**: No user story work can begin until Phase 2 is complete.

- [X] T003 [P] Add `"mb_per_hour"` to `SizingMode` in `src/media_harvester/core/decisions/models.py` and handle hour-scaled sizing in `src/media_harvester/core/decisions/specifications.py` and `src/media_harvester/core/decisions/engine.py`
- [X] T004 [P] Update Audiobooks starter Quality Definitions (10 tiers sized in `mb_per_hour`, preserving backward-compatible IDs `m4b_hq` and `flac_audiobook` alongside `m4b_chaptered`), 4 starter Quality Profiles (`M4B Preferred`, `MP3/M4B Standard`, `High Quality / Lossless`, `Any Audiobook`), and Audiobooks default Naming Config in `src/media_harvester/core/decisions/defaults.py`
- [X] T005 [P] Fix all-zeros padding precedence (`{PartNumber:00}`, `{PartNumber:000}`) before `0(\d+)d?` in `src/media_harvester/core/importing/naming.py`
- [X] T006 [P] Add domain-agnostic `register_domain_importer(media_type, handler)` hook and delegate in `ImportPipelineService.handle_completed_download` in `src/media_harvester/core/importing/service.py`
- [X] T007 [P] Create SQLAlchemy 2.x async ORM models (`AudiobooksRootFolder`, `AudiobookAuthor`, `Audiobook`, `AudiobookEdition`, `AudiobookAsset`, `AudiobooksMetadataCache`, `AudiobooksPreferences`) in `src/media_harvester/media/audiobooks/db_models.py`
- [X] T008 Create independent Alembic branch migration (`revision="audiobooks_0001_initial"`, `down_revision=None`, `branch_labels=("audiobooks",)`) for all 7 Audiobooks tables in `src/media_harvester/media/audiobooks/migrations/audiobooks_0001_initial.py` (depends on T007)
- [X] T009 [P] Define Pydantic v2 request/response DTOs matching `contracts/openapi-audiobooks.yaml` in `src/media_harvester/media/audiobooks/schemas.py`

**Checkpoint**: Core hooks, `mb_per_hour` sizing, independent Audiobooks Alembic branch, ORM models, and Pydantic v2 schemas are ready; User Stories 1–4 can now proceed.

---

## Phase 3: User Story 1 — Search Metadata, Add & Monitor Audiobooks with Narrator, Series & Abridgment Awareness (Priority: P1) 🎯 MVP

**Goal**: Deliver the zero-key Audnexus + Audible public catalog + OpenLibrary fallback Metadata Provider plugin, Author/Audiobook/Edition CRUD with selectable monitor modes (`Selected Book Only`, `All Books`, `Future Releases Only`, `None`), internal cover artwork caching under `<data_dir>/media_cover/audiobooks/`, conditional `AudiobooksMediaModule` wiring, and the violet-accented Audiobooks workspace shell + Add/Author/Detail views.

**Independent Test**: Boot in `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`, search by title/author/narrator/ASIN via mocked Audnexus/Audible/OpenLibrary responses, inspect narrator credits, runtime duration, abridgment badge, and series position, select a preferred edition, add with `Selected Book Only` or `All Books` monitor mode, and verify cached cover artwork lives strictly inside `<data_dir>/media_cover/audiobooks/` with zero files written into the user's library folder.

### Tests for User Story 1

- [X] T010 [P] [US1] Write mocked-HTTP contract tests for `AudnexusMetadataProviderPlugin` (ASIN direct lookup, Audible public catalog search + Audnexus enrichment, configurable region, author lookup, OpenLibrary fallback on error/rate-limit/empty, `PluginExecutionGuard` fault isolation) in `tests/contract/test_audnexus_provider_contract.py`

### Implementation for User Story 1

- [X] T011 [P] [US1] Implement `AudnexusConfig` and `AudnexusMetadataProviderPlugin(MetadataProviderPlugin)` (ASIN direct lookup, Audible public catalog + Audnexus enrichment, OpenLibrary fallback, TTL cache helpers) in `src/media_harvester/media/audiobooks/metadata_provider.py`
- [X] T012 [US1] Implement core `AudiobooksService` methods for metadata lookup, Author & Audiobook CRUD, selectable monitor modes (`selected_book`, `all_books`, `future_releases`, `none`), Edition deduplication & preferred edition selection, metadata refresh, and internal cover artwork caching under `<data_dir>/media_cover/audiobooks/` (without holding SQLite write locks across `PluginExecutionGuard` calls) in `src/media_harvester/media/audiobooks/service.py` (depends on T007, T009, T011)
- [X] T013 [US1] Implement US1 FastAPI endpoints (`/lookup`, `/authors`, `/authors/{author_id}`, `/authors/{author_id}/refresh`, `/library`, `/library/{audiobook_id}`, `/library/{audiobook_id}/edition`, `/library/{audiobook_id}/refresh`, `/artwork/{kind}/{entity_id}`) with RBAC enforcement in `src/media_harvester/media/audiobooks/router.py` (depends on T012)
- [X] T014 [US1] Replace scaffold with full `AudiobooksMediaModule` (exposing `get_migrations_path`, `get_builtin_plugins`, `build_router`) in `src/media_harvester/media/audiobooks/module.py` and wire conditional `AudiobooksService` startup in `src/media_harvester/core/app.py` (depends on T008, T011, T013)
- [X] T015 [P] [US1] Implement violet-accented (`#8b5cf6`) lazy-loaded `AudiobooksWorkspace` shell and navigation router (`data-testid="workspace-audiobooks"`, with defensive `Array.isArray(...)` guards for partial fetch mocks) in `frontend/src/workspaces/audiobooks/index.tsx`
- [X] T016 [P] [US1] Implement `AddAudiobookView` (search by title/author/narrator/ASIN, cover/narrator/runtime/abridgment/series preview, Edition, Root Folder, Quality Profile, Monitor Mode, Search on Add) in `frontend/src/workspaces/audiobooks/AddAudiobookView.tsx`
- [X] T017 [P] [US1] Implement `AuthorDetailView` (author bio, `monitor_new_books` policy toggle `none`/`future`/`all`, grouped books/series, refresh & safe delete) in `frontend/src/workspaces/audiobooks/AuthorDetailView.tsx`
- [X] T018 [P] [US1] Implement `AudiobookDetailView` core view (cached cover, narrator/runtime/abridgment badges, Edition selector table, Refresh Metadata, Edit, safe Delete) in `frontend/src/workspaces/audiobooks/AudiobookDetailView.tsx`

**Checkpoint**: User Story 1 is independently functional and testable (zero-key search, Author→Audiobook→Edition CRUD, monitor policies, internal artwork proxy, and dedicated violet UI shell).

---

## Phase 4: User Story 2 — End-to-End Search, Grab & Duration-Verified Audiobook Import (M4B & Multi-File MP3) (Priority: P1)

**Goal**: Deliver the Audiobooks Release Parser (100% eBook rejection, >=96% golden corpus accuracy), natural numeric & disc+track ordering, strictly read-only Mutagen + optional `ffprobe` audio/chapter inspection, automatic/RSS/interactive search & grab delegation (`cat 3030`, `harvester-audiobooks`), expected-vs-probed duration validation (`±15%` default) with auditable Manual Import `Override Duration Mismatch` (+ optional Edition switch), and cohesive atomic import & upgrade replacement across single-file `.m4b` and multi-file `.mp3`/`.m4a`/`.flac` folder audiobooks with zero sidecars or audio-tag mutations.

**Independent Test**: Run end-to-end tests in `audiobooks`-only mode for (a) a single chaptered `.m4b` file, (b) a 10-file `.mp3` folder (including nested `CD01/`/`CD02/` disc folders flattened sequentially via `{Book Title} - Part {PartNumber:00}`), (c) a truncated/abridged download blocked with `Duration Mismatch / Possibly Abridged or Incomplete` and later resolved via Manual Import `Override Duration Mismatch`, and (d) an atomic upgrade from 10-file `.mp3` to single chaptered `.m4b` (and vice versa) with zero hybrid leftovers, zero sidecar files, and unchanged audio file checksums.

### Tests for User Story 2

- [X] T019 [P] [US2] Create golden regression fixture corpus with >= 130 real-world audiobook release names (exceeding SC-001's 120-item minimum; covering M4B, multi-file MP3, FLAC, OPUS, AAC, OGG, bitrate tiers, chaptered, unabridged/abridged, narrator tags, series numbering) plus >= 25 eBook-only and pure-music rejection cases in `tests/fixtures/audiobooks_parser_corpus.json`
- [X] T020 [P] [US2] Write unit tests for `AudiobooksMediaParser` (`>= 96%` golden corpus accuracy, `100%` eBook-only rejection) and `mb_per_hour` Decision Engine size bounds in `tests/unit/test_audiobooks_parser.py`
- [X] T021 [P] [US2] Write unit tests for strictly read-only `AudioInspector` (synthetic valid `.mp3` and chaptered `.m4b` fixtures, duration/bitrate/codec/chapter count verification, corrupt-file handling, byte-for-byte immutability check) in `tests/unit/test_audiobooks_audioinfo.py`
- [X] T022 [P] [US2] Write unit tests for natural numeric & disc+track sorting (`1.mp3`..`10.mp3`, `CD01/Track 01.mp3`..`CD02/Track 10.mp3`) and `{PartNumber:00}` auto-widening for 100+ parts in `tests/unit/test_audiobooks_ordering.py`

### Implementation for User Story 2

- [X] T023 [P] [US2] Implement `AudiobooksMediaParser(MediaParser)` (formats mapping to `m4b_hq`/`m4b_chaptered`/`flac_audiobook`/etc., bitrate tiers, `edition`/`codec`/`quality_modifier`/`extra_tokens` population for Custom Formats including narrator, chaptered, and abridged/unabridged traits, ASIN, and 100% eBook-only & distinguishable music rejection) in `src/media_harvester/media/audiobooks/parser.py`
- [X] T024 [P] [US2] Implement natural numeric + disc+track ordering (`natural_sort_audio_paths`) and multi-file sequential part-number formatter (auto-widening padding for 100+ parts) in `src/media_harvester/media/audiobooks/ordering.py`
- [X] T025 [P] [US2] Implement strictly read-only `AudioInspector` (`mutagen` via `asyncio.to_thread()` + optional `ffprobe` chapter fallback via `asyncio.create_subprocess_exec`, zero `.save()` / zero tag mutations, typed `AudioProbeError`) in `src/media_harvester/media/audiobooks/audioinfo.py`
- [X] T026 [P] [US2] Implement `AudiobooksImportStrategy(ImportStrategy)` (audio-only classification rejecting/ignoring `.jpg`/`.nfo`/`.txt`/`.cue`/`.opf`/`.json`/`.epub`/`.pdf`, Audiobooks naming token builder) in `src/media_harvester/media/audiobooks/strategy.py` (depends on T023)
- [X] T027 [US2] Wire `AudiobooksMediaParser` and `AudiobooksImportStrategy` into `AudiobooksMediaModule` (`get_media_parser`, `get_import_strategy`) in `src/media_harvester/media/audiobooks/module.py` (depends on T023, T026)
- [X] T028 [US2] Extend `AudiobooksService` with Automatic Search, RSS Sync evaluation, Interactive Search (category `3030` + narrator/chapter/abridgment signals), Grab delegation (`harvester-audiobooks`), failed-download fallback search, cohesive single/multi-file atomic completed-download importer, duration-mismatch blocking & auditable Manual Import override (`override_duration_mismatch` + optional `edition_id`), and atomic stage-and-recycle-all upgrade replacement in `src/media_harvester/media/audiobooks/service.py` (depends on T006, T012, T024, T025, T026)
- [X] T029 [US2] Register `import_service.register_domain_importer("audiobooks", audiobooks_service.import_completed_download)` and failed-download fallback listener in `src/media_harvester/core/app.py`, and add US2 endpoints (`/library/{audiobook_id}/search`, `/library/{audiobook_id}/interactive-search`, `/library/{audiobook_id}/grab`, `/manual-import`) in `src/media_harvester/media/audiobooks/router.py` (depends on T028)
- [X] T030 [P] [US2] Add Interactive Search tab (protocol, indexer, format/bitrate/chapter/abridgment/narrator badges, CF score, Grab/Force Grab) and chapter/ordered file-set manifest inspector to `frontend/src/workspaces/audiobooks/AudiobookDetailView.tsx`
- [X] T031 [P] [US2] Implement `AudiobooksQueueView` with Manual Import dialog supporting `Override Duration Mismatch` confirmation and optional Edition selector in `frontend/src/workspaces/audiobooks/AudiobooksQueueView.tsx`
- [X] T032 [US2] Write end-to-end integration tests covering single chaptered `.m4b` import, 10-part `.mp3` folder + nested `CD01`/`CD02` flattened import, truncated duration-mismatch block + Manual Import override audit trail, atomic MP3↔M4B upgrade (zero hybrid files), and zero sidecar/tag mutations in `tests/integration/test_audiobooks_vertical_slice.py` (depends on T029)

**Checkpoint**: Full Add → Search → Evaluate → Grab → Download Track → Duration-Verify → Atomic Import/Upgrade vertical slice passes end-to-end for both single `.m4b` and multi-file `.mp3` audiobooks.

---

## Phase 5: User Story 3 — Isolated Audiobooks Settings & Two-Step Read-Only Existing Library Scanner (Priority: P2)

**Goal**: Deliver isolated Audiobooks settings (multiple Audiobooks Root Folders with live free-space reporting, folder/single-file/multi-file naming templates + live preview, duration tolerance %, MB/hour quality definitions, profiles, indexers/clients/metadata), a two-step read-only Library Import Scanner with Audiobookshelf-compatible book-boundary grouping (`CD01`/`Disc 1`/`Part 1` collapse + distinct side-by-side `.m4b` splitting), atomic Organize/Rename preview & apply, and `AudiobooksHealthCheck`.

**Independent Test**: Scan a fixture Audiobooks root folder containing (a) a single `.m4b`, (b) a 15-file `.mp3` book folder, (c) a nested `CD01/`+`CD02/` multi-disc book folder, and (d) two distinct `.m4b` books side-by-side in an author directory; verify accurate grouping, aggregated durations, file counts, read-only embedded tag hints, commit with zero disk mutations, explicit Organize/Rename, and zero sidecars/tag modifications.

### Implementation for User Story 3

- [X] T033 [P] [US3] Implement two-step read-only `AudiobooksLibraryScanner` (leaf-folder grouping, `CD01`/`Disc 1`/`Part 1` sibling collapse into parent book folder, side-by-side distinct `.m4b` separation, aggregated read-only probing + embedded tag hints, metadata match proposals) in `src/media_harvester/media/audiobooks/scanner.py` (depends on T024, T025)
- [X] T034 [P] [US3] Extend `tests/unit/test_audiobooks_ordering.py` with unit tests verifying scanner book-boundary grouping across single `.m4b`, 15-file `.mp3`, nested `CD01`/`CD02` collapse, and side-by-side distinct `.m4b` directories (depends on T033)
- [X] T035 [P] [US3] Implement `AudiobooksHealthCheck` (accessible Audiobooks root folders, metadata provider health/fallback status, optional `ffprobe` informational notice) in `src/media_harvester/media/audiobooks/health.py`
- [X] T036 [US3] Extend `AudiobooksService` with Root Folders CRUD (live free-space reporting, in-use delete protection, default fallback to `ImportSettings.root_folder`), isolated `AudiobooksPreferences` CRUD, live single/multi-file/author naming template preview, 2-step Library Import Scan & Commit (leaving disk files untouched), and atomic single/multi-file Organize/Rename preview & apply in `src/media_harvester/media/audiobooks/service.py` (depends on T028, T033)
- [X] T037 [US3] Add US3 endpoints (`/root-folders`, `/root-folders/{root_folder_id}`, `/preferences`, `/preferences/naming-preview`, `/import-scan`, `/import-commit`, `/library/{audiobook_id}/rename-preview`, `/library/{audiobook_id}/rename`) with admin/curator RBAC in `src/media_harvester/media/audiobooks/router.py` and register `AudiobooksHealthCheck` conditionally in `src/media_harvester/core/app.py` (depends on T035, T036)
- [X] T038 [P] [US3] Implement `LibraryImportView` (2-step preview table showing grouped file counts, aggregated durations, chapter flags, match overrides, batch defaults, and Confirm Import Selected) in `frontend/src/workspaces/audiobooks/LibraryImportView.tsx`
- [X] T039 [P] [US3] Implement isolated `AudiobooksSettingsView` (Media Management with Root Folders, folder/single-file/multi-file naming templates + live preview, duration tolerance %; Quality Definitions in MB/hour; Quality Profiles & Custom Formats; Indexers; Download Clients; Audnexus/OpenLibrary Metadata Provider) in `frontend/src/workspaces/audiobooks/AudiobooksSettingsView.tsx`
- [X] T040 [US3] Add Library Import Scanner (15-file `.mp3` grouping, `CD01`/`CD02` collapse, side-by-side `.m4b` split, zero disk mutations), Organize/Rename, Root Folders, and Preferences integration tests to `tests/integration/test_audiobooks_vertical_slice.py` (depends on T037)

**Checkpoint**: Existing audiobooks libraries can be safely previewed, imported read-only, organized on demand, and configured completely independently from Movies or other domains.

---

## Phase 6: User Story 4 — Audiobooks Calendar, Series Continuity, Wanted Queues & Bulk Management (Priority: P2)

**Goal**: Deliver Series continuity & listening-hours aggregation, Audiobooks Calendar (JSON + RFC 5545 `.ics` feed with redacted `?apikey=` auth), Wanted Missing & Cutoff Unmet views with rate-limit-aware batch search, atomic Bulk Edit / Bulk Delete (with opt-in file move/delete), scheduled Audiobooks background jobs (`audiobooks.rss_sync`, `audiobooks.metadata_refresh`, `audiobooks.disk_sync`), and full frontend browsing & Vitest coverage.

**Independent Test**: Populate an author with a 5-book series (3 downloaded, 1 missing, 1 upcoming); verify Series view progress (`3 / 5`), narrator credits, and total listening hours owned; verify Audiobooks Calendar JSON & `.ics` feed (including redacted `?apikey=`); verify Wanted Missing/Cutoff Unmet batch search; verify atomic Bulk Edit across selected audiobooks (opt-in move/delete); and verify all frontend Audiobooks views render cleanly under Vitest.

### Implementation for User Story 4

- [X] T041 [P] [US4] Implement Audiobooks calendar query helpers and RFC 5545 iCalendar (`.ics`) serializer (including author, narrator, series position, expected runtime, and status) in `src/media_harvester/media/audiobooks/calendar.py`
- [X] T042 [US4] Extend `AudiobooksService` with Series aggregation (ordered by `series_position_num`, owned/missing/upcoming counts, total listening hours owned, narrators), Wanted Missing & Cutoff Unmet queries + batch search, atomic Bulk Edit (quality profile, root folder with opt-in `move_files`, monitored, tags) & Bulk Delete (opt-in atomic file-set deletion), and background runners (`process_rss_candidates` hooked into existing `audiobooks.rss_sync`, `run_metadata_refresh` honoring `monitor_new_books`, `run_disk_sync` verifying `files_manifest` read-only) in `src/media_harvester/media/audiobooks/service.py` (depends on T036, T041)
- [X] T043 [US4] Add US4 endpoints (`/series`, `/wanted/missing`, `/wanted/cutoff-unmet`, `/wanted/search`, `/calendar`, `/calendar.ics` using `get_calendar_principal`, `/library/bulk-edit`, `/library/bulk-delete`) in `src/media_harvester/media/audiobooks/router.py`, hook `audiobooks_service.process_rss_candidates` into `_make_rss_handler`, and register `audiobooks.metadata_refresh` and `audiobooks.disk_sync` conditionally in `src/media_harvester/core/app.py` (depends on T042)
- [X] T044 [P] [US4] Implement `AudiobooksLibraryView` (Author, Grid, and Table browsing with filters for status, monitored, format, narrator, series, quality profile, root folder, tag, sorting, and atomic Bulk Edit / Bulk Delete modals with opt-in file move/delete checkboxes) in `frontend/src/workspaces/audiobooks/AudiobooksLibraryView.tsx`
- [X] T045 [P] [US4] Implement `SeriesView` (series progress bars, book ordering by `series_position`, narrator badges, total listening hours owned) in `frontend/src/workspaces/audiobooks/SeriesView.tsx`
- [X] T046 [P] [US4] Implement `CalendarView` (month/week/agenda modes showing cover, title, author, narrator, expected runtime, status badge, and Copy `.ics` Feed URL helper) in `frontend/src/workspaces/audiobooks/CalendarView.tsx`
- [X] T047 [P] [US4] Implement `WantedView` (Missing & Cutoff Unmet tabs with Search Selected and Search All) in `frontend/src/workspaces/audiobooks/WantedView.tsx`
- [X] T048 [US4] Wire all sub-views (`AudiobooksLibraryView`, `AuthorDetailView`, `AudiobookDetailView`, `SeriesView`, `AddAudiobookView`, `CalendarView`, `WantedView`, `LibraryImportView`, `AudiobooksQueueView`, `AudiobooksSettingsView`, plus scoped History & Blocklist) into `frontend/src/workspaces/audiobooks/index.tsx` (depends on T015–T018, T030–T031, T038–T039, T044–T047)
- [X] T049 [P] [US4] Add Series, Calendar (JSON & `.ics` with `?apikey=` log redaction), Wanted Missing/Cutoff Unmet, Bulk Edit/Delete, and background task integration tests to `tests/integration/test_audiobooks_vertical_slice.py` (depends on T043)
- [X] T050 [P] [US4] Write frontend Vitest + Testing Library tests for `AudiobooksWorkspace` (rendering violet shell, library views, edition selector, series progress, calendar, wanted, scanner preview, manual import duration override, and isolated settings) in `frontend/src/workspaces/audiobooks/__tests__/AudiobooksWorkspace.test.tsx` and confirm existing `frontend/src/App.test.tsx` passes cleanly (depends on T048)

**Checkpoint**: All 4 user stories are complete, independently verified, and fully integrated in both backend and frontend.

---

## Phase 7: Polish, Isolation & Cross-Cutting Verification

**Purpose**: Verify OpenAPI 3.1 contract compliance, full Movies + Audiobooks combined & dedicated-instance isolation, RBAC boundaries, optional PostgreSQL multi-branch migrations, static analysis, and live `quickstart.md` smoke tests.

- [X] T051 [P] Write OpenAPI 3.1 contract parity and disabled-mode `404` tests in `tests/contract/test_audiobooks_openapi_contract.py`
- [X] T052 [P] Write composable isolation, RBAC (`readonly`/`curator`/`admin`), dormant-head Alembic, combined `movies,audiobooks` vs. dedicated `movies`-only / `audiobooks`-only, and optional `@pytest.mark.postgres` multi-branch migration tests in `tests/integration/test_audiobooks_isolation.py`
- [X] T053 Run full quality gates (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` verifying isolated `dist/assets/audiobooks-*.js` chunk) and resolve any issues
- [X] T054 Execute live smoke validation scenarios from `specs/007-media-audiobooks/quickstart.md` (`audiobooks`-only, `movies`-only zero-footprint, and combined `movies,audiobooks`) and confirm zero sidecars, zero tag mutations, and full isolation

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: Starts immediately (`T001`–`T002`).
- **Phase 2 (Foundational)**: Depends on Phase 1; **BLOCKS** all User Stories (`T003`–`T009`).
- **Phase 3 (US1 — P1 MVP)**: Depends on Phase 2 (`T010`–`T018`).
- **Phase 4 (US2 — P1)**: Depends on Phase 2 + US1 service/module foundation (`T019`–`T032`); parser/audioinfo/ordering/strategy (`T019`–`T026`) can run in parallel while US1 frontend views finish.
- **Phase 5 (US3 — P2)**: Depends on Phase 2 + US2 audio/ordering utilities (`T033`–`T040`).
- **Phase 6 (US4 — P2)**: Depends on Phase 2 + US1–US3 service layer (`T041`–`T050`).
- **Phase 7 (Polish & Cross-Cutting)**: Depends on Phases 3–6 (`T051`–`T054`).

### Parallel Opportunities

```bash
# Phase 2 parallel foundation batch:
T003 (mb_per_hour sizing) | T004 (audiobooks defaults) | T005 (naming :00 fix) | T006 (register_domain_importer) | T007 (db_models.py) | T009 (schemas.py)

# Phase 3 (US1) parallel batch:
T010 (Audnexus contract tests) | T011 (metadata_provider.py) | T015 (index.tsx) | T016 (AddAudiobookView.tsx) | T017 (AuthorDetailView.tsx) | T018 (AudiobookDetailView.tsx)

# Phase 4 (US2) parallel batch:
T019 (golden corpus JSON) | T020 (parser unit tests) | T021 (audioinfo unit tests) | T022 (ordering unit tests) | T023 (parser.py) | T024 (ordering.py) | T025 (audioinfo.py) | T026 (strategy.py)

# Phase 5 (US3) parallel batch:
T033 (scanner.py) | T035 (health.py) | T038 (LibraryImportView.tsx) | T039 (AudiobooksSettingsView.tsx)

# Phase 6 (US4) parallel batch:
T041 (calendar.py) | T044 (AudiobooksLibraryView.tsx) | T045 (SeriesView.tsx) | T046 (CalendarView.tsx) | T047 (WantedView.tsx)

# Phase 7 parallel verification batch:
T051 (OpenAPI contract tests) | T052 (Isolation, RBAC & Postgres tests)
```

---

## Implementation Strategy

### MVP First (User Story 1 + User Story 2)
1. Complete **Phase 1 (Setup)** + **Phase 2 (Foundational)**.
2. Complete **Phase 3 (US1)** → validates zero-key Audnexus/Audible/OpenLibrary metadata, Author→Audiobook→Edition hierarchy, monitor modes, and violet UI workspace.
3. Complete **Phase 4 (US2)** → delivers the complete end-to-end Grab → Duration-Verified Atomic Import loop across single `.m4b` and multi-file `.mp3` audiobooks.

### Full M1 Dual-Media Delivery (User Stories 3 & 4 + Isolation Gate)
4. Complete **Phase 5 (US3)** → adds 2-step read-only Library Import Scanner, Organize/Rename, and isolated Audiobooks Settings.
5. Complete **Phase 6 (US4)** → adds Series continuity, Calendar + `.ics`, Wanted batch search, Bulk Edit/Delete, background jobs, and frontend Vitest coverage.
6. Complete **Phase 7 (Polish)** → locks in OpenAPI contract tests, Movies+Audiobooks isolation, RBAC, static checks, and live smoke validation.
