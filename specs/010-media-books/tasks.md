---

description: "Actionable, dependency-ordered implementation tasks for Feature 010: Books (eBooks) Media Module"
---

# Tasks: Books (eBooks) Media Module (`010-media-books`)

**Input**: Design documents from `/specs/010-media-books/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/books-api.md](contracts/books-api.md), [quickstart.md](quickstart.md)

**Tests**: Explicitly required by Constitution Principle VII and `spec.md` (`SC-001`–`SC-008`) — includes 120+ golden parser corpus (`>= 96%` accuracy, `100%` audiobook rejection), read-only probe SHA-256 immutability tests, mocked-HTTP contract tests for all 3 Book Metadata Providers, SQLite/PostgreSQL migration tests, disabled-mode isolation tests, full Books-only E2E grab-to-import integration tests, and frontend Vitest workspace tests.

**Organization**: Grouped by User Story (`US1`–`US4`) in priority order so each increment is independently implementable and testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) — omitted for Setup, Foundational, and Polish phases
- Exact file paths included in every task description

---

## Phase 1: Setup (Shared Dependencies & Core Decision Hooks)

**Purpose**: Install pure-Python PDF metadata dependency and add minimal, backward-compatible core Decision Engine extensions for Books quality tiers and strict language filtering.

- [X] T001 Add `pypdf>=5.0,<7` dependency and sync environment in `pyproject.toml`
- [X] T002 [P] Expand Books starter quality definitions (10 tiers in `total_mb`: `txt_rtf`, `djvu`, `pdf`, `fb2`, `mobi`, `azw3`, `kepub`, `epub`, `cbr`, `cbz`), 4 starter Books quality profiles (`eBook Preferred` default, `Kindle Preferred`, `Comics/Graphic Novels`, `Any eBook`), Books starter naming config, and Books allowed extensions in `src/media_harvester/core/decisions/defaults.py`
- [X] T003 [P] Add optional `allowed_languages: list[str]` field to `DecisionContext` in `src/media_harvester/core/decisions/models.py` and backward-compatible `LanguageAllowedSpecification` (no-op when `allowed_languages` is empty; allows untagged per Q3; rejects explicit mismatches with `LANGUAGE_NOT_ALLOWED` and `"Language {lang} not allowed by Books profile"`) in `src/media_harvester/core/decisions/specifications.py`

---

## Phase 2: Foundational (Blocking Prerequisites for All User Stories)

**Purpose**: Establish the isolated `books_*` database schema, Alembic migration branch, shared Pydantic schemas, naming engine, metadata-profile rule engine, health check, and conditional module/runtime bootstrap.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Create 8 isolated SQLAlchemy 2.x async ORM models (`BookRootFolderRow`, `BookMetadataProfileRow`, `BooksNamingConfigRow`, `BookAuthorRow`, `BookSeriesRow`, `BookRow`, `BookEditionRow`, `BookFileRow`) in `src/media_harvester/media/books/db_models.py`
- [X] T005 Create isolated Alembic migration branch `books_0001_initial` (SQLite WAL + PostgreSQL 16+ compatible) in `src/media_harvester/media/books/migrations/books_0001_initial.py`
- [X] T006 [P] Define strict Pydantic v2 API request/response schemas (Authors, Series, Books, Editions, BookFiles, BookMetadataProfiles, NamingConfig + Preview, ManualImport, LibraryImport Scan/Commit, Organize Preview/Apply, Calendar, Wanted, Bulk Edit/Delete) in `src/media_harvester/media/books/schemas.py`
- [X] T007 [P] Implement Books naming template renderer (`BooksNamingEngine`: hierarchical Author/Series/Book, standalone series-block collapsing, `flat_folder_mode` drop-in layout, `{Author Name}`, `{Author SortName}`, `{Book Title}`, `{Book Series}`, `{Book SeriesPosition}`, `{Release Year}`, `{Edition}`, `{ISBN}`, `{Format}`, `{Language}`, illegal-character sanitization, dry-run preview, and forbidden sidecar guardrails) in `src/media_harvester/media/books/naming.py`
- [X] T008 [P] Implement Book Metadata Profile evaluation, ISBN-10/ISBN-13 normalization & edition completeness scoring, study-guide/summary filtering, and immediate unowned-book re-evaluation helper (Q4) in `src/media_harvester/media/books/monitoring.py`
- [X] T009 [P] Implement `BooksHealthCheck` (verifying Books root folders, active metadata provider availability, and Books import readiness) in `src/media_harvester/media/books/health.py`
- [X] T010 Implement `BooksMediaModule` shell in `src/media_harvester/media/books/module.py` registering `books_0001_initial` migrations path and custom `/api/v1/books/*` router mount (stripping scaffold `POST /manual-import` and `POST /naming/preview`), then attach the 3 built-in metadata provider plugins (after `T014`), `BooksMediaParser` (after `T024`), and `BooksImportStrategy` (after `T026`)
- [X] T011 Conditionally bootstrap `BooksService` (after `T015`), register `books` domain importer, failed-download fallback search listener, `BooksHealthCheck`, starter Books `BookMetadataProfile` & `BooksNamingConfig` seeding, and periodic `books_disk_sync` job strictly when `books` is enabled in `src/media_harvester/core/app.py`

**Checkpoint**: Books database branch, module registration, schemas, naming, monitoring rules, and zero-footprint disabled-mode gating are complete.

---

## Phase 3: User Story 1 - Search Metadata, Add & Monitor Authors, Books, Series & Editions (Priority: P1) 🎯 MVP

**Goal**: Deliver zero-key OpenLibrary + optional Hardcover and Google Books metadata providers with priority fallback, internal UI cover artwork caching, Author/Series/Book/Edition CRUD, Book Metadata Profile management with unowned-book re-evaluation, and the core terracotta Books UI workspace.

**Independent Test**: Boot in Books-only mode, search by author, book title, and ISBN via mocked OpenLibrary/Hardcover/Google Books providers, add an author monitoring a specific series with `eBook Preferred` and `Standard English`, inspect Author Detail grouped by Series and Chronological Publication Date, switch a book's selected edition, and confirm covers cache strictly under `<data_dir>/cache/books/covers/` with zero files written to Books root folders.

### Tests for User Story 1 ⚠️

- [X] T012 [P] [US1] Write mocked-HTTP contract tests for `OpenLibraryMetadataProviderPlugin`, `HardcoverMetadataProviderPlugin`, and `GoogleBooksMetadataProviderPlugin` (ISBN/title/author lookup, series/editions deduplication, secret redaction, rate limits, priority fallback) in `tests/contract/test_books_metadata_providers.py`
- [X] T013 [P] [US1] Write unit tests for ISBN-10/ISBN-13 normalization, edition completeness deduplication, summary/study-guide filtering, and `BookMetadataProfile` unowned-book re-evaluation (Q4) in `tests/unit/books/test_books_monitoring.py`

### Implementation for User Story 1

- [X] T014 [US1] Implement `OpenLibraryMetadataProviderPlugin` (zero-key default), `HardcoverMetadataProviderPlugin` (optional `api_token` secret), and `GoogleBooksMetadataProviderPlugin` (optional `api_key` secret) with ISBN normalization, edition deduplication, and internal cover cache helpers in `src/media_harvester/media/books/metadata_providers.py`
- [X] T015 [US1] Implement `BooksService` core catalog & curation methods (priority-ordered provider lookup with automatic fallback Q1, internal cover artwork cache retrieval, Root Folder CRUD with live free space, `BookMetadataProfile` CRUD + immediate unowned-book re-evaluation Q4, Author/Book/Series add with monitor policies, Author/Book/Edition CRUD & edition switching, Refresh Metadata, and safe non-destructive Delete) in `src/media_harvester/media/books/service.py`
- [X] T016 [US1] Implement US1 FastAPI endpoints (`/lookup`, `/artwork/{cache_key}`, `/root-folders`, `/metadata-profiles`, `/authors`, `/authors/{id}`, `/authors/{id}/refresh`, `/books`, `/books/{id}`, `/series/{id}`) with strict RBAC enforcement (`readonly` / `books` `curator` / `admin`) in `src/media_harvester/media/books/router.py`
- [X] T017 [P] [US1] Create typed Books frontend API client covering all `/api/v1/books/*` endpoints in `frontend/src/workspaces/books/api.ts`
- [X] T018 [P] [US1] Implement terracotta (`#ea580c`) lazy-loaded `BooksWorkspace` shell and navigation tabs in `frontend/src/workspaces/books/index.tsx`
- [X] T019 [P] [US1] Build `AddBookView` (unified Author/Book/ISBN search with ISBN auto-detection, cover preview, monitor policy, Root Folder, Quality Profile, Book Metadata Profile, Search on Add) in `frontend/src/workspaces/books/AddBookView.tsx`
- [X] T020 [P] [US1] Build `AuthorLibraryView` (Grid & Table with filters/sorting) in `frontend/src/workspaces/books/AuthorLibraryView.tsx` and `BookShelfView` (Book/Shelf Grid with format/language/status badges) in `frontend/src/workspaces/books/BookShelfView.tsx`
- [X] T021 [P] [US1] Build `AuthorDetailView` (toggleable **By Series** ordered by `series_position_num` vs. **Chronological Publication Date**, Refresh, Edit, Organize, Safe Delete) in `frontend/src/workspaces/books/AuthorDetailView.tsx` and `BookDetailView` (Editions table & selector, owned BookFiles with read-only inspected metadata, History) in `frontend/src/workspaces/books/BookDetailView.tsx`

**Checkpoint**: User Story 1 delivers a complete, independently testable Books catalog & curation MVP.

---

## Phase 4: User Story 2 - End-to-End Search, Grab & Read-Only Metadata-Verified eBook Import (Priority: P1)

**Goal**: Deliver the Books Release Parser (100% Audiobook rejection, 10+ eBook/comic formats, language & Omnibus detection), strictly read-only eBook/comic structural & embedded metadata inspection, search/interactive-search/grab orchestration under isolated `7020`/`7000` & `harvester-books` categories, multi-format bundle & recycle-bin upgrade handling (`Q2`), and embedded metadata contradiction blocking with audited Manual Import overrides (`Q5`).

**Independent Test**: Run Books-only end-to-end verification: search mocked Torznab/Newznab indexers -> reject Audiobook & wrong-language candidates -> grab `.epub` to mocked qBittorrent/SABnzbd -> read-only inspect real `.epub` fixture -> hardlink/move import with byte-identical SHA-256 hash, zero sidecars, and zero Calibre DB writes -> upgrade `PDF` to `EPUB` via recycle bin -> block corrupt archive, Omnibus bundle, and contradicting embedded metadata while resolving via audited Manual Import override.

### Tests for User Story 2 ⚠️

- [X] T022 [P] [US2] Write 120+ golden corpus release parser unit tests verifying `>= 96%` accuracy across EPUB/KEPUB/AZW3/MOBI/PDF/CBZ/CBR/DJVU/FB2, retail/scan, language tags, ISBNs, Omnibus/Box Sets, and `100%` rejection of Audiobook-only releases (`SC-001`) in `tests/unit/books/test_books_parser_corpus.py`
- [X] T023 [P] [US2] Write read-only eBook & comic probe unit tests using real generated fixture files (`.epub` OPF, `.pdf` via `pypdf`, `.mobi`/`.azw3` PalmDB/MOBI/EXTH, `.cbz` + `ComicInfo.xml`, `.fb2`, corrupt/truncated `.epub`/`.pdf`/empty files) asserting pre/post SHA-256 immutability (`SC-004`) in `tests/unit/books/test_books_probe.py`

### Implementation for User Story 2

- [X] T024 [P] [US2] Implement `BooksMediaParser` (`parse_release` & `matches_target`: 10+ eBook/comic formats, retail/scan, ISBN-10/13, explicit language + `language_explicit` Q3, Omnibus/Box Set detection, and 100% Audiobook rejection) in `src/media_harvester/media/books/parser.py`
- [X] T025 [P] [US2] Implement strictly read-only `ebook_probe.py` (`EPUB`/`KEPUB` via `zipfile`+`defusedxml`, `PDF` via `pypdf`, `MOBI`/`AZW3` via PalmDB/EXTH struct reader, `CBZ`/`CBR`, `FB2`/`DJVU`/`TXT`/`RTF`) executed asynchronously via `asyncio.to_thread()` in `src/media_harvester/media/books/ebook_probe.py`
- [X] T026 [P] [US2] Implement `BooksImportStrategy` classifying allowed eBook/comic extensions while excluding Audiobook audio files, executables, and forbidden sidecars (`.opf`, `.nfo`, `.json`, `.jpg`, `.png`) in `src/media_harvester/media/books/strategy.py`
- [X] T027 [US2] Implement `BooksService` search, Interactive Search, RSS Sync evaluation (passing Author's `allowed_languages` to `DecisionContext`), delegated Grab (`harvester-books`), failed-download fallback search, and verified import pipeline (`import_completed_download` & `manual_import` supporting Q2 multi-format bundle policy & cutoff/upgrade replacement, Q3 language check, Q5 missing vs. contradicting embedded metadata & audited Manual Import overrides, corrupt/Omnibus blocking, torrent hardlinks, usenet moves, recycle bin, and zero sidecars) in `src/media_harvester/media/books/service.py`
- [X] T028 [US2] Implement US2 FastAPI endpoints (`/books/{id}/search`, `/authors/{id}/search`, `/series/{id}/search`, `/books/{id}/releases`, `/books/{id}/grab`, and custom `/manual-import`) in `src/media_harvester/media/books/router.py`
- [X] T029 [P] [US2] Add Interactive Search modal with language/quality/audiobook rejection badges and Grab button to `frontend/src/workspaces/books/BookDetailView.tsx`
- [X] T030 [P] [US2] Build `BooksQueueView` (Queue with Manual Import override & edition-switch modal, Books History, and Books Blocklist) in `frontend/src/workspaces/books/BooksQueueView.tsx`

**Checkpoint**: User Stories 1 AND 2 form a complete, verified Add -> Search -> Evaluate -> Grab -> Read-Only Verify -> Import & Upgrade pipeline.

---

## Phase 5: User Story 3 - Dedicated Books Settings, Two-Step Read-Only Library Import Scanner & Disk Sync (Priority: P2)

**Goal**: Deliver isolated Books Settings (Root Folders, Book Metadata Profiles, Naming Templates + flat drop-in mode + live preview, Multi-Format Bundle Policy, Metadata Providers priority/keys, Quality/Release/Custom Format Profiles, Indexers, Download Clients), a two-step strictly read-only Library Import Scanner (with optional local unmatched registration), explicit Organize/Rename, and periodic Books Disk Sync.

**Independent Test**: Run Step 1 Library Import Scan against a fixture Books Root Folder with `.epub`, `.azw3`, and `.pdf` files, confirm read-only embedded metadata extraction and proposed matches with zero disk/DB writes; confirm Step 2 registration leaving original files untouched; run Organize/Rename preview & apply; remove a file externally and verify Books Disk Sync cleans up the orphaned `BookFile`; edit Books Settings and verify zero mutations in other enabled domains.

### Tests for User Story 3 ⚠️

- [X] T031 [P] [US3] Write unit tests for `BooksNamingEngine` covering hierarchical Author/Series/Book formatting, standalone series-block collapsing, `flat_folder_mode` drop-in paths, illegal-character sanitization, and forbidden sidecar rejection in `tests/unit/books/test_books_naming.py`

### Implementation for User Story 3

- [X] T032 [US3] Implement two-step strictly read-only `BooksLibraryScanner` (Step 1 recursive discovery of `.epub`, `.kepub`, `.azw3`, `.mobi`, `.pdf`, `.cbz`, `.cbr`, `.djvu`, `.fb2`—intentionally skipping `.txt`/`.rtf` during recursive scan to avoid stray README/license false positives—plus `ebook_probe` in `asyncio.to_thread()`, folder/filename fallback, and priority provider lookup flagging unmatched files; Step 2 non-destructive DB registration with optional `allow_local_unmatched` opt-in) in `src/media_harvester/media/books/scanner.py`
- [X] T033 [US3] Extend `BooksService` with Books Naming Config CRUD & live dry-run preview (standalone, series, flat examples), Organize/Rename preview & apply, Library Import Scan & Commit orchestration, and periodic `run_disk_sync` orphan reconciliation in `src/media_harvester/media/books/service.py`
- [X] T034 [US3] Implement US3 FastAPI endpoints (`/naming`, custom `/naming/preview`, `/organize/preview`, `/organize/apply`, `/library-import/scan`, `/library-import/commit`, `/disk-sync`) with strict RBAC (`admin` for Root Folders & filesystem-sensitive import settings) in `src/media_harvester/media/books/router.py`
- [X] T035 [P] [US3] Build `LibraryImportView` (2-step read-only preview table, manual match override search, local unmatched opt-in toggle, batch profile/monitor defaults, non-destructive Import Selected) in `frontend/src/workspaces/books/LibraryImportView.tsx`
- [X] T036 [P] [US3] Build isolated `BooksSettingsView` (Books Root Folders, Book Metadata Profiles editor, Books Naming & Multi-Format Bundle Policy with live dry-run preview, Metadata Provider priority & write-only API keys via `PUT /api/v1/plugins/instances/{id}`, Quality Definitions/Profiles, Custom Formats/Release Profiles, Indexers, Download Clients) in `frontend/src/workspaces/books/BooksSettingsView.tsx`

**Checkpoint**: Existing eBook libraries onboard cleanly and non-destructively; all Books configuration is isolated in the dedicated Books Settings workspace.

---

## Phase 6: User Story 4 - Books Release Calendar, Series Tracking, Strict Language Filtering, Wanted Views & Bulk Management (Priority: P2)

**Goal**: Deliver the Books Release Calendar (with read-only `.ics` subscription), Wanted Missing & Cutoff Unmet views with batch search, and atomic Bulk Edit / Bulk Delete across selected authors and books.

**Independent Test**: Populate monitored authors with upcoming, missing, and cutoff-unmet books; verify Books Calendar JSON + RFC 5545 `.ics` export (including `?apikey=...` with log redaction), Wanted Missing & Cutoff Unmet (highest-ranked owned format cutoff per Q2) + batch search, and atomic Bulk Edit across 100 authors in `< 2s`.

### Implementation for User Story 4

- [X] T037 [P] [US4] Implement RFC 5545 Books Calendar `.ics` serializer in `src/media_harvester/media/books/calendar.py`
- [X] T038 [US4] Extend `BooksService` with Books Calendar query + `.ics` generation, Wanted Missing & Cutoff Unmet (highest-ranked owned format per Q2) + rate-limit-aware batch search, and atomic Bulk Edit / Bulk Delete for Authors and Books in `src/media_harvester/media/books/service.py`
- [X] T039 [US4] Implement US4 FastAPI endpoints (`/calendar`, `/calendar.ics` via `require_calendar_access("books")`, `/wanted/missing`, `/wanted/cutoff-unmet`, `/wanted/search`, `/authors/bulk`, `/books/bulk`) in `src/media_harvester/media/books/router.py`
- [X] T040 [P] [US4] Build `CalendarView` (Month, Week, and Agenda views with monitored filters and `.ics` subscription URL) in `frontend/src/workspaces/books/CalendarView.tsx`
- [X] T041 [P] [US4] Build `WantedView` (Missing Books and Cutoff Unmet tabs with Search Selected and Search All) in `frontend/src/workspaces/books/WantedView.tsx`
- [X] T042 [US4] Wire atomic Bulk Edit & Bulk Delete action bars into `frontend/src/workspaces/books/AuthorLibraryView.tsx` and `frontend/src/workspaces/books/BookShelfView.tsx` and connect all views in `frontend/src/workspaces/books/index.tsx`

**Checkpoint**: All 4 user stories are functionally complete end-to-end across backend and frontend.

---

## Phase 7: Polish, End-to-End Integration Verification & Quality Gates

**Purpose**: Verify full end-to-end Books workflows, disabled-mode & multi-media isolation, SQLite/PostgreSQL migrations, frontend Vitest coverage, and all project-wide static analysis & build gates.

- [X] T043 [P] Write comprehensive Books-only E2E integration test suite covering OpenLibrary/Hardcover/Google Books priority fallback (Q1), Torznab/Newznab search, strict language rejection (`LANGUAGE_NOT_ALLOWED`, Q3), Audiobook rejection, qBittorrent/SABnzbd grab, real `.epub` read-only OPF import (byte-identical hash, zero sidecars, zero Calibre DB writes), multi-format bundle & recycle-bin upgrades (`import_best_format_only` vs. `import_all_allowed_formats`, Q2), BookMetadataProfile unowned re-evaluation (Q4), untagged PDF auto-import + contradicting metadata block + audited Manual Import override (Q5), 2-step read-only scanner & disk sync, Calendar `.ics`, Wanted batch search, 100-author atomic Bulk Edit `< 2s`, and RBAC enforcement in `tests/integration/test_books_e2e.py`
- [X] T044 [P] Write disabled-mode zero-footprint isolation tests (`HARVESTER_ENABLED_MEDIA_TYPES=movies` -> 404 on `/api/v1/books/*`, zero `books_*` tables/jobs/plugins/profiles), cross-domain settings isolation tests (`books` vs `audiobooks`/`movies`/`tv`/`music`), and SQLite + optional PostgreSQL `books_0001_initial` migration tests in `tests/integration/test_books_isolation.py`
- [X] T045 [P] Write Vitest + React Testing Library tests for the terracotta Books workspace views (Author Library, Series vs. Chronological Author Detail, Book Detail Interactive Search & Editions, Add Book/ISBN, Calendar, Wanted, Library Import, Queue Manual Import, Books Settings) in `frontend/src/workspaces/books/__tests__/BooksWorkspace.test.tsx`
- [X] T046 Run full backend verification gates (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`) and fix any issues
- [X] T047 Run full frontend verification gates (`cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`) and verify isolated lazy-loaded `books-*.js` production chunk

---

## Dependencies & Execution Order

### Phase Dependencies
- **Phase 1 (Setup, `T001`–`T003`)**: Starts immediately; `T002` and `T003` run in parallel with `T001`.
- **Phase 2 (Foundational, `T004`–`T011`)**: Depends on Phase 1; **BLOCKS** all user story phases (`T006`–`T009` parallelize after `T004`/`T005`; `T010`–`T011` finish foundation wiring).
- **Phase 3 (US1 — Catalog, Metadata & Core UI, `T012`–`T021`)**: Depends on Phase 2; delivers standalone MVP.
- **Phase 4 (US2 — Parser, Probe, Search, Grab & Verified Import, `T022`–`T030`)**: Depends on Phase 2 (and integrates with US1 `BooksService` & `router.py`); `T022`–`T026` parallelize cleanly.
- **Phase 5 (US3 — Settings, 2-Step Scanner, Organize & Disk Sync, `T031`–`T036`)**: Depends on Phase 2 + `ebook_probe.py` (`T025`) & `metadata_providers.py` (`T014`).
- **Phase 6 (US4 — Calendar `.ics`, Wanted & Bulk Edit, `T037`–`T042`)**: Depends on Phase 2 + US1/US2 `BooksService`.
- **Phase 7 (Polish & Verification, `T043`–`T047`)**: Depends on Phases 3–6; `T043`–`T045` run in parallel, followed by `T046`–`T047`.

### Parallel Opportunities Per Story
- **US1**: `T012`, `T013` (tests) in parallel; `T017`–`T021` (frontend views) in parallel once `api.ts` types are agreed.
- **US2**: `T022`, `T023` (tests) and `T024`, `T025`, `T026` (`parser.py`, `ebook_probe.py`, `strategy.py`) all touch separate files and parallelize cleanly; `T029` and `T030` parallelize on frontend.
- **US3**: `T031`, `T035`, `T036` parallelize across unit tests and frontend settings/scanner views.
- **US4**: `T037`, `T040`, `T041` parallelize across `.ics` serializer and frontend Calendar/Wanted views.
- **Polish**: `T043`, `T044`, `T045` parallelize across E2E, isolation, and Vitest suites.

---

## Implementation Strategy

1. **MVP Slice (Phases 1–3)**: Delivers isolated `books_*` persistence, 3 pluggable metadata providers with priority fallback, ISBN deduplication, Book Metadata Profiles (`Q4`), and terracotta Books workspace browsing/adding.
2. **Core Automation Slice (Phase 4)**: Adds 120+ golden-corpus Books Release Parser (100% audiobook rejection), strict language filtering (`Q3`), strictly read-only eBook/comic probe, multi-format bundle & recycle-bin upgrades (`Q2`), and audited Manual Import overrides (`Q5`).
3. **Onboarding & Ongoing Curation (Phases 5–6)**: Adds non-destructive 2-step Library Import Scanner, flat/hierarchical Naming + live preview, Organize/Rename, Disk Sync, Books Calendar (`.ics`), Wanted queues, and atomic Bulk Edit.
4. **Verification Gate (Phase 7)**: Full E2E + disabled-mode isolation + SQLite/PostgreSQL + Vitest + `ruff`/`mypy`/`tsc`/`vite build`.
