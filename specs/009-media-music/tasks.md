---

description: "Dependency-ordered implementation task list for Feature 009: Music Media Module (Lidarr Parity)"
---

# Tasks: Music Media Module (`009-media-music`)

**Input**: Design documents from `/specs/009-media-music/`  
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/music-api.md](./contracts/music-api.md), [contracts/musicbrainz-provider.md](./contracts/musicbrainz-provider.md), [quickstart.md](./quickstart.md)

**Tests**: Automated unit, golden-corpus parser (`>= 120` cases, `>= 96%` accuracy), MusicBrainz HTTP contract, SQLite/PostgreSQL migration, isolation, end-to-end, and frontend workspace tests are REQUIRED by `SC-001`–`SC-005` and Constitution Principle VII and are included per user story.

**Organization**: Tasks are grouped by user story (`US1`–`US4`) in priority order so each increment is independently testable and verifiable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Maps task to its User Story (`[US1]`, `[US2]`, `[US3]`, `[US4]`); omitted in Setup, Foundational, and Polish phases
- Every task includes exact repository-relative file paths

---

## Phase 1: Setup (Shared Infrastructure & Core Defaults)

**Purpose**: Establish Music's starter quality definitions/profiles, isolated Music indexer categories, optional MusicBrainz indexer query support, and module package skeleton without affecting disabled instances.

- [X] T001 Expand Music starter quality definitions to all 11 tiers (`mp3_192`, `ogg_vorbis`, `mp3_v2`, `aac_256`, `mp3_v0`, `mp3_320`, `flac_16bit`, `alac`, `ape`, `wav`, `flac_24bit`) preserving existing 4 IDs and seed 3 starter Music quality profiles (`Lossless`, `Standard MP3`, `Any`) in `src/media_harvester/core/decisions/defaults.py`
- [X] T002 [P] Update `DEFAULT_MEDIA_CATEGORIES["music"]` to `["3000", "3010", "3040"]` in `src/media_harvester/core/indexers/models.py`
- [X] T003 [P] Add optional MusicBrainz ID (`mbid`/`musicbrainz`) parameter passthrough when music indexer caps advertise it in `src/media_harvester/core/indexers/nab.py`
- [X] T004 [P] Create Music module migrations directory and package initializer in `src/media_harvester/media/music/__init__.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Database schema, Alembic migration, Pydantic DTOs, shared domain engines (Metadata Profile rules, Naming engine, Health Check), and `MusicMediaModule` / `core/app.py` opt-in lifecycle wiring that ALL four user stories depend on.

**⚠️ CRITICAL**: Complete all Phase 2 tasks before starting any User Story phase.

- [X] T005 Implement all 8 SQLAlchemy 2.x ORM models (`MusicRootFolder`, `MusicMetadataProfile`, `MusicSettings`, `MusicArtist`, `MusicAlbum`, `MusicAlbumRelease`, `MusicTrackFile`, `MusicTrack`) with nullable MusicBrainz IDs (`Q5`) and non-circular FKs in `src/media_harvester/media/music/db_models.py`
- [X] T006 Create isolated Music Alembic migration (`revision = "music_0001_initial"`, `branch_labels = ("music",)`, SQLite + PostgreSQL compatible, ordered table creation) in `src/media_harvester/media/music/migrations/music_0001_initial.py`
- [X] T007 [P] Define Pydantic v2 request/response schemas for artists, discography, albums, releases, tracks, track files, metadata profiles, root folders, settings, search, interactive search, grab, manual import (`Q1`/`Q2`/`Q5`), library import scan/commit, organize preview/apply, calendar, wanted, and bulk edit in `src/media_harvester/media/music/schemas.py`
- [X] T008 [P] Implement Metadata Profile evaluation (`Standard (Album + EP)`, `Studio Albums Only`, `All Releases`), Artist monitoring policies (`all`, `future`, `missing`, `existing`, `first`, `latest`, `none`), and unowned-album retroactivity helper (`Q3`) in `src/media_harvester/media/music/monitoring.py`
- [X] T009 [P] Implement Music 5-template Naming Engine (`artist_folder_format`, `album_folder_format`, `standard_track_format`, `multi_disc_track_format`, `various_artists_track_format`) with Q4 single-disc/multi-disc/Various-Artists precedence, illegal-character sanitization, companion allowlist validation (strictly rejecting `.nfo`/artwork/executables), and 4-scenario dry-run preview in `src/media_harvester/media/music/naming.py`
- [X] T010 [P] Implement `MusicHealthCheck` verifying Music Root Folder accessibility and MusicBrainz provider readiness in `src/media_harvester/media/music/health.py`
- [X] T011 Implement `MusicMediaModule(FoundationalMediaModule)` wiring migrations path, `MusicMediaParser`, `MusicImportStrategy`, `MusicBrainzMetadataProviderPlugin`, and stripping scaffold `POST /manual-import` before mounting `build_music_router()` in `src/media_harvester/media/music/module.py`
- [X] T012 Wire `MusicService`, `import_service.register_domain_importer("music", ...)`, failed-download fallback listener, Music RSS Sync candidate evaluation hook, scheduled jobs (`music.metadata_refresh`, `music.disk_sync`), and `MusicHealthCheck` strictly inside `if module_registry.is_enabled("music"):` in `src/media_harvester/core/app.py`

**Checkpoint**: Foundation complete — Music boots cleanly in `music`-only mode with isolated schema and zero footprint when disabled.

---

## Phase 3: User Story 1 - Search Metadata, Add & Monitor Artists with Metadata Profiles (Priority: P1) 🎯 MVP

**Goal**: Enable searching MusicBrainz (zero API key, polite `1 req/sec` default rate limit, custom mirror URL, internal-only Cover Art Archive cache), managing Music Root Folders and Metadata Profiles (with Q3 unowned-album retroactivity), adding artists with full 4-level discography (`Artist -> Album -> Album Release -> Track`), browsing Artist Detail grouped by release type, and switching Album Release editions in Album Detail.

**Independent Test**: Boot in `music`-only mode, search an artist via mocked MusicBrainz transport, add artist with `Standard (Album + EP)` and `Lossless`, confirm Studio Albums & EPs are monitored while Singles/Live/Compilations are unmonitored, switch Metadata Profile to `Studio Albums Only` and verify unowned EPs unmonitor while owned albums stay untouched, switch Album Release editions in Album Detail, and verify cover art is cached strictly under `<data_dir>/cache/music/artwork/` with zero files in Music Root Folders.

### Contract Tests for User Story 1

- [X] T013 [P] [US1] Write contract tests covering `MusicBrainzMetadataProviderPlugin` compliance (`assert_plugin_contract_compliance`), artist/album search, discography + multi-edition release/tracklist retrieval, canonical `Various Artists` MBID, configurable `1 req/sec` rate-limit enforcement, live custom mirror URL switching, and internal-only Cover Art Archive caching in `tests/contract/test_musicbrainz_contract.py`

### Backend Implementation for User Story 1

- [X] T014 [US1] Implement `MusicBrainzMetadataProviderPlugin` (`MusicBrainzConfig`, async monotonic rate limiter, WS/2 artist/release-group/release+media+recording queries, Cover Art Archive fetcher, canonical Various Artists UUID `89ad4ac3-39f7-470e-963a-56509c546377`) in `src/media_harvester/media/music/metadata_providers.py`
- [X] T015 [US1] Implement US1 workflows in `MusicService`: idempotent seeding of default zero-key `musicbrainz` plugin instance + 3 Metadata Profiles + default `music_settings`, MusicBrainz search with `already_in_library` detection, internal-only artwork caching (`<data_dir>/cache/music/artwork/`), Music Root Folder CRUD, Metadata Profile CRUD with Q3 unowned-album retroactivity, Artist Add/List/Detail/Edit/Delete/Refresh (skipping `is_local_unlinked` artists on refresh), and Album Detail / Monitor Toggle / Edition Switch in `src/media_harvester/media/music/service.py`
- [X] T016 [US1] Expose US1 `/api/v1/music/*` endpoints (`/search`, `/artwork/{kind}/{key}`, `/artists`, `/artists/{artist_id}`, `/artists/{artist_id}/refresh`, `/albums/{album_id}`, `/metadata-profiles`, `/metadata-profiles/{profile_id}`, `/root-folders`, `/root-folders/{folder_id}`) with RBAC enforcement in `src/media_harvester/media/music/router.py`

### Frontend Implementation for User Story 1

- [X] T017 [P] [US1] Create typed Music workspace API client (`/api/v1/music/*` methods and DTO interfaces) in `frontend/src/workspaces/music/api.ts`
- [X] T018 [P] [US1] Implement `AddArtistView` (zero-key MusicBrainz Artist & Album search, disambiguation, genres, cached cover preview, `already_in_library` badge, Root Folder / Quality Profile / Metadata Profile / Monitor Policy selectors) in `frontend/src/workspaces/music/AddArtistView.tsx`
- [X] T019 [P] [US1] Implement `ArtistLibraryView` (Poster Grid and Table toggle, search/filter/sort controls, completion counts) in `frontend/src/workspaces/music/ArtistLibraryView.tsx`
- [X] T020 [P] [US1] Implement `ArtistDetailView` (discography grouped by `Albums`, `EPs`, `Singles`, `Compilations`, `Live`, `Soundtracks`, `Other`; monitoring toggles; Refresh, Edit, safe Delete) in `frontend/src/workspaces/music/ArtistDetailView.tsx`
- [X] T021 [P] [US1] Implement `AlbumDetailView` (Album Release edition selector, per-disc tracklist with durations, per-track artist credits, probed quality badges, and album History panel) in `frontend/src/workspaces/music/AlbumDetailView.tsx`
- [X] T022 [US1] Replace scaffold `MusicWorkspace` with full lazy-loaded emerald (`#10b981`) Music workspace shell and navigation tabs in `frontend/src/workspaces/music/index.tsx`

**Checkpoint**: User Story 1 (MVP) is complete and independently testable end-to-end.

---

## Phase 4: User Story 2 - Search, Grab & Read-Only Tag-Verified Album Import (Priority: P1)

**Goal**: Deliver 11-tier Music release parsing (`>= 120` corpus, `>= 96%` accuracy), Music indexer search/RSS evaluation/grab under isolated categories (`3000`/`3010`/`3040` and `harvester-music`), strictly read-only `mutagen` audio & tag probing in `asyncio.to_thread()`, weighted Album Release edition matching, Q1 fake/transcode & profile quality verification, Q2 incomplete-album blocking + audited Manual Import `Import Partial Album` override, byte-identical torrent hardlinks, atomic all-or-nothing album upgrades via recycle bin, allowlisted companion file preservation, and failed-download fallback.

**Independent Test**: Run automated Music-only tests verifying (a) 12-track lossless FLAC album hardlinked with identical SHA-256 hashes and zero tag mutations/sidecars, (b) weighted edition matcher selecting 12-track Deluxe over 10-track Standard, (c) fake lossy-as-lossless blocked as `Quality Mismatch` while profile-allowed 16-bit FLAC advertised as 24-bit imports with true probed quality, (d) incomplete album blocked as `Incomplete Album` and resolvable via Manual Import edition switch or audited `Import Partial Album` override, (e) atomic upgrade from MP3-320 to FLAC replacing old tracks via recycle bin with zero hybrid folders, and (f) failed download blocklist + fallback grab.

### Unit Tests & Golden Corpus for User Story 2

- [X] T023 [P] [US2] Create golden regression corpus of at least 120 real-world music release names (all 11 quality tiers, 24bit/96kHz, WEB/CD/Vinyl/SACD, Deluxe/Remaster/Bonus, 2CD/3xCD/Vinyl multi-disc, VA compilations, scene & private tracker formats) in `tests/fixtures/music_parser_corpus.json`
- [X] T024 [P] [US2] Write unit tests validating `MusicMediaParser` achieves `>= 96%` accuracy across `tests/fixtures/music_parser_corpus.json` (`SC-001`) plus edge-case release parsing assertions in `tests/unit/test_music_parser.py`
- [X] T025 [P] [US2] Write unit tests for strictly read-only `mutagen` audio/tag probing (FLAC 16-bit/24-bit, MP3 CBR/V0/V2/192, M4A ALAC vs AAC, OGG, WAV, corrupt/unreadable files) asserting byte-identical SHA-256 hashes before and after probing in `tests/unit/test_music_audio_probe.py`
- [X] T026 [P] [US2] Write unit tests for weighted `AlbumRelease` edition scoring, Q1 `Quality Mismatch` (fake lossy-as-lossless blocked, profile-disallowed/downgrade blocked, profile-allowed 16-bit vs 24-bit lossless accepted with real probed quality), and Q2 `Incomplete Album` blocking + `allow_partial_import` override in `tests/unit/test_music_matcher.py`

### Backend Implementation for User Story 2

- [X] T027 [P] [US2] Implement `MusicMediaParser(MediaParser)` extracting artist, album, year, 11 audio quality tiers, bit depth/sample rate, source (`WEB`/`CD`/`Vinyl`/`SACD`), edition tags, multi-disc hints, Various Artists indicator, and release group in `src/media_harvester/media/music/parser.py`
- [X] T028 [P] [US2] Implement strictly read-only `AudioProbe` (`mutagen` inside `asyncio.to_thread()` with bounded semaphore, never calling `.save()`) extracting real codec/bitrate/sample-rate/bit-depth/duration/lossless flag, embedded ID3/Vorbis/MP4/MusicBrainz tags, canonical quality tier mapping, and `UnreadableAudioError` handling in `src/media_harvester/media/music/audio_probe.py`
- [X] T029 [P] [US2] Implement `MusicImportStrategy(ImportStrategy)` classifying audio files, rejecting junk/samples/suspicious files, and preserving only administrator-allowlisted pre-existing companion files (`.lrc`, `.cue`, `.log`; strictly excluding `.nfo`/artwork) in `src/media_harvester/media/music/strategy.py`
- [X] T030 [US2] Implement `MusicEditionMatcher` (weighted scoring by MBID bonus, track count, disc count, normalized title similarity, duration similarity) plus Q1 real-probed quality validator and Q2 completeness validator in `src/media_harvester/media/music/matcher.py`
- [X] T031 [US2] Implement US2 workflows in `MusicService`: Artist & Album automatic search, interactive search, grab under `harvester-music`, Music RSS Sync candidate evaluation, failed-download blocklist + fallback search, `import_completed_download` (atomic staging, byte-identical torrent hardlink / usenet atomic move, all-or-nothing upgrade replacing superseded tracks via Music recycle bin, optional allowlisted companions), and `manual_import` (supporting edition switching, `allow_partial_import` override with History audit note, and quality override) in `src/media_harvester/media/music/service.py`
- [X] T032 [US2] Expose US2 endpoints (`/artists/{artist_id}/search`, `/albums/{album_id}/search`, `/albums/{album_id}/interactive-search`, `/albums/{album_id}/grab`, `/albums/{album_id}/files/{track_file_id}`, `/manual-import`) with RBAC enforcement in `src/media_harvester/media/music/router.py`

### Frontend Implementation for User Story 2

- [X] T033 [P] [US2] Implement `MusicQueueView` displaying active/blocked Music downloads (`Quality Mismatch`, `Incomplete Album`, `Unreadable Audio File`) with blocklist+retry and Manual Import modal (edition selector, track mapping preview, `Import Partial Album` checkbox) in `frontend/src/workspaces/music/MusicQueueView.tsx`
- [X] T034 [US2] Integrate Interactive Search modal, candidate scoring/rejection badges, one-click Grab, and Track File delete controls into `frontend/src/workspaces/music/AlbumDetailView.tsx` and wire Queue tab into `frontend/src/workspaces/music/index.tsx`

**Checkpoint**: Full Add → Search → Evaluate → Grab → Download Track → Read-Only Tag/Quality Verify → Atomic Import/Upgrade loop works independently in Music-only mode.

---

## Phase 5: User Story 3 - Multi-Disc Albums, Various Artists Compilations & Two-Step Read-Only Library Scan (Priority: P2)

**Goal**: Support clean multi-disc and `Various Artists` organization (including multi-disc `Various Artists` compilations per Clarification Q4), a strictly read-only two-step Library Import Scanner (with Step 1 unmatched picker and Step 2 opt-in local tag-derived registration per Clarification Q5), explicit Organize/Rename preview & apply, and periodic `music.disk_sync` vanished-track detection.

**Independent Test**: Run the two-step read-only Library Import Scanner on a fixture Music Root Folder containing (a) a single-disc album with messy filenames and clean tags, (b) a 2-disc album (`Disc 1`/`Disc 2`), (c) a `Various Artists` compilation, and (d) an unmatched local indie album; confirm `>= 95%` grouping accuracy and zero disk/tag writes during Step 1 & Step 2, register confirmed + opt-in local matches, preview & apply Organize/Rename verifying Q4 layouts, delete a track file externally and run `music.disk_sync` verifying clean orphan removal.

### Unit Tests for User Story 3

- [X] T035 [P] [US3] Write unit tests verifying Q3 Metadata Profile unowned-album retroactivity, Q4 single-disc / multi-disc / single-disc VA / multi-disc VA naming precedence & illegal-character sanitization, and companion allowlist rejection of `.nfo`/artwork/executables in `tests/unit/test_music_naming_monitoring.py`

### Backend Implementation for User Story 3

- [X] T036 [US3] Implement strictly read-only `MusicLibraryScanner` inspecting existing Music Root Folders via `AudioProbe` + directory grouping, detecting multi-disc sets and `Various Artists` compilations, proposing MusicBrainz matches, and flagging unmatched folders cleanly without disk or DB mutations in `src/media_harvester/media/music/scanner.py`
- [X] T037 [US3] Implement US3 workflows in `MusicService`: `scan_library_import` (Step 1), `commit_library_import` (Step 2 supporting both MusicBrainz-matched and explicit opt-in `import_as_local=True` tag-derived Artist/Album/Release/Track records with nullable MBIDs per Q5, leaving existing files untouched on disk), `preview_organize` & `apply_organize` (Artist/Album scope using Q4 naming precedence), and `run_disk_sync` (removing orphaned `TrackFile` rows when files vanish from disk) in `src/media_harvester/media/music/service.py`
- [X] T038 [US3] Expose US3 endpoints (`/library-import/scan`, `/library-import/commit`, `/organize/preview`, `/organize/apply`) with RBAC enforcement in `src/media_harvester/media/music/router.py`

### Frontend Implementation for User Story 3

- [X] T039 [P] [US3] Implement `LibraryImportView` (Step 1 root folder scan preview showing proposed MusicBrainz matches, probed formats, track counts, and unmatched folders with manual MusicBrainz search picker + explicit `Import as Local Unlinked Album` opt-in toggle; Step 2 commit confirmation) in `frontend/src/workspaces/music/LibraryImportView.tsx`
- [X] T040 [US3] Add Organize/Rename dry-run preview & apply modal to `frontend/src/workspaces/music/ArtistDetailView.tsx` and wire Library Import tab into `frontend/src/workspaces/music/index.tsx`

**Checkpoint**: Existing multi-disc, Various Artists, and local indie collections onboard safely read-only and rename deterministically.

---

## Phase 6: User Story 4 - Dedicated Music Release Calendar, Wanted Views, Bulk Management & Isolated Music Settings (Priority: P2)

**Goal**: Deliver the Music Release Calendar (with RFC 5545 `.ics` feed and API-key log redaction), Wanted views (Missing Albums and Cutoff Unmet Albums with batch search), atomic Bulk Edit (`< 2s` for 100 artists) & Bulk Delete, and comprehensive isolated Music Settings (Root Folders, Metadata Profiles, Quality Definitions/Profiles, 5 Naming Templates with live 4-example preview, Companion Allowlist, and MusicBrainz mirror/rate-limit configuration).

**Independent Test**: Populate monitored artists with upcoming, missing, and cutoff-unmet albums; verify Calendar JSON filters & `.ics` export, Wanted Missing & Cutoff Unmet batch searches, atomic Bulk Edit across 100 artists completing in `< 2s` (verifying Q3 unowned re-evaluation when Metadata Profile changes and zero file moves unless opted in), and edit every Music Settings section confirming zero leakage into Movies, Audiobooks, or TV Series settings.

### Backend Implementation for User Story 4

- [X] T041 [P] [US4] Implement Music Release Calendar query builder and RFC 5545 iCalendar (`.ics`) serializer (`status` derivation: `unreleased`, `downloading`, `owned`, `partial`, `missing`) in `src/media_harvester/media/music/calendar.py`
- [X] T042 [US4] Implement US4 workflows in `MusicService`: Calendar + `.ics` generation, Wanted Missing & Wanted Cutoff Unmet queries + batch search, atomic Bulk Edit (including Q3 unowned retroactivity on Metadata Profile change and opt-in file move on Root Folder change) & Bulk Delete, and isolated Music Settings (`music_settings`) GET/PATCH + 4-scenario live Naming Preview in `src/media_harvester/media/music/service.py`
- [X] T043 [US4] Expose US4 endpoints (`/calendar`, `/calendar.ics` via `require_calendar_access("music")`, `/wanted/missing`, `/wanted/cutoff-unmet`, `/wanted/search`, `/artists/bulk-edit`, `/artists/bulk-delete`, `/settings`, `/naming/preview`) with RBAC enforcement in `src/media_harvester/media/music/router.py`

### Frontend Implementation for User Story 4

- [X] T044 [P] [US4] Implement `CalendarView` (monitored/release-type filters, status badges, copyable `.ics` subscription URL) in `frontend/src/workspaces/music/CalendarView.tsx`
- [X] T045 [P] [US4] Implement `WantedView` (`Missing Albums` and `Cutoff Unmet` tabs with row selection and `Search Selected` / `Search All` actions) in `frontend/src/workspaces/music/WantedView.tsx`
- [X] T046 [P] [US4] Implement `MusicSettingsView` (Music Root Folders, Metadata Profiles editor, Quality Definitions/Profiles, 5 Naming Templates with live 4-scenario dry-run preview, Companion Release-File Allowlist, and MusicBrainz mirror URL & rate-limit settings) in `frontend/src/workspaces/music/MusicSettingsView.tsx`
- [X] T047 [US4] Add multi-select checkboxes and atomic Bulk Edit / Bulk Delete toolbar to `frontend/src/workspaces/music/ArtistLibraryView.tsx` and wire Calendar, Wanted, History, Blocklist, and Settings tabs into `frontend/src/workspaces/music/index.tsx`

**Checkpoint**: All four user stories (US1–US4) are functionally complete across backend and frontend.

---

## Phase 7: Polish, End-to-End Verification & Cross-Cutting Isolation

**Purpose**: Verify full vertical-slice E2E behavior, zero disabled-mode footprint, 4-domain combined isolation, RBAC enforcement, SQLite/PostgreSQL migration compatibility, frontend Vitest coverage, lazy bundle isolation, and all static/runtime gates from `quickstart.md`.

- [X] T048 [P] Write comprehensive Music-only E2E integration test suite (`tests/integration/test_music_e2e.py`) covering: Add Artist with Metadata Profile + Q3 retroactivity, 12-track lossless FLAC hardlink import with byte-identical SHA-256 & zero `.nfo`/cover sidecars & zero tag mutations, 2-disc MP3 import, `Various Artists` compilation import (single & multi-disc), weighted edition selection (12-track Deluxe vs 10-track Standard), Q1 fake lossy-as-lossless `Quality Mismatch` block vs profile-allowed 16-bit FLAC auto-import, Q2 `Incomplete Album` block + Manual Import audited `Import Partial Album` override, atomic MP3→FLAC upgrade via recycle bin with zero hybrid folders, failed-download blocklist + fallback search, 2-step read-only Library Import Scan including Q5 opt-in local tag-derived album, Organize/Rename preview & apply, Calendar JSON & `.ics` API-key redaction, Wanted Missing/Cutoff Unmet batch search, atomic Bulk Edit across 100 artists in `< 2s` (`SC-005`), and `music.disk_sync` vanished-track removal
- [X] T049 [P] Write isolation, RBAC & migration integration test suite (`tests/integration/test_music_isolation.py`) verifying: 0% Music footprint when disabled (`404` on `/api/v1/music/*`, zero `music_*` tables, zero `musicbrainz` plugin, zero Music jobs/seeds), 100% isolation in combined `movies,audiobooks,tv,music` mode, zero cross-domain Python imports from `media.movies`/`media.audiobooks`/`media.tv`, RBAC role matrix (`readonly`, `music`-scoped `curator`, `admin`), and SQLite + optional PostgreSQL (`@pytest.mark.postgres`) Alembic upgrade/downgrade
- [X] T050 [P] Write frontend Music workspace unit tests (`frontend/src/workspaces/music/__tests__/MusicWorkspace.test.tsx`) verifying emerald Music workspace rendering, tab navigation, Bulk Edit/Metadata Profile/Naming Preview interactions, and zero imports from sibling media workspaces
- [X] T051 Run all verification gates from `specs/009-media-music/quickstart.md` (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` verifying isolated `music-*.js` lazy chunk, plus live smoke Scenarios A, B, and C) and resolve any findings

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup: T001–T004)**: No dependencies — start immediately.
- **Phase 2 (Foundational: T005–T012)**: Depends on Phase 1 — BLOCKS all User Story phases.
- **Phase 3 (US1, P1 🎯 MVP: T013–T022)**: Depends on Phase 2.
- **Phase 4 (US2, P1: T023–T034)**: Depends on Phase 2 (and US1 `service.py`/`router.py` structure for seamless integration).
- **Phase 5 (US3, P2: T035–T040)**: Depends on Phase 2 + US2 `audio_probe.py` (for read-only scanning).
- **Phase 6 (US4, P2: T041–T047)**: Depends on Phase 2 + US1 Artist/Album models & API shell.
- **Phase 7 (Polish & Verification: T048–T051)**: Depends on US1–US4 completion.

### Parallel Opportunities

- **Phase 1**: `T002`, `T003`, `T004` run in parallel alongside `T001`.
- **Phase 2**: `T007`, `T008`, `T009`, `T010` run in parallel right after `T005`.
- **US1**: `T013` runs in parallel with `T014`; frontend views `T017`, `T018`, `T019`, `T020`, `T021` run in parallel once `schemas.py` / `contracts/music-api.md` are locked.
- **US2**: `T023`, `T024`, `T025`, `T026` (tests/corpus) and `T027`, `T028`, `T029` (parser/probe/strategy) run in parallel across independent files.
- **US3**: `T035` and `T039` run in parallel with `T036`.
- **US4**: `T041`, `T044`, `T045`, `T046` run in parallel across independent backend/frontend files.
- **Phase 7**: `T048`, `T049`, `T050` run in parallel before final verification gate `T051`.

### Parallel Example: User Story 2

```bash
# Run independent US2 modules & test suites concurrently:
Task T023: Create 120+ golden corpus in tests/fixtures/music_parser_corpus.json
Task T027: Implement MusicMediaParser in src/media_harvester/media/music/parser.py
Task T028: Implement read-only AudioProbe in src/media_harvester/media/music/audio_probe.py
Task T029: Implement MusicImportStrategy in src/media_harvester/media/music/strategy.py
```

---

## Implementation Strategy

### MVP First (Phase 1 + Phase 2 + User Story 1)
1. Complete Phase 1 (Setup) + Phase 2 (Foundational schema, migrations, monitoring/naming engines, module/app hooks).
2. Complete Phase 3 (US1: Zero-key MusicBrainz provider + contract tests + Artist/Album/Metadata Profile/Root Folder APIs + core emerald Music workspace views).
3. Validate US1 independently (music-only boot, artist add with Metadata Profile, edition switch, internal-only artwork cache, 0% disabled footprint).

### Incremental Delivery
1. **MVP (`US1`)**: Search MusicBrainz, add/monitor artists with Metadata Profiles, browse grouped discography & editions.
2. **Core Automation (`US2`)**: 11-tier parser, search/grab, read-only `mutagen` probing, weighted edition match, Q1/Q2 guards, atomic hardlink import & upgrade, Queue/Manual Import UI.
3. **Existing Library Onboarding (`US3`)**: Multi-disc & Various Artists Q4 naming, 2-step read-only Library Import Scanner (+ Q5 local opt-in), Organize/Rename, Disk Sync.
4. **Ongoing Collection Management (`US4`)**: Release Calendar + `.ics`, Wanted Missing/Cutoff Unmet batch search, atomic Bulk Edit (<2s), isolated Music Settings.
5. **Final Gate (`Phase 7`)**: Full E2E, isolation, RBAC, migration, frontend tests, and live smoke verification.
