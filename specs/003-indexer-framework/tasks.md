# Tasks: Indexer Framework (Torznab, Newznab & Custom Sites)

**Input**: Design documents from `/specs/003-indexer-framework/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/openapi-indexers.yaml](contracts/openapi-indexers.yaml), [contracts/indexer-plugin-contract.md](contracts/indexer-plugin-contract.md), [quickstart.md](quickstart.md)

**Tests**: Required by Constitution Principle VII (unit tests, mocked-HTTP contract tests for every built-in and reference plugin, integration tests covering SQLite & PostgreSQL migrations, enabled/disabled isolation, RBAC, and frontend Vitest checks).

**Organization**: Tasks are grouped by user story (P1 → P2) so each increment is independently implementable and testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) — used exclusively in User Story phases
- Every task includes exact repository file path(s)

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Dependency installation, package scaffolding, configuration defaults, and recorded protocol test fixtures.

- [X] T001 Add `defusedxml>=0.7.1,<1` dependency and mypy `defusedxml.*` override in `pyproject.toml`, then sync environment with `uv sync --extra dev`
- [X] T002 [P] Create indexer core package scaffold in `src/media_harvester/core/indexers/__init__.py` and fixture directory `tests/fixtures/indexers/`
- [X] T003 [P] Add Feature 003 indexer runtime settings (`indexer_max_descriptor_bytes`, `indexer_search_cache_ttl_seconds`, `indexer_search_cache_max_entries`, `indexer_max_concurrency`, `indexer_rss_sync_interval_seconds`, `indexer_rss_max_pages`) to `InstanceConfig` in `src/media_harvester/core/config.py`
- [X] T004 [P] Create recorded real-world protocol fixtures (Prowlarr/Jackett Torznab caps & search XMLs, Newznab caps & search XMLs spanning Movies/Audiobooks/TV/Music/Books, multi-page RSS feeds, standard error-code XMLs, XXE payload, valid v1/v2 `.torrent`, valid `.nzb`, and HTML login page) in `tests/fixtures/indexers/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core contracts, persistence schema, descriptor validation, quota tracking, and caching primitives required by all user stories.

**⚠️ CRITICAL**: No user story work begins until this phase is complete.

- [X] T005 Expand `IndexerPlugin` contract and canonical models (`IndexerProtocol`, `IndexerCategory`, `IndexerCapabilities`, `SearchMode`, `SearchQuery`, `RssQuery`, `ReleaseCandidate`, `ReleasePayload`, backward-compatible aliases) in `src/media_harvester/core/plugins/contracts.py` and re-export in `src/media_harvester/core/plugins/__init__.py`
- [X] T006 [P] Implement `BaseIndexerConfig`, `DEFAULT_MEDIA_CATEGORIES`, operational DTOs (`IndexerQuotaStateDTO`, `IndexerSyncStateDTO`, `IndexerSummaryDTO`, `IndexerSearchWarning`, `MediaSearchResult`), and domain errors (`IndexerQuotaExceededError`, `DescriptorValidationError`, `NabProtocolError`) in `src/media_harvester/core/indexers/models.py`
- [X] T007 [P] Add `IndexerCapabilitiesCache`, `IndexerQuotaState`, and `IndexerSyncState` SQLAlchemy 2.x async ORM models with `ON DELETE CASCADE` foreign keys and check constraints in `src/media_harvester/core/db/models.py`
- [X] T008 Create SQLite & PostgreSQL-compatible Alembic migration creating `indexer_capabilities_cache`, `indexer_quota_states`, and `indexer_sync_states` in `src/media_harvester/core/db/migrations/versions/0003_indexer_framework.py`
- [X] T009 [P] Implement strict recursion-bounded pure-Python bencode parser, raw-slice BitTorrent v1 SHA-1 / v2 SHA-256 `info_hash` extractor, and `magnet:` URI normalizer/validator in `src/media_harvester/core/indexers/bencode.py`
- [X] T010 [P] Implement streaming descriptor fetcher and host-boundary validator (`fetch_and_validate_descriptor`, `validate_release_payload`, 10 MB streaming byte cap, 5-hop redirect loop converting `3xx → magnet:`, HTML login rejection, `defusedxml` `.nzb` validation, secret-redacted logging) in `src/media_harvester/core/indexers/payload.py`
- [X] T011 [P] Implement persisted per-instance UTC-midnight daily quota service (`IndexerQuotaService` managing `queries_today`, `grabs_today`, `quota_reset_at`, `paused_until`, `pause_reason`) in `src/media_harvester/core/indexers/quotas.py`
- [X] T012 [P] Implement bounded in-memory LRU+TTL search result cache (`IndexerSearchCache`) in `src/media_harvester/core/indexers/cache.py`
- [X] T013 Update reference `examples/plugins/sample_indexer.py` (keeping `<100` lines) and align existing Feature 002 plugin tests (`tests/unit/test_plugin_registry.py`, `tests/contract/test_plugin_contract_compliance.py`) with the expanded `IndexerPlugin` contract (`fetch_rss` + backward-compatible `rss_sync` support)

**Checkpoint**: Foundation ready — all user story phases can proceed.

---

## Phase 3: User Story 1 — Configure & Test Torznab (Torrent) and Newznab (Usenet) Indexers (Priority: P1) 🎯 MVP

**Goal**: Ship built-in Torznab and Newznab plugins dogfooding `IndexerPlugin`, discover and cache capabilities (`?t=caps`), map standard protocol error codes and quota errors, enforce per-media category mappings and search toggles, and expose `/api/v1/indexers` management APIs plus capability/quota visibility on `PluginsPage.tsx`.

**Independent Test**: Configure mocked Torznab and Newznab indexers backed by recorded protocol fixtures, run connection tests and capability refreshes, verify cached categories/supported search modes/error-code diagnostics via `/api/v1/indexers`, and verify `PluginsPage.tsx` renders dynamic forms plus capability/quota summaries and Refresh Capabilities action.

### Implementation for User Story 1

- [X] T014 [P] [US1] Implement `defusedxml`-hardened Nab XML protocol engine (`parse_caps_xml`, `parse_feed_xml`, `parse_error_xml`, 5-media best query-mode builder, `torznab:attr`/`newznab:attr` Prowlarr/Jackett normalization, standard error-code mapping `100`–`501`) in `src/media_harvester/core/indexers/nab.py`
- [X] T015 [P] [US1] Implement built-in `TorznabIndexerPlugin` (`plugin_id="torznab"`, `protocol="torrent"`, `TorznabConfig(BaseIndexerConfig)`) in `src/media_harvester/core/indexers/torznab.py`
- [X] T016 [P] [US1] Implement built-in `NewznabIndexerPlugin` (`plugin_id="newznab"`, `protocol="usenet"`, `NewznabConfig(BaseIndexerConfig)`) in `src/media_harvester/core/indexers/newznab.py`
- [X] T017 [US1] Create built-in plugin catalog (`BUILTIN_PLUGINS = (TorznabIndexerPlugin, NewznabIndexerPlugin)`) in `src/media_harvester/core/plugins/builtins.py` and auto-register built-ins in `create_app` in `src/media_harvester/core/app.py`
- [X] T018 [US1] Implement capabilities cache management (`get_cached_capabilities`, `refresh_capabilities`, `test_and_refresh_capabilities`, `list_indexer_summaries`, `get_indexer_summary`) in `IndexerOrchestrationService` in `src/media_harvester/core/indexers/service.py`
- [X] T019 [US1] Add OpenAPI 3.1 Pydantic schemas for `/api/v1/indexers*` and `/api/v1/{media_type}/search` matching `contracts/openapi-indexers.yaml` in `src/media_harvester/core/api/schemas.py`
- [X] T020 [US1] Implement `/api/v1/indexers`, `/api/v1/indexers/{instance_id}`, `/api/v1/indexers/{instance_id}/test`, and `/api/v1/indexers/{instance_id}/refresh-capabilities` endpoints with Feature 001/002 RBAC in `src/media_harvester/core/api/indexers.py` and mount router in `src/media_harvester/core/api/router.py`
- [X] T021 [US1] Add typed Indexer summary, test, and refresh-capabilities API methods in `frontend/src/api/client.ts` and extend `frontend/src/pages/PluginsPage.tsx` with capability summary, daily quota usage, RSS sync status, Refresh Capabilities action, and routing saved indexer **Test** actions through `POST /api/v1/indexers/{instance_id}/test` (invalidating the `indexers` query so refreshed capabilities render immediately while preserving `DynamicPluginForm.tsx` with zero hardcoded forms)

### Tests for User Story 1

- [X] T022 [P] [US1] Write unit tests for `nab.py` (`?t=caps` parsing, 5-media query-mode selection, Prowlarr/Jackett attributes, error-code/quota mapping, XXE blocking) in `tests/unit/test_nab_xml_parser.py`
- [X] T023 [P] [US1] Write mocked-HTTP contract compliance tests for `TorznabIndexerPlugin` and `NewznabIndexerPlugin` across Movies, Audiobooks, TV, Music, and Books fixtures (`SC-001`) in `tests/contract/test_indexer_plugins_contract.py`

**Checkpoint**: User Story 1 is independently functional and testable (MVP milestone).

---

## Phase 4: User Story 2 — Unified Concurrent Search Across Torrent & Usenet Indexers (Priority: P1)

**Goal**: Fan out searches concurrently across all eligible Torrent and Usenet indexers for an enabled media type under `PluginExecutionGuard` isolation, normalize into canonical `ReleaseCandidate` items with non-destructive flagging and deterministic sorting, tolerate partial failures, cache repeated queries with bypass support, expose `POST /api/v1/{media_type}/search` strictly on enabled domains, and embed `InteractiveSearchPanel.tsx` in enabled media workspaces.

**Independent Test**: Run concurrent searches mixing Torznab, Newznab, and a slow/failing indexer; verify `<150ms` orchestration overhead across 10 indexers (`SC-002`), best-mode selection with text fallback, partial-failure warnings, short-TTL caching + `bypass_cache`, RBAC (`admin`/`curator`/`readonly`), `404` on disabled domains, and interactive search rendering in enabled workspaces.

### Implementation for User Story 2

- [X] T024 [US2] Implement concurrent bounded fan-out `search(media_type, query)` in `IndexerOrchestrationService` (`asyncio.Semaphore` + `asyncio.gather(..., return_exceptions=True)`, `PluginExecutionGuard` wrapping, mode-toggle filtering, quota checks/increments, LRU+TTL cache + `bypass_cache`, intra-indexer `(indexer_id, guid)` dedupe preserving cross-indexer copies, non-destructive `below_minimum_seeders`/`exceeds_retention` flagging resolving `effective_retention_days` from `config.retention_days` or `ScopedSetting(scope=f"media:{media_type}", key="retention_days")`, deterministic priority ASC + `published_at` DESC ordering, partial-failure warnings, zero-indexer notice) in `src/media_harvester/core/indexers/service.py`
- [X] T025 [US2] Mount `POST /api/v1/{media_type}/search` strictly on enabled `FoundationalMediaModule` routers with `require_media_access(media_type, write=False)` in `src/media_harvester/media/_scaffold.py` and attach `app.state.indexer_service` in `src/media_harvester/core/app.py`
- [X] T026 [US2] Add `searchMediaReleases` client method in `frontend/src/api/client.ts`, build domain-parameterized `InteractiveSearchPanel.tsx` in `frontend/src/components/InteractiveSearchPanel.tsx`, and embed it in `frontend/src/workspaces/WorkspaceShell.tsx` (strictly for lazy-loaded enabled media domains)

### Tests for User Story 2

- [X] T027 [P] [US2] Write unit tests for `IndexerSearchCache` (TTL expiry, LRU eviction, `bypass_cache`), `IndexerQuotaService` (per-instance UTC midnight reset, daily cap pause), non-destructive flagging (including media-scoped `retention_days` fallback), and deterministic sorting in `tests/unit/test_indexer_cache_and_quotas.py`
- [X] T028 [P] [US2] Write integration tests for `/api/v1/indexers` and `POST /api/v1/{media_type}/search` covering concurrent Torrent+Usenet search, 10-indexer `<150ms` fan-out overhead benchmark (`SC-002`), timeout/error partial-failure warnings, caching + `bypass_cache`, RBAC (`admin`/`curator`/`readonly`), zero-indexer notice, and `404` for disabled domains in `tests/integration/test_indexer_search_and_api.py`
- [X] T029 [P] [US2] Write Vitest UI tests verifying `PluginsPage.tsx` indexer capability/quota/refresh UI and `WorkspaceShell.tsx` / `InteractiveSearchPanel.tsx` candidate rendering, protocol badges, non-destructive flags, partial-failure warnings, and disabled-domain isolation in `frontend/src/Indexers.test.tsx`

**Checkpoint**: User Stories 1 and 2 work end-to-end across backend and frontend.

---

## Phase 5: User Story 3 — Scheduled RSS Sync for Passive Discovery (Priority: P1)

**Goal**: Schedule per-enabled-media RSS Sync background tasks strictly for enabled media types, persist per-`(instance_id, media_type)` cursors separately from per-instance daily quotas, fetch 1 page on initial sync and paginate up to 5 pages on subsequent syncs stopping cleanly at `last_seen_guid` with zero duplicate emissions, and emit discovered candidates to `EventBus` and Feature `005`'s listener seam.

**Independent Test**: Execute two+ RSS Sync cycles over multi-page feeds; verify 1-page initial sync, cursor pagination stop with 0 duplicate emissions (`SC-004`), `enable_rss=False` skipping, isolated per-media cursors on a shared indexer, `indexer.rss.discovered` event emission, and zero RSS Sync tasks registered for disabled media types.

### Implementation for User Story 3

- [X] T030 [US3] Implement `IndexerRssSyncService` in `src/media_harvester/core/indexers/rss.py` with per-`(instance_id, media_type)` cursor persistence, `enable_rss` filtering, quota checks/increments, 1-page initial sync emitting latest candidates and storing `last_seen_guid`, bounded multi-page catch-up (`max_pages=5`) stopping at `last_seen_guid` with zero duplicate emissions, `EventBus.publish("indexer.rss.discovered", ..., media_type=media_type)`, and `register_listener` async hook seam for Feature `005`
- [X] T031 [US3] Register `{media_type}.rss_sync` scheduled tasks strictly for `config.enabled_media_types_tuple` (zero jobs for disabled domains) and wire `app.state.indexer_rss_service` in `src/media_harvester/core/app.py`

### Tests for User Story 3

- [X] T032 [P] [US3] Write integration tests covering 1-page initial sync, multi-page catch-up stopping at `last_seen_guid` with 0 duplicate emissions across cycles (`SC-004`), `enable_rss=False` skipping, isolated per-media cursors on a shared indexer, `EventBus` + Feature `005` listener delivery, zero RSS tasks for disabled domains, and SQLite + optional PostgreSQL `0003` migration upgrade/downgrade in `tests/integration/test_indexer_rss_sync.py`

**Checkpoint**: Passive RSS discovery operates reliably with full domain isolation.

---

## Phase 6: User Story 4 — Custom Website Indexer Extensibility & Strict Descriptor Payload Validation (Priority: P2)

**Goal**: Enable third-party/custom website indexer plugins with custom authentication and authenticated descriptor fetching to plug into unified search with zero core changes (`SC-005`), while enforcing 100% host-boundary descriptor validation (Constitution Principle I, `SC-003`).

**Independent Test**: Load `examples/plugins/custom_site_indexer.py` via Feature `002`'s local drop-in discovery alongside built-in Torznab and Newznab indexers, pass the shared compliance suite, run a unified search, and invoke `fetch_release_payload` against valid `.torrent`, `magnet:`, valid `.nzb`, `302 → magnet:`, HTML login page, corrupt bytes, and `>10 MB` streams to confirm 100% validation enforcement.

### Implementation for User Story 4

- [X] T033 [US4] Implement host-boundary `fetch_release_payload(instance_id, candidate)` in `IndexerOrchestrationService` (`src/media_harvester/core/indexers/service.py`) enforcing `max_daily_grabs` quota checks/increments, `PluginExecutionGuard` isolation, and mandatory post-plugin `validate_release_payload` enforcement
- [X] T034 [P] [US4] Extend shared `assert_plugin_contract_compliance` in `src/media_harvester/core/plugins/testing.py` with `IndexerPlugin` assertions (protocol declaration, `get_capabilities`, `search`, `fetch_rss`, and `fetch_release_payload` descriptor validation)
- [X] T035 [P] [US4] Create documented reference custom website indexer plugin (`plugin_id="custom-site-indexer"`) demonstrating custom cookie/token authentication, JSON feed normalization, and authenticated `.torrent` descriptor fetching (`FR-010`) in `examples/plugins/custom_site_indexer.py`

### Tests for User Story 4

- [X] T036 [P] [US4] Write unit tests for `bencode.py` and `payload.py` covering v1 SHA-1 / v2 SHA-256 / hybrid `info_hash` extraction, `magnet:` base32/hex/btmh normalization, streaming 10 MB cap rejection, HTML login rejection, corrupt/non-NZB/XXE rejection, `302 → magnet:` conversion, and secret-redacted logging (`SC-003`) in `tests/unit/test_bencode_and_payload.py`
- [X] T037 [P] [US4] Add contract and integration tests verifying `examples/plugins/custom_site_indexer.py` loads via Feature 002 local discovery, passes `assert_plugin_contract_compliance`, runs concurrently alongside built-in Torznab/Newznab with zero core changes (`SC-005`), and enforces 100% host-boundary descriptor validation (`SC-003`) in `tests/contract/test_indexer_plugins_contract.py` and `tests/integration/test_indexer_search_and_api.py`

**Checkpoint**: All four user stories are independently complete and verified.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentation alignment, OpenAPI contract verification, full static/test quality gates, and live quickstart smoke validation.

- [X] T038 [P] Update `docs/plugin-sdk.md` documenting the expanded `IndexerPlugin` contract, `BaseIndexerConfig`, `fetch_release_payload` descriptor safety rules, and `examples/plugins/custom_site_indexer.py` guide
- [X] T039 [P] Add OpenAPI 3.1 live schema parity assertion comparing FastAPI `/api/v1/openapi.json` paths and schemas against `specs/003-indexer-framework/contracts/openapi-indexers.yaml` in `tests/contract/test_indexer_plugins_contract.py`
- [X] T040 Run full quality gates across `src/media_harvester/`, `tests/`, `examples/plugins/`, and `frontend/` (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`, `cd frontend && npx tsc --noEmit && npm test && npm run build`) and resolve any issues
- [X] T041 Execute live end-to-end smoke verification per `specs/003-indexer-framework/quickstart.md` (built-in plugin listing, `/api/v1/indexers`, `/api/v1/movies/search`, `404` on disabled `/api/v1/tv/search`, and per-media RSS task registration)

---

## Dependencies & Execution Order

### Phase Dependencies

1. **Setup (Phase 1: T001–T004)**: Starts immediately; `T002`–`T004` run in parallel after `T001`.
2. **Foundational (Phase 2: T005–T013)**: Depends on Phase 1; **BLOCKS all User Stories**. Within Phase 2, `T006`/`T007`/`T009`/`T010`/`T011`/`T012` run in parallel once `T005` establishes the canonical contract types; `T008` follows `T007`.
3. **User Story 1 (Phase 3: T014–T023)**: Depends on Phase 2. MVP deliverable.
4. **User Story 2 (Phase 4: T024–T029)**: Depends on Phase 2 + `T018`/`T019` (shares `IndexerOrchestrationService` and API schemas from US1).
5. **User Story 3 (Phase 5: T030–T032)**: Depends on Phase 2 + `T017` (built-in indexers); independent of US2 search endpoints/UI.
6. **User Story 4 (Phase 6: T033–T037)**: Depends on Phase 2 (`T009`/`T010`/`T011`) + `T018`; `T034`/`T035`/`T036` run in parallel.
7. **Polish (Phase 7: T038–T041)**: Depends on completion of US1–US4.

### Parallel Opportunities Per Story

```text
Phase 2 (Foundational):
  Parallel: T006 (models.py), T007 (db/models.py), T009 (bencode.py), T010 (payload.py), T011 (quotas.py), T012 (cache.py)

Phase 3 (US1 — Torznab/Newznab & Capabilities):
  Parallel: T014 (nab.py), T015 (torznab.py), T016 (newznab.py)
  Parallel Tests: T022 (test_nab_xml_parser.py), T023 (test_indexer_plugins_contract.py)

Phase 4 (US2 — Concurrent Search & UI):
  Parallel Tests: T027 (test_indexer_cache_and_quotas.py), T028 (test_indexer_search_and_api.py), T029 (frontend/src/Indexers.test.tsx)

Phase 6 (US4 — Custom Site & Descriptor Validation):
  Parallel: T034 (plugins/testing.py), T035 (examples/plugins/custom_site_indexer.py), T036 (test_bencode_and_payload.py)
```

### Implementation Strategy

- **MVP First**: Complete Phases 1–3 (`T001`–`T023`) to deliver working Torznab + Newznab built-in plugins, capabilities discovery/caching, `/api/v1/indexers`, and enhanced `PluginsPage` inspection.
- **Incremental Full Delivery**: Layer Phase 4 (concurrent fan-out search + per-media Interactive Search UI), Phase 5 (isolated per-media RSS Sync), Phase 6 (custom website reference plugin + host-boundary descriptor guard), and Phase 7 (SDK docs + OpenAPI parity + full verification gate).
