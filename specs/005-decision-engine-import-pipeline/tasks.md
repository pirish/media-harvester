# Tasks: Decision Engine, Quality Profiles & File Import Pipeline

**Input**: Design documents from `/specs/005-decision-engine-import-pipeline/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/openapi-decisions-import.yaml](contracts/openapi-decisions-import.yaml), [contracts/media-decision-import-hooks.md](contracts/media-decision-import-hooks.md), [quickstart.md](quickstart.md)

**Tests**: Required by Constitution Principle VII (unit tests including 500-candidate `<150ms` benchmark, naming template parity fixtures, safe file transfer / hardlink / recycle-bin fixtures, contract & OpenAPI 3.1 parity tests, async integration tests covering SQLite & optional PostgreSQL `0005` migrations, RBAC, disabled-domain `404` isolation, and Vitest UI tests).

**Organization**: Tasks are grouped by user story (P1 → P2) so each increment is independently implementable and testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US4]`) — used exclusively in User Story phases
- Every task includes exact repository file path(s)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Package scaffolding, runtime I/O concurrency settings, and `TrackedDownloadStatus` extension (zero new external dependencies).

- [X] T001 Create package scaffolds for decision engine and import pipeline in `src/media_harvester/core/decisions/__init__.py` and `src/media_harvester/core/importing/__init__.py`
- [X] T002 [P] Add Feature 005 import I/O settings (`import_io_concurrency=4`, `import_stability_check_ms=50`) to `InstanceConfig` in `src/media_harvester/core/config.py`
- [X] T003 [P] Add `"manual_import_required"` to `TrackedDownloadStatus` in `src/media_harvester/core/downloads/models.py` and `frontend/src/api/client.ts`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Shared DTOs, 8 ORM tables, Alembic `0005` migration, `MediaModule` extension hooks, starter domain defaults, and baseline parser/strategy implementations required by all user stories.

**⚠️ CRITICAL**: No user story work begins until this phase is complete.

- [X] T004 [P] Define Decision Engine & Profile DTOs (`SizingMode`, `QualityDefinitionDTO`, `QualityProfileItemDTO`, `QualityProfileDTO`, `CustomFormatConditionDTO`, `CustomFormatDTO`, `PreferredTermDTO`, `ReleaseProfileDTO`, `ParsedReleaseInfo`, `DecisionContext`, `DecisionRejection`, `DecisionResult`, `EvaluatedCandidateDTO`) in `src/media_harvester/core/decisions/models.py`
- [X] T005 [P] Define Import Pipeline DTOs and domain errors (`ColonReplacementMode`, `NamingConfigDTO`, `NamingPreviewResultDTO`, `ImportSettingsDTO`, `FileClassification`, `TrackedLibraryFileDTO`, `ImportPlanItemDTO`, `ImportResultDTO`, `ManualImportCandidateDTO`, `ManualImportExecuteItemDTO`, `LibraryRenamePreviewItemDTO`, `LibraryRenameResultDTO`, `MediaHistoryEventDTO`, `ImportBlockedError`, `ManualImportRequiredError`) in `src/media_harvester/core/importing/models.py`
- [X] T006 [P] Add SQLAlchemy 2.x async ORM models (`QualityDefinition`, `QualityProfile`, `CustomFormat`, `ReleaseProfile`, `NamingConfig`, `ImportSettings`, `TrackedLibraryFile`, `MediaHistoryEvent`) with constraints and indexes in `src/media_harvester/core/db/models.py`
- [X] T007 Create SQLite WAL & PostgreSQL-compatible Alembic migration creating all 8 Feature 005 tables in `src/media_harvester/core/db/migrations/versions/0005_decision_engine_and_import.py`
- [X] T008 [P] Extend `MediaModule` protocol with optional `get_media_parser()` and `get_import_strategy()` hooks (`contracts/media-decision-import-hooks.md`) in `src/media_harvester/core/modules/contracts.py` and default implementations in `src/media_harvester/media/_scaffold.py`
- [X] T009 [P] Implement starter per-media-type Quality Definitions (`mb_per_minute` with fallback runtimes for duration domains, `total_mb` for `books` per Q1), default Quality Profiles, default Naming Configs, and default Import Settings (`recycle_bin_cleanup_days=0` per Q4) in `src/media_harvester/core/decisions/defaults.py`
- [X] T010 [P] Implement `MediaParser` protocol + `BaselineMediaParser` in `src/media_harvester/core/decisions/parser.py` and `ImportStrategy` protocol + `BaselineImportStrategy` (allowed extensions, sample/junk/archive/suspicious-executable read-only classification) in `src/media_harvester/core/importing/strategy.py`

**Checkpoint**: Foundation ready — user story phases can proceed.

---

## Phase 3: User Story 1 — Configure Per-Media-Type Quality & Release Profiles (Priority: P1) 🎯 MVP

**Goal**: Auto-seed isolated starter Quality Definitions and Quality Profiles per enabled media type, provide full CRUD APIs for Quality Definitions, Quality Profiles, Custom Formats (Q2 schema), and Release Profiles, and render per-workspace configuration UI.

**Independent Test**: Enable two distinct media domains (`movies` and `audiobooks`), verify isolated starter Quality Definitions and Quality Profiles auto-seed only for enabled domains, create domain-specific Quality Profiles, Custom Formats, and Release Profiles, verify zero cross-domain leakage and `404` on disabled domains (`tv`), and verify `QualityProfilesPanel.tsx`.

### Implementation for User Story 1

- [X] T011 [US1] Implement `DecisionProfileService` (per-media auto-seeding, regex validation at save time, CRUD for Quality Definitions, Quality Profiles, Custom Formats, and Release Profiles) in `src/media_harvester/core/decisions/service.py`
- [X] T012 [US1] Add OpenAPI 3.1 Pydantic schemas for Feature 005 (Quality Definitions, Quality Profiles, Custom Formats, Release Profiles, Decision evaluation, inline Search `decision`, Naming, Import Settings, Manual Import, Library Rename & Media History) matching `contracts/openapi-decisions-import.yaml` in `src/media_harvester/core/api/schemas.py`
- [X] T013 [US1] Mount `/quality-definitions`, `/quality-definitions/{quality_id}`, `/quality-profiles*`, `/custom-formats*`, and `/release-profiles*` strictly on enabled modules with Feature 001/002 RBAC in `src/media_harvester/media/_scaffold.py`, wire `app.state.decision_service` in `src/media_harvester/core/app.py`, and run idempotent startup seeding of starter Quality Definitions & default Quality Profile strictly for enabled modules in `app.py` lifespan (`FR-002`)
- [X] T014 [US1] Add typed Quality Definition, Quality Profile, Custom Format, and Release Profile API methods in `frontend/src/api/client.ts`, build `frontend/src/components/QualityProfilesPanel.tsx`, and embed it inside enabled workspaces in `frontend/src/workspaces/WorkspaceShell.tsx`

### Tests for User Story 1

- [X] T015 [P] [US1] Write integration tests verifying per-media starter seeding, isolated namespaces, Quality Definition/Profile/Custom Format/Release Profile CRUD, RBAC (`admin`/`curator`/`readonly`), and `404` on disabled domains in `tests/integration/test_decision_profiles_api.py`

**Checkpoint**: User Story 1 is independently functional and testable (MVP milestone).

---

## Phase 4: User Story 2 — Deterministic Release Evaluation & Interactive Search Explainability (Priority: P1)

**Goal**: Evaluate candidates through a composable 9-specification Decision Engine pipeline (`<150ms` for 500 candidates), rank deterministically, attach inline evaluations to Interactive Search alongside a standalone evaluation endpoint, and gate rejected candidates behind an explicit Force Manual Grab override.

**Independent Test**: Feed diverse candidate fixtures (wrong item, disallowed quality, at cutoff, too large/small under `mb_per_minute` & `total_mb`, blocklisted, below min seeders, rejected release-profile term, valid quality/CF upgrade) through `DecisionEngine` and `POST /api/v1/movies/decisions/evaluate`; verify 100% deterministic ordering across shuffled inputs, `<150ms` latency for 500 candidates (`SC-001`), inline `/search` enrichment, and Interactive Search Force Manual Grab UI.

### Implementation for User Story 2

- [X] T016 [US2] Implement composable `ReleaseSpecification` protocol and all 9 specifications (`EntityMatchSpecification`, `BlocklistSpecification`, `ProtocolClientAvailabilitySpecification`, `QualityAllowedSpecification`, `UpgradeCutoffSpecification`, `SizeBoundsSpecification` supporting Q1 `mb_per_minute`/`total_mb`, `CustomFormatScoreSpecification` enforcing Q2 `all required AND >=1 optional`, `ReleaseProfileSpecification`, `SeederRetentionSpecification`) in `src/media_harvester/core/decisions/specifications.py`
- [X] T017 [US2] Implement stateless `DecisionEngine` (6-factor deterministic ranking key + stable tie-breakers) in `src/media_harvester/core/decisions/engine.py` and `DecisionProfileService.evaluate_candidates(...)` (single batch snapshot load of profiles, Blocklist, and healthy client protocols) in `src/media_harvester/core/decisions/service.py`
- [X] T018 [US2] Mount `POST /api/v1/{media_type}/decisions/evaluate` and enrich `POST /api/v1/{media_type}/search` inline with per-candidate `decision` evaluations (Q3) strictly on enabled modules in `src/media_harvester/media/_scaffold.py`
- [X] T019 [US2] Add `evaluateMediaDecisions` client method in `frontend/src/api/client.ts` and extend `frontend/src/components/InteractiveSearchPanel.tsx` with Decision Engine approval/rejection badges, quality & score display, rejection reasons list, and **Force Manual Grab** button (`force_bypass_blocklist: true`) on rejected candidates

### Tests for User Story 2

- [X] T020 [P] [US2] Write unit tests covering all 9 specifications, Q1 sizing modes, Q2 Custom Format logic, deterministic shuffle-invariant ranking, and the 500-candidate `<150ms` benchmark (`SC-001`) in `tests/unit/test_decision_engine.py`, plus inline `/search` evaluation & Force Manual Grab integration tests in `tests/integration/test_decision_profiles_api.py`

**Checkpoint**: User Stories 1 and 2 deliver complete Search → Decision → Force/Auto Grab intelligence.

---

## Phase 5: User Story 3 — Safe Hardlink / Atomic-Move Import & Template Renaming (Priority: P1)

**Goal**: Build the safe zero-`eval` Naming Template Engine and `SafeFileTransferEngine`, subscribe to Feature `004`'s `download.completed` handoff to validate & import Torrent (hardlink-first) and Usenet (atomic-move) files into formatted root folders with upgrade recycle bin preservation, System Health checks, and immutable Media History.

**Independent Test**: Simulate completed Torrent and Usenet downloads on same-volume and simulated cross-volume (`EXDEV`) paths with Naming Templates and Recycle Bin enabled; verify matching inode hardlinks for torrents (`SC-002`), `.mh_partial_*` staging + cleanup on mid-copy failure, usenet move + empty subdirectory cleanup, relative-path recycle bin preservation on upgrades (Q4), zero sidecar/tag writes (`SC-005`), and immutable `imported`/`upgraded` History events.

### Implementation for User Story 3

- [X] T021 [P] [US3] Implement safe zero-`eval` `NamingTemplateEngine` (token substitution, format modifiers, collapsing optional separator blocks `{[Edition Tags]}`, colon replacement modes, OS-illegal character sanitization, Unicode NFC normalization, path-length safety) in `src/media_harvester/core/importing/naming.py`
- [X] T022 [P] [US3] Implement `SafeFileTransferEngine` (`asyncio.to_thread` + bounded `asyncio.Semaphore`, file write-stability check, pre-transfer `shutil.disk_usage` free-space buffer guard, destination collision guard, torrent `os.link` hardlink + `.mh_partial_*` staged copy fallback, usenet atomic `os.replace` + cross-fs copy-verify-delete + empty parent cleanup, relative-path upgrade recycle bin with timestamp collision suffix per Q4, optional POSIX `os.chmod`, strict Principle II zero sidecars/tag writes) in `src/media_harvester/core/importing/transfer.py`
- [X] T023 [P] [US3] Implement `ImportPipelineHealthCheck` (`core.importing.health`, code `IMPORT_PIPELINE_BLOCKED`) surfacing `import_blocked` and `manual_import_required` items in `src/media_harvester/core/importing/health.py` and register it with `HealthService` in `src/media_harvester/core/app.py`
- [X] T024 [US3] Implement `ImportPipelineService` (`NamingConfig` & `ImportSettings` CRUD/defaults, `preview_naming`, `handle_completed_download` wiring Feature `004` `mark_importing`/`mark_imported`, `TrackedLibraryFile` upsert/upgrade, `MediaHistoryEvent` immutable audit recording including `grabbed` hook from `/grab` and `EventBus` `"download.failed"` subscription for full `FR-011` lifecycle history, and opt-in `cleanup_recycle_bin` honoring `recycle_bin_cleanup_days=0` default per Q4) in `src/media_harvester/core/importing/service.py`, wire startup seeding of Naming/ImportSettings + completion listener + `EventBus` `"download.failed"` listener + per-enabled-media `{media_type}.recycle_bin_cleanup` task strictly for enabled modules in `src/media_harvester/core/app.py`
- [X] T025 [US3] Mount `/naming` (`GET`, `PUT`), `/naming/preview` (`POST`), `/import-settings` (`GET` authenticated read, `PUT` `admin`-only write per Q5), and `/history` (`GET`) strictly on enabled modules in `src/media_harvester/media/_scaffold.py`

### Tests for User Story 3

- [X] T026 [P] [US3] Write unit tests for `NamingTemplateEngine` covering token modifiers, collapsing optional separator blocks, colon replacement modes, illegal character sanitization, path-length limits, and 100% preview-to-import parity (`SC-003`) in `tests/unit/test_naming_template_engine.py`
- [X] T027 [P] [US3] Write unit tests for `SafeFileTransferEngine` covering same-volume torrent hardlinks (`st_ino` preserved), cross-volume `EXDEV` staged copy + mid-copy failure `.mh_partial_*` cleanup, usenet atomic move + empty directory cleanup, relative-path recycle bin collision suffix, low disk space & destination collision blocking, sample/archive/executable rejection, and zero sidecar creation (`SC-002`, `SC-004`, `SC-005`) in `tests/unit/test_safe_file_transfer.py`

**Checkpoint**: User Stories 1–3 form the full automated Search → Decide → Grab → Download → Safe Import → History pipeline.

---

## Phase 6: User Story 4 — Naming Templates, Disk Safety, Library Rename & Manual Import Fallback (Priority: P2)

**Goal**: Expose Manual Import folder scanning & execution, Library Rename / Organize dry-run preview & apply, complete per-workspace Import/Naming/Manual Import/Rename/History UI, and full end-to-end integration & contract verification.

**Independent Test**: Place ambiguous/unmatched files in a folder, scan & import via Manual Import; update a Naming Template, preview exact path diffs via Library Rename Preview (`SC-003`), apply renames and verify `renamed` History events; verify `admin`-only Import Settings RBAC (Q5) and `ImportPipelinePanel.tsx` UI.

### Implementation for User Story 4

- [X] T028 [US4] Implement `scan_manual_import`, `execute_manual_import`, `preview_library_rename`, and `execute_library_rename` in `ImportPipelineService` in `src/media_harvester/core/importing/service.py`
- [X] T029 [US4] Mount `/manual-import/scan` (`POST`), `/manual-import` (`POST`), `/library/rename/preview` (`POST`), and `/library/rename` (`POST`) strictly on enabled modules in `src/media_harvester/media/_scaffold.py`
- [X] T030 [US4] Add Naming, Import Settings, Manual Import, Library Rename, and Media History client methods in `frontend/src/api/client.ts`, build `frontend/src/components/ImportPipelinePanel.tsx` (enforcing `admin`-only Import Settings write controls per Q5), add an optional `isAdmin?: boolean` prop (defaulting to `true` for backward compatibility with existing tests, wired from `App.tsx` / workspace routes) on `frontend/src/workspaces/WorkspaceShell.tsx`, and embed `ImportPipelinePanel.tsx` inside enabled workspaces

### Tests for User Story 4

- [X] T031 [P] [US4] Write end-to-end integration tests covering Feature `004` `download.completed` → hardlink/move import → upgrade recycle bin → Manual Import scan/execute → Library Rename preview/apply → `ImportPipelineHealthCheck` → immutable History → `admin`-only `PUT /import-settings` RBAC → SQLite & optional PostgreSQL `0005` migration in `tests/integration/test_import_pipeline_e2e.py`
- [X] T032 [P] [US4] Write Vitest UI tests verifying `InteractiveSearchPanel.tsx` decision badges & Force Manual Grab, `QualityProfilesPanel.tsx`, and `ImportPipelinePanel.tsx` (live naming preview, `admin`-only Import Settings gating, Manual Import, Library Rename, History) in `frontend/src/DecisionsImport.test.tsx`
- [X] T033 [P] [US4] Write contract tests verifying `MediaParser` & `ImportStrategy` hook compliance and OpenAPI 3.1 live schema parity against `specs/005-decision-engine-import-pipeline/contracts/openapi-decisions-import.yaml` (plus disabled domain exclusion) in `tests/contract/test_decisions_import_contract.py`

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: SDK documentation for `MediaParser`/`ImportStrategy`, full backend/frontend quality gates, and live quickstart smoke validation.

- [X] T034 [P] Document `MediaParser` and `ImportStrategy` extension hooks and Principle II file-organization guarantees in `docs/plugin-sdk.md`
- [X] T035 Run full quality gates across `src/media_harvester/`, `tests/`, `examples/plugins/`, and `frontend/` (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`) and resolve any issues
- [X] T036 Execute live end-to-end smoke verification per `specs/005-decision-engine-import-pipeline/quickstart.md` (enabled `movies,audiobooks` starter seeds, `/decisions/evaluate`, `/naming/preview`, `/manual-import` hardlink with inode check & zero sidecars, `/library/rename`, `/history`, `404` on disabled `/tv/*`, and `core.importing.health`)

---

## Dependencies & Execution Order

### Phase Dependencies

1. **Setup (Phase 1: T001–T003)**: Starts immediately.
2. **Foundational (Phase 2: T004–T010)**: Depends on Phase 1; **BLOCKS all User Stories**. Within Phase 2, `T004`/`T005`/`T006`/`T008`/`T009`/`T010` run in parallel; `T007` follows `T006`.
3. **User Story 1 (Phase 3: T011–T015)**: Depends on Phase 2. MVP deliverable (per-media starter seeding, Quality/Custom Format/Release Profile CRUD & UI).
4. **User Story 2 (Phase 4: T016–T020)**: Depends on Phase 3 (`T011`–`T013`).
5. **User Story 3 (Phase 5: T021–T027)**: Depends on Phase 2 + Phase 3 (`T012`).
6. **User Story 4 (Phase 6: T028–T033)**: Depends on Phase 5 (`T021`–`T025`).
7. **Polish (Phase 7: T034–T036)**: Depends on completion of US1–US4.

### Parallel Opportunities Per Story

```text
Phase 2 (Foundational):
  Parallel: T004 (decisions/models.py), T005 (importing/models.py), T006 (db/models.py),
            T008 (modules/contracts.py), T009 (decisions/defaults.py), T010 (parser.py + strategy.py)

Phase 5 (US3 — Naming & Safe Transfer):
  Parallel: T021 (naming.py), T022 (transfer.py), T023 (health.py)
  Parallel Tests: T026 (test_naming_template_engine.py), T027 (test_safe_file_transfer.py)

Phase 6 (US4 — Manual Import, Library Rename & Full Verification):
  Parallel Tests: T031 (test_import_pipeline_e2e.py), T032 (DecisionsImport.test.tsx), T033 (test_decisions_import_contract.py)
```

### Implementation Strategy

- **MVP First**: Complete Phases 1–3 (`T001`–`T015`) for isolated per-media starter Quality Definitions, Quality Profiles, Custom Formats, Release Profiles, and workspace configuration UI.
- **Incremental Full Delivery**: Layer Phase 4 (Deterministic Decision Engine & inline Interactive Search explainability), Phase 5 (Safe Naming Engine, Hardlink/Atomic-Move Transfer Engine, Feature `004` completion handoff & History), Phase 6 (Manual Import, Library Rename, UI & full E2E/contract suites), and Phase 7 (SDK docs, full gates & live quickstart smoke test).
