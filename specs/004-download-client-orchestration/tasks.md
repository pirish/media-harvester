# Tasks: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Input**: Design documents from `/specs/004-download-client-orchestration/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/openapi-downloads.yaml](contracts/openapi-downloads.yaml), [contracts/download-client-plugin-contract.md](contracts/download-client-plugin-contract.md), [quickstart.md](quickstart.md)

**Tests**: Required by Constitution Principle VII (unit tests, mocked-HTTP contract compliance tests for qBittorrent/SABnzbd/custom client, async integration tests covering SQLite & PostgreSQL `0004` migrations, shared-server category isolation, RBAC, disabled-domain isolation, and Vitest UI tests).

**Organization**: Tasks are grouped by user story (P1 → P2) so each increment is independently implementable and testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US5]`) — used exclusively in User Story phases
- Every task includes exact repository file path(s)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Package scaffolding and Feature 004 runtime configuration defaults (zero new external dependencies).

- [X] T001 Create download client orchestration package scaffold in `src/media_harvester/core/downloads/__init__.py`
- [X] T002 [P] Add Feature 004 queue polling and recovery defaults (`download_queue_active_poll_seconds=30`, `download_queue_idle_poll_seconds=90`, `download_auto_fallback_search=True`) to `InstanceConfig` in `src/media_harvester/core/config.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Expanded `DownloadClientPlugin` contract, ORM models, Alembic `0004` migration, Remote Path Mapping, Delay Profile service, and Blocklist service required by all user stories.

**⚠️ CRITICAL**: No user story work begins until this phase is complete.

- [X] T003 Expand `DownloadClientPlugin` contract and canonical models (`DownloadProtocol`, `DownloadPriority`, `DownloadClientCapabilities` via `client_capabilities` class attr, `DownloadOptions`, `DownloadHistoryItem`, enriched `DownloadQueueItem`, `get_categories`, `add_download`, `get_queue`, `get_history`, `remove_download` with backward-compatible Feature 002 bridges) in `src/media_harvester/core/plugins/contracts.py` and re-export in `src/media_harvester/core/plugins/__init__.py`
- [X] T004 [P] Implement `BaseDownloadClientConfig` (isolated per-media category defaults `harvester-{media_type}`, opt-in `remove_completed=False`, `remove_failed=False`, `remove_data=True`, `configured_host()` helper), operational DTOs (`DownloadClientSummaryDTO`, `RemotePathMappingDTO`, `TrackedDownloadDTO`, `DelayProfileDTO`, `BlocklistEntryDTO`, `DownloadHistoryEventDTO`, `QueueSyncResultDTO`), and domain errors (`DownloadBlocklistedError`, `DownloadClientUnavailableError`, `DownloadClientProtocolError`) in `src/media_harvester/core/downloads/models.py`
- [X] T005 [P] Add `RemotePathMapping`, `TrackedDownload`, `DelayProfile`, `BlocklistEntry`, and `DownloadHistoryEvent` SQLAlchemy 2.x async ORM models with constraints and indexes in `src/media_harvester/core/db/models.py`
- [X] T006 Create SQLite & PostgreSQL-compatible Alembic migration creating `remote_path_mappings`, `tracked_downloads`, `delay_profiles`, `blocklist_entries`, and `download_history_events` in `src/media_harvester/core/db/migrations/versions/0004_download_clients.py`
- [X] T007 [P] Implement deterministic `RemotePathMapper` (case-insensitive hostname match, `\` → `/` separator and trailing-slash normalization, longest-prefix translation) in `src/media_harvester/core/downloads/paths.py`
- [X] T008 [P] Implement `DelayProfileService` (auto-seeding default untagged profile per media type, ordered tag-matching selection, interactive bypass, quality/custom-format-score bypass, superseding `pending_delay` cancellation) in `src/media_harvester/core/downloads/delay.py`
- [X] T009 [P] Implement `BlocklistService` (per-media multi-key matching on `(indexer_id, release_guid)` OR normalized `info_hash` OR normalized `(release_title, protocol, size_bytes)` when size is known, CRUD helpers) in `src/media_harvester/core/downloads/blocklist.py`
- [X] T010 Verify `examples/plugins/sample_download_client.py` stays `<100` lines and existing Feature 001/002/003 test suites pass cleanly with the expanded `DownloadClientPlugin` contract

**Checkpoint**: Foundation ready — user story phases can proceed.

---

## Phase 3: User Story 1 — Configure & Test qBittorrent and SABnzbd Clients (Priority: P1) 🎯 MVP

**Goal**: Ship built-in qBittorrent (WebUI API v2) and SABnzbd (REST API) plugins dogfooding `DownloadClientPlugin`, expose `/api/v1/download-clients*` management/test/category endpoints, and extend `PluginsPage.tsx` with download client summaries and test routing.

**Independent Test**: Configure mocked qBittorrent and SABnzbd clients, run connection tests & category discovery, verify version checks (`qBittorrent >=2.8.3`, `SABnzbd >=3.0.0`), `403` session re-auth recovery, per-media category isolation, and `PluginsPage.tsx` dynamic configuration + client status rendering.

### Implementation for User Story 1

- [X] T011 [P] [US1] Implement built-in `QBittorrentClientPlugin` (`plugin_id="qbittorrent"`, `protocol="torrent"`, WebUI API v2 login + per-instance `SID` cookie cache + transparent `403` re-auth retry, `>=2.8.3` version check, categories, multipart `.torrent`/magnet `torrents/add`, duplicate `info_hash` attachment, queue/seeding state mapping, `torrents/delete`) in `src/media_harvester/core/downloads/qbittorrent.py`
- [X] T012 [P] [US1] Implement built-in `SabnzbdClientPlugin` (`plugin_id="sabnzbd"`, `protocol="usenet"`, `>=3.0.0` version & API key check, category discovery, multipart `mode=addfile` & `mode=addurl`, priority mapping, category-filtered `mode=queue` + `mode=history` polling, `fail_message` extraction, queue/history delete) in `src/media_harvester/core/downloads/sabnzbd.py`
- [X] T013 [US1] Register `QBittorrentClientPlugin` and `SabnzbdClientPlugin` in `BUILTIN_PLUGINS` in `src/media_harvester/core/plugins/builtins.py`
- [X] T014 [US1] Implement download client summary, test-with-categories, and live category discovery methods in `DownloadOrchestrationService` in `src/media_harvester/core/downloads/service.py`
- [X] T015 [US1] Add OpenAPI 3.1 Pydantic schemas for `/api/v1/download-clients*`, `/api/v1/remote-path-mappings*`, and `/api/v1/{media_type}/{grab,queue,blocklist,delay-profiles,download-history}` matching `contracts/openapi-downloads.yaml` in `src/media_harvester/core/api/schemas.py`
- [X] T016 [US1] Implement `/api/v1/download-clients`, `/api/v1/download-clients/{instance_id}`, `/api/v1/download-clients/{instance_id}/test`, and `/api/v1/download-clients/{instance_id}/categories` endpoints with Feature 001/002 RBAC in `src/media_harvester/core/api/downloads.py` and mount router in `src/media_harvester/core/api/router.py`
- [X] T017 [US1] Add typed download client API methods in `frontend/src/api/client.ts` and extend `frontend/src/pages/PluginsPage.tsx` with download client protocol/category/opt-in-cleanup badges and routing saved `download_clients` **Test** actions through `POST /api/v1/download-clients/{instance_id}/test` (preserving `DynamicPluginForm.tsx` with zero hardcoded forms)

### Tests for User Story 1

- [X] T018 [P] [US1] Write mocked-HTTP contract compliance tests for `QBittorrentClientPlugin` (auth, `403` SID re-auth recovery, version check, categories, `.torrent`/magnet submit, duplicate hash attach, seeding states, delete) and `SabnzbdClientPlugin` (version/auth, categories, `.nzb` addfile, queue+history polling, failure extraction, delete) (`SC-001`) in `tests/contract/test_download_clients_contract.py`

**Checkpoint**: User Story 1 is independently functional and testable (MVP milestone).

---

## Phase 4: User Story 2 — Delegate Grabbed Releases to the Right Download Client (Priority: P1)

**Goal**: Route approved Torrent and Usenet releases through Feature `003`'s validated `ReleasePayload` fetcher to the highest-priority healthy matching download client with per-media category, priority, paused state, and torrent seeding limits, automatic failover across offline/circuit-open clients, and immediate `TrackedDownload` + `DownloadHistoryEvent` persistence.

**Independent Test**: Submit Torrent and Usenet candidates via `POST /api/v1/{media_type}/grab`; verify protocol-based priority routing, automatic failover when primary client fails/circuit-opens, per-media category assignment without cross-media collision, blocklist `409` rejection, and `InteractiveSearchPanel.tsx` Grab button flow.

### Implementation for User Story 2

- [X] T019 [US2] Implement `grab_release(media_type, request)` in `DownloadOrchestrationService` (blocklist check, Delay Profile check/superseding, Feature `003` `IndexerOrchestrationService.fetch_release_payload(indexer_id, candidate)` when `indexer_id` resolves to a saved indexer instance with `validate_release_payload` fallback for direct payloads/magnets, protocol+media priority resolution, capability-aware `DownloadOptions`, `PluginExecutionGuard` failover across healthy clients, `TrackedDownload` & `grabbed` history persistence) in `src/media_harvester/core/downloads/service.py`
- [X] T020 [US2] Mount `POST /api/v1/{media_type}/grab` strictly on enabled `FoundationalMediaModule` routers with `require_media_access(media_type, write=True)` in `src/media_harvester/media/_scaffold.py` and wire `app.state.download_service` in `src/media_harvester/core/app.py`
- [X] T021 [US2] Add `grabMediaRelease` API method in `frontend/src/api/client.ts` and add a **Grab** button with status feedback per candidate row in `frontend/src/components/InteractiveSearchPanel.tsx`

---

## Phase 5: User Story 3 — Monitor Download Queue, Remote Path Mapping & Completion Handoff (Priority: P1)

**Goal**: Poll active queue and history per enabled media domain on an adaptive cadence, translate remote client output paths via Remote Path Mappings, surface unreachable paths as `import_blocked` + System Health Check warnings, detect orphaned downloads in managed categories, emit `download.completed` handoff events for Feature `005`, and execute opt-in post-import removal (seeding-safe for Torrents).

**Independent Test**: Simulate `queued -> downloading -> completed` transitions in mocked qBittorrent & SABnzbd with Remote Path Mappings; verify live `/api/v1/{media_type}/queue`, mapped local paths (`SC-004`), `import_blocked` Health warning, orphan warning, shared-server category isolation (`SC-002`), zero Queue Sync jobs for disabled domains, and seeding-safe opt-in removal after `mark_imported()`.

### Implementation for User Story 3

- [X] T022 [P] [US3] Implement `DownloadPathsHealthCheck` surfacing `import_blocked` tracked downloads as `DOWNLOAD_PATH_UNMAPPED` warnings in `src/media_harvester/core/downloads/health.py` and register it with `HealthService` in `src/media_harvester/core/app.py`
- [X] T023 [US3] Implement adaptive `sync_queue(media_type)`, `list_queue`, `mark_importing`, `mark_imported`, `register_completion_listener`, orphan detection, Remote Path Mapping translation with `asyncio.to_thread` existence checks, `download.completed` / `download.queue.updated` EventBus publication, and opt-in post-import removal (immediate for Usenet, seeding-complete-gated for Torrents) in `DownloadOrchestrationService` in `src/media_harvester/core/downloads/service.py`
- [X] T024 [US3] Implement `/api/v1/remote-path-mappings` (`GET` authenticated read, `POST`/`DELETE` `admin`-only) in `src/media_harvester/core/api/downloads.py`, mount `/api/v1/{media_type}/queue` (`GET`, `DELETE`), `/api/v1/{media_type}/queue/sync` (`POST`), and `/api/v1/{media_type}/download-history` (`GET`) strictly on enabled modules in `src/media_harvester/media/_scaffold.py`, and register per-enabled-media `{media_type}.queue_sync` scheduled tasks in `src/media_harvester/core/app.py`
- [X] T025 [US3] Add Remote Path Mapping client methods & editor card in `frontend/src/api/client.ts` and `frontend/src/pages/PluginsPage.tsx` (read-only for all authenticated roles, create/delete strictly `admin`-only)

### Tests for User Story 3

- [X] T026 [P] [US3] Write unit tests for `RemotePathMapper` (case-insensitive hostname match, Windows `\` and POSIX `/` normalization, longest-prefix match, boundary safety, unmapped path detection) in `tests/unit/test_remote_path_mapping.py`

---

## Phase 6: User Story 4 — Failed Download Handling, Blocklist & Protocol Delay Profiles (Priority: P2)

**Goal**: Automatically detect failed SABnzbd/qBittorrent jobs during Queue Sync, record immutable `DownloadFailed` history and per-media Blocklist entries, optionally remove failed client jobs when opted in, emit fallback search triggers within one poll cycle (`SC-003`), support manual queue removal with Blocklist/Search options, and provide full per-media Delay Profile & Blocklist APIs and workspace UI.

**Independent Test**: Simulate a failed SABnzbd unpack (`SC-003`), verify automatic `failed` transition, history audit, Blocklist insertion, opt-in client removal, and `download.fallback_search_requested` event; test manual queue removal with Blocklist+Search; test Delay Profile `pending_delay` wait, preferred-protocol cancellation, and expiry promotion; verify `DownloadActivityPanel.tsx` UI.

### Implementation for User Story 4

- [X] T027 [US4] Implement automated failed-download recovery (history audit, Blocklist insertion, opt-in `remove_failed` client cleanup, `download.failed` + `download.fallback_search_requested` events & listener seam), manual `remove_queue_item(..., blocklist, search_for_replacement, remove_from_client, delete_files)`, and automatic `pending_delay` expiry promotion inside `DownloadOrchestrationService` in `src/media_harvester/core/downloads/service.py`
- [X] T028 [US4] Mount `/api/v1/{media_type}/blocklist` (`GET`, `DELETE /{entry_id}`) and `/api/v1/{media_type}/delay-profiles` (`GET`, `POST`, `PUT /{profile_id}`, `DELETE /{profile_id}`) strictly on enabled modules with Feature 001/002 RBAC in `src/media_harvester/media/_scaffold.py`
- [X] T029 [US4] Add Queue, Blocklist, Delay Profile, and History API methods in `frontend/src/api/client.ts`, build `DownloadActivityPanel.tsx` (Queue with Remove + Blocklist/Search/Delete-Data options, Blocklist management, Delay Profiles editor) in `frontend/src/components/DownloadActivityPanel.tsx`, and embed it inside enabled workspaces in `frontend/src/workspaces/WorkspaceShell.tsx`

### Tests for User Story 4

- [X] T030 [P] [US4] Write unit tests for `DelayProfileService` (default seeding, tag matching, interactive bypass, quality/CF-score bypass, superseding cancel) and `BlocklistService` (multi-key `(indexer_id, guid)` / `info_hash` / `(title, protocol, size)` matching and cross-media isolation) in `tests/unit/test_delay_profiles_and_blocklist.py`
- [X] T031 [P] [US4] Write integration tests covering grab routing & failover, Remote Path Mapping CRUD, shared-server multi-media category isolation (`SC-002`), RBAC (`admin`/`curator`/`readonly`), and `404` on disabled domains in `tests/integration/test_download_orchestration_api.py`
- [X] T032 [P] [US4] Write integration tests covering full `TrackedDownload` lifecycle, orphan detection, `import_blocked` + `DownloadPathsHealthCheck` (`SC-004`), failed SABnzbd auto-blocklist + fallback search (`SC-003`), manual queue remove+blocklist+search, seeding-safe opt-in removal, Delay Profile `pending_delay` superseding & promotion, zero disabled-domain Queue Sync jobs, and SQLite + optional PostgreSQL `0004` migration in `tests/integration/test_queue_sync_and_recovery.py`
- [X] T033 [P] [US4] Write Vitest UI tests verifying `PluginsPage.tsx` download client badges/Test routing/Remote Path Mappings editor, `InteractiveSearchPanel.tsx` Grab action, and `DownloadActivityPanel.tsx` Queue/Remove/Blocklist/Delay Profiles panels in `frontend/src/Downloads.test.tsx`

---

## Phase 7: User Story 5 — Pluggable Additional Download Clients (Priority: P2)

**Goal**: Prove third-party `DownloadClientPlugin` extensibility with capability-aware orchestration and zero core code changes (`SC-005`), shipping a documented reference Transmission-style client plugin passing the shared compliance harness.

**Independent Test**: Load `examples/plugins/custom_transmission_client.py` via Feature `002`'s local drop-in discovery, pass `assert_plugin_contract_compliance`, submit a torrent grab, poll queue, apply Remote Path Mapping, and receive `download.completed` without modifying any core file.

### Implementation for User Story 5

- [X] T034 [P] [US5] Extend shared `assert_plugin_contract_compliance` in `src/media_harvester/core/plugins/testing.py` with `DownloadClientPlugin` assertions (protocol declaration, capability flags, `get_categories`, `add_download`, `get_queue`, `get_history`, `remove_download`)
- [X] T035 [P] [US5] Create documented reference third-party `DownloadClientPlugin` (`plugin_id="custom-transmission-client"`, capability-aware RPC-style Torrent client without seed limits) (`FR-010`) in `examples/plugins/custom_transmission_client.py`

### Tests for User Story 5

- [X] T036 [P] [US5] Add contract and integration drop-in tests verifying `examples/plugins/custom_transmission_client.py` passes `assert_plugin_contract_compliance` and operates end-to-end with grab routing, Queue Sync, Remote Path Mapping, and `download.completed` handoff with zero core edits (`SC-005`) in `tests/contract/test_download_clients_contract.py` and `tests/integration/test_download_orchestration_api.py`

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Documentation updates, OpenAPI 3.1 live schema parity verification, full backend/frontend quality gates, and live quickstart smoke validation.

- [X] T037 [P] Update `docs/plugin-sdk.md` documenting the expanded `DownloadClientPlugin` contract, `BaseDownloadClientConfig`, capability flags, opt-in cleanup rules, and `examples/plugins/custom_transmission_client.py` walkthrough
- [X] T038 [P] Add OpenAPI 3.1 live schema parity assertion comparing FastAPI `/api/v1/openapi.json` paths and HTTP methods against `specs/004-download-client-orchestration/contracts/openapi-downloads.yaml` in `tests/contract/test_download_clients_contract.py`
- [X] T039 Run full quality gates across `src/media_harvester/`, `tests/`, `examples/plugins/`, and `frontend/` (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`) and resolve any issues
- [X] T040 Execute live end-to-end smoke verification per `specs/004-download-client-orchestration/quickstart.md` (built-in `qbittorrent` & `sabnzbd` + drop-in `custom-transmission-client`, `/api/v1/remote-path-mappings`, `/api/v1/movies/{queue,delay-profiles,blocklist}`, `404` on disabled `/api/v1/tv/queue`, and per-enabled-media `{media_type}.queue_sync` tasks)

---

## Dependencies & Execution Order

### Phase Dependencies

1. **Setup (Phase 1: T001–T002)**: Starts immediately.
2. **Foundational (Phase 2: T003–T010)**: Depends on Phase 1; **BLOCKS all User Stories**. Within Phase 2, `T004`/`T005`/`T007`/`T008`/`T009` run in parallel after `T003`; `T006` follows `T005`.
3. **User Story 1 (Phase 3: T011–T018)**: Depends on Phase 2. MVP deliverable (`qbittorrent`, `sabnzbd`, `/api/v1/download-clients*`, `PluginsPage` client status).
4. **User Story 2 (Phase 4: T019–T021)**: Depends on Phase 3 (`T013`–`T015`).
5. **User Story 3 (Phase 5: T022–T026)**: Depends on Phase 3 (`T014`–`T016`) + Phase 4 (`T019`).
6. **User Story 4 (Phase 6: T027–T033)**: Depends on Phase 5 (`T023`–`T024`).
7. **User Story 5 (Phase 7: T034–T036)**: Depends on Phase 2 + Phase 5; `T034`/`T035` run in parallel.
8. **Polish (Phase 8: T037–T040)**: Depends on completion of US1–US5.

### Parallel Opportunities Per Story

```text
Phase 2 (Foundational):
  Parallel: T004 (models.py), T005 (db/models.py), T007 (paths.py), T008 (delay.py), T009 (blocklist.py)

Phase 3 (US1 — qBittorrent & SABnzbd):
  Parallel: T011 (qbittorrent.py), T012 (sabnzbd.py)

Phase 6 (US4 — Recovery, Blocklist & Delay Tests):
  Parallel Tests: T030 (unit), T031 (orchestration API integration), T032 (queue sync & recovery integration), T033 (Vitest UI)

Phase 7 (US5 — Third-Party Client Extensibility):
  Parallel: T034 (plugins/testing.py), T035 (examples/plugins/custom_transmission_client.py)
```

### Implementation Strategy

- **MVP First**: Complete Phases 1–3 (`T001`–`T018`) for built-in qBittorrent & SABnzbd plugins, version/category testing, and dynamic plugin UI visibility.
- **Incremental Full Delivery**: Layer Phase 4 (Grab delegation & failover), Phase 5 (Adaptive Queue Sync, Remote Path Mappings & Health Check), Phase 6 (Failed recovery, Blocklist, Delay Profiles & Workspace Activity UI), Phase 7 (Reference Transmission client & compliance), and Phase 8 (SDK docs, OpenAPI parity, full gates & live smoke test).
