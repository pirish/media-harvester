---

description: "Actionable, dependency-ordered task list for Plugin Architecture & Registry"
---

# Tasks: Plugin Architecture & Registry

**Input**: Design documents from `/specs/002-plugin-architecture-registry/`

**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories), `research.md`, `data-model.md`, `contracts/openapi-plugins-v1.yaml`, `contracts/plugin-sdk.md`, `quickstart.md`

**Tests**: Included across unit, contract compliance (`assert_plugin_contract_compliance`), integration, and frontend Vitest suites per Constitution Principle VII and Feature Success Criteria (`SC-001`–`SC-005`).

**Organization**: Tasks are grouped by user story (P1 → P2) to enable independent implementation, verification, and incremental delivery.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Which user story this task belongs to (`US1`, `US2`, `US3`, `US4`)
- Include exact file paths in descriptions

## Path Conventions

- **Backend plugin platform**: `src/media_harvester/core/plugins/` + `src/media_harvester/core/api/plugins.py`
- **Reference plugins & SDK docs**: `examples/plugins/` + `docs/plugin-sdk.md`
- **Frontend SPA**: `frontend/src/components/DynamicPluginForm.tsx` + `frontend/src/pages/PluginsPage.tsx`
- **Backend tests**: `tests/unit/`, `tests/contract/`, `tests/integration/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Create plugin package directories, extend runtime configuration, and add relational ORM models.

- [X] T001 Create plugin subpackage and example directories (`src/media_harvester/core/plugins/`, `examples/plugins/`) and `src/media_harvester/core/plugins/__init__.py` per `specs/002-plugin-architecture-registry/plan.md`
- [X] T002 Extend `InstanceConfig` with plugin runtime fields (`plugins_dir`, `plugins_local_enabled`, `plugin_default_timeout_seconds`, `plugin_circuit_failure_threshold`, `plugin_circuit_base_cooldown_seconds`, `plugin_circuit_max_cooldown_seconds`, `plugin_http_proxy_url`, `plugin_http_verify_tls`, `plugin_http_user_agent`) and register `plugin_http_proxy_url` credentials for log redaction in `src/media_harvester/core/config.py` and `src/media_harvester/core/logging.py`
- [X] T003 [P] Add `PluginInstance` and `PluginHealthState` SQLAlchemy 2.x ORM models with priority `1..100` check constraint and indexes per `specs/002-plugin-architecture-registry/data-model.md` in `src/media_harvester/core/db/models.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core plugin contracts, database migration, HTTP helper, schema extractor, and API DTOs required before any user story can execute.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Create Alembic async migration revision `0002_plugin_registry` (revising `0001_initial_core`) creating `plugin_instances` and `plugin_health_states` tables with SQLite WAL and PostgreSQL `db_schema` parity in `src/media_harvester/core/db/migrations/versions/0002_plugin_registry.py`
- [X] T005 [P] Define `PLUGIN_API_VERSION = 1`, `PluginMetadata`, `PluginConfigSchema`, `PluginExecutionPolicy`, `ConnectionTestResult`, `PluginContext`, and all 7 typed base plugin contracts (`IndexerPlugin`, `DownloadClientPlugin`, `MetadataProviderPlugin`, `NotificationPlugin`, `MediaModulePlugin`, `TaskQueueBackendPlugin`, `ApiCompatPlugin`) in `src/media_harvester/core/plugins/contracts.py`
- [X] T006 [P] Implement shared outbound HTTP client factory (`create_plugin_http_client`) enforcing proxy URL, TLS verification, custom User-Agent, request timeout, custom `AsyncBaseTransport` hook, and `429 Retry-After` (numeric seconds and HTTP-date) translation into `PluginRateLimitError` in `src/media_harvester/core/plugins/http.py`
- [X] T007 [P] Write unit tests for `create_plugin_http_client()` verifying proxy URL propagation & credential redaction, `verify_tls`, custom `User-Agent`, custom `AsyncBaseTransport` hook, and numeric/HTTP-date `429 Retry-After` parsing in `tests/unit/test_plugin_http.py`
- [X] T008 [P] Implement declarative schema extractor (`extract_plugin_schema`) converting Pydantic v2 `ConfigSchema` (`SecretStr` and `x-ui` hints) into standardized JSON Schema, ordered `UiFieldHint` list, secret field set, and structured per-field validation error formatter in `src/media_harvester/core/plugins/schema.py`
- [X] T009 [P] Add Pydantic v2 plugin API request/response schemas matching `specs/002-plugin-architecture-registry/contracts/openapi-plugins-v1.yaml` in `src/media_harvester/core/api/schemas.py`
- [X] T010 Mount `/api/v1/plugins` sub-router and expose plugin runtime state attributes (`plugin_registry`, `plugin_guard`, `plugin_service`) in `src/media_harvester/core/api/router.py` and `src/media_harvester/core/app.py`

**Checkpoint**: Foundation ready — user story implementation can now proceed.

---

## Phase 3: User Story 1 - Discover & Load Plugins Without Modifying Core Code (Priority: P1) 🎯 MVP

**Goal**: Automatically discover, validate, and expose plugins at startup from built-ins, `importlib.metadata` entry points, and `<data_dir>/plugins/` (enabled by default, disableable by config), isolating corrupt/incompatible/colliding plugins cleanly with System Health diagnostics.

**Independent Test**: Discover mock plugins via both `importlib.metadata` entry points and `<data_dir>/plugins/`, include an incompatible `api_version=2` plugin, a syntax-error file, and a duplicate `plugin_id`, boot the server, and verify compatible plugins report `available` in `GET /api/v1/plugins` while all fault cases boot cleanly with System Health warnings.

### Tests for User Story 1

- [X] T011 [P] [US1] Write unit tests covering built-in, mocked `importlib.metadata.entry_points`, and local drop-in discovery, disabled `plugins_local_enabled`, incompatible `api_version`, corrupt drop-in syntax/import errors, and duplicate `plugin_id` precedence (`builtin > package > local`) in `tests/unit/test_plugin_discovery.py`

### Implementation for User Story 1

- [X] T012 [US1] Implement startup-only `PluginDiscovery` loader scanning built-ins, all 7 `importlib.metadata` entry-point groups, and local drop-in `.py`/package files via `importlib.util` with per-plugin error isolation in `src/media_harvester/core/plugins/discovery.py`
- [X] T013 [US1] Implement `PluginRegistry` storing discovered `PluginDescriptor` records, resolving available plugin classes, recording `incompatible`/`error`/`collision` diagnostics, cataloging `MediaModulePlugin` definitions for canonical `MediaType` domains (custom non-canonical media types remain outside the 5-domain constitution taxonomy), and exposing discovered `TaskQueueBackendPlugin` and `ApiCompatPlugin` extensions in `src/media_harvester/core/plugins/registry.py`
- [X] T014 [P] [US1] Implement `PluginDiscoveryHealthCheck` surfacing incompatible, corrupt, and colliding plugins in `HealthService` in `src/media_harvester/core/plugins/health.py`
- [X] T015 [US1] Wire startup plugin discovery, `PluginDiscoveryHealthCheck`, and discovered `TaskQueueBackendPlugin`/`ApiCompatPlugin` registration into FastAPI lifespan in `src/media_harvester/core/app.py`
- [X] T016 [US1] Implement `GET /api/v1/plugins` catalog endpoint with `category` and `include_failed` query filters in `src/media_harvester/core/api/plugins.py`
- [X] T017 [P] [US1] Create `< 100`-line reference drop-in plugins (`sample-indexer` and `sample-download-client`) demonstrating metadata, `x-ui` hints, secret fields, and `test_connection()` in `examples/plugins/sample_indexer.py` and `examples/plugins/sample_download_client.py`

**Checkpoint**: User Story 1 (MVP) discovers, validates, and catalogs plugins cleanly with zero crashes on faulty plugins.

---

## Phase 4: User Story 2 - Dynamic Settings Forms & Connection Testing in the Web Interface (Priority: P1)

**Goal**: Render complete configuration forms dynamically from any plugin's JSON Schema + UI hints (with secret masking, conditional fields, and inline per-field validation errors), persist/update plugin configurations with encrypted masked secrets, and support timeout-bounded "Test Connection" on both unsaved drafts (merging existing stored secrets for unchanged masked fields) and saved instances.

**Independent Test**: Fetch `/api/v1/plugins/sample-indexer/schema`, render `DynamicPluginForm` in Vitest verifying ordered fields, conditional `visible_when` inputs, masked secrets, per-field validation errors, saving/updating an instance without exposing secrets, and unsaved draft + saved "Test Connection" with zero per-plugin frontend code.

### Tests for User Story 2

- [X] T018 [P] [US2] Write unit tests for `extract_plugin_schema()` (field ordering, secret detection, enum options, `visible_when` hints, and per-field validation error formatting) in `tests/unit/test_plugin_schema.py`
- [X] T019 [P] [US2] Write frontend Vitest tests for `DynamicPluginForm` (rendering text/integer/boolean/enum/secret fields, conditional `visible_when` toggling, inline per-field errors, and unsaved draft "Test Connection") and `PluginsPage` in `frontend/src/Plugins.test.tsx`

### Implementation for User Story 2

- [X] T020 [US2] Implement `GET /api/v1/plugins/{plugin_id}/schema` returning standardized JSON Schema and ordered `ui_fields` in `src/media_harvester/core/api/plugins.py`
- [X] T021 [US2] Implement core `PluginInstanceService` persistence (`create`, `get`, `list`, `update`), schema validation with per-field errors, secret-field protection (`SecretCipher.protect`/`unprotect`, `SecretRegistry` registration, startup encrypted-row readability verification, `"********"` masking on readback, and partial-update/draft secret hydration) in `src/media_harvester/core/plugins/service.py`
- [X] T022 [US2] Implement `GET/POST /api/v1/plugins/instances`, `GET/PUT /api/v1/plugins/instances/{instance_id}`, and draft/saved connection-testing endpoints (`POST /api/v1/plugins/{plugin_id}/test` with optional `instance_id` secret hydration without persisting changes, and `POST /api/v1/plugins/instances/{instance_id}/test`) returning structured `422` field errors or `ConnectionTestResponse` in `src/media_harvester/core/api/plugins.py`
- [X] T023 [P] [US2] Extend typed frontend API client with plugin catalog, schema, instance CRUD, draft/saved `testConnection`, and `resetCircuit` functions in `frontend/src/api/client.ts`
- [X] T024 [P] [US2] Implement generic `DynamicPluginForm` component rendering fields strictly from `PluginSchemaResponse.ui_fields` (supporting `string`, `integer`, `number`, `boolean`, `enum`, `secret` via `SecretField`, `string_list`, `visible_when`, per-field backend errors, and live draft "Test Connection") in `frontend/src/components/DynamicPluginForm.tsx`
- [X] T025 [US2] Implement `PluginsPage` displaying discovered plugins catalog, configured instances table (status, test & edit actions), and create/edit form powered by `DynamicPluginForm` in `frontend/src/pages/PluginsPage.tsx`
- [X] T026 [US2] Wire `/plugins` route and Platform navigation link into `frontend/src/App.tsx` and `frontend/src/components/ShellLayout.tsx`

**Checkpoint**: User Stories 1 and 2 are completely self-contained, enabling discovery, dynamic UI configuration, encrypted secret persistence, and draft/saved connection testing.

---

## Phase 5: User Story 3 - Fault Isolation, Rate Limiting & Circuit Breaking (Priority: P1)

**Goal**: Wrap every plugin invocation in a persisted fault-isolation guard enforcing timeouts, per-instance token-bucket + `429 Retry-After` rate limiting, and DB-backed circuit breakers (`closed` → `open` → `half_open`) shared across restarts and split `web`/`worker` processes with manual operator reset and System Health integration.

**Independent Test**: Execute parallel calls against hanging, exception-throwing, `429 Retry-After`, and healthy plugin instances; verify timeouts cancel hung calls, healthy parallel calls incur `< 10%` latency overhead, circuit opens after threshold failures and persists across restart, manual `reset-circuit` restores `closed`, and `HealthService` reports degraded circuits.

### Tests for User Story 3

- [X] T027 [P] [US3] Write integration tests verifying timeout cancellation, `< 10%` parallel healthy latency overhead (`SC-002`), unhandled exception isolation, HTTP `429 Retry-After` per-instance throttling, persisted circuit breaker transitions (`closed -> open -> half_open -> closed`) across restarts, manual `reset-circuit`, and startup resilience (`SC-005`) in `tests/integration/test_plugin_fault_isolation.py`

### Implementation for User Story 3

- [X] T028 [US3] Implement `PluginExecutionGuard` with configurable timeout cancellation, per-instance token-bucket rate limiter + persisted `rate_limited_until` (`429 Retry-After`), DB-backed circuit breaker (`closed -> open -> half_open`) with exponential backoff, redacted error normalization, and `EventBus` `plugin.health.updated` emission in `src/media_harvester/core/plugins/guard.py`
- [X] T029 [US3] Implement `PluginInstancesHealthCheck` reporting open circuits, rate-limit cooldowns, `missing_plugin` instances, and unencrypted-secret dev warnings to `HealthService` in `src/media_harvester/core/plugins/health.py`
- [X] T030 [US3] Implement `POST /api/v1/plugins/instances/{instance_id}/reset-circuit` endpoint resetting persisted circuit breaker state and rate-limit cooldown in `src/media_harvester/core/api/plugins.py`
- [X] T031 [US3] Wire `PluginInstancesHealthCheck` and startup `verify_encrypted_plugin_settings_readable()` fail-fast check into FastAPI lifespan in `src/media_harvester/core/app.py`
- [X] T032 [US3] Update `useSystemEvents` SSE hook to invalidate plugin instance/health queries on `plugin.health.updated` events and surface circuit health badge + manual reset button in `frontend/src/api/events.ts` and `frontend/src/pages/PluginsPage.tsx`
- [X] T033 [P] [US3] Implement reusable `assert_plugin_contract_compliance()` compliance harness covering metadata, schema, validation errors, secret masking/preservation, `test_connection()`, timeouts, `429 Retry-After`, and circuit-breaker transitions in `src/media_harvester/core/plugins/testing.py`

**Checkpoint**: Full fault isolation, persisted circuit breakers, and reusable contract compliance harness are verified.

---

## Phase 6: User Story 4 - Scoped Multi-Instance Plugin Configuration per Media Type (Priority: P2)

**Goal**: Complete multi-instance lifecycle with deletion, per-media vs global scoping, ascending priority (`1..100` default `25`, `display_name` tie-break) resolution skipping disabled/open-circuit instances, `missing_plugin` preservation, and RBAC enforcement (`admin`, scoped `curator` read-only on global / write on own media, `readonly`).

**Independent Test**: Create multiple instances of `sample-indexer` with different priorities and media bindings (`movies` vs `audiobooks` vs global), disable one, uninstall a plugin to verify `missing_plugin` preservation, and verify domain resolution ordering and RBAC `403` boundaries for `curator` and `readonly` users.

### Tests for User Story 4

- [X] T034 [P] [US4] Write unit tests for plugin RBAC policy (`admin` full access, `curator` read-only on global instances + CRUD/test/reset strictly on own non-empty permitted media types + `403` on global/multi-domain mutations, `readonly` read-only) in `tests/unit/test_plugin_rbac.py`
- [X] T035 [P] [US4] Write integration tests covering multi-instance CRUD + delete, global vs per-media scoping, ascending priority (`1..100`, default `25`, `display_name` tie-break) resolution skipping disabled/open-circuit instances, ignored disabled media types, secret preservation across partial updates, `missing_plugin` preservation, and RBAC `403` enforcement in `tests/integration/test_plugin_instances_api.py`

### Implementation for User Story 4

- [X] T036 [US4] Add instance deletion (`delete`), dynamic `status` computation (`active`/`disabled`/`missing_plugin`), and `resolve_instances(category, media_type)` priority ordering (`priority ASC, display_name ASC`, skipping disabled and open-circuit instances) in `src/media_harvester/core/plugins/service.py`
- [X] T037 [US4] Implement plugin RBAC enforcement (`can_view_instance`, `can_mutate_instance`, `can_test_draft`) and `DELETE /api/v1/plugins/instances/{instance_id}` plus `category`/`media_type` filtering across plugin endpoints in `src/media_harvester/core/plugins/service.py` and `src/media_harvester/core/api/plugins.py`
- [X] T038 [US4] Add priority (`1..100`), tags, enabled toggle, delete action, per-media-type scope selector (honoring curator RBAC restrictions), and optional advanced execution-policy override fields (`timeout_seconds`, `circuit_failure_threshold`) to `frontend/src/pages/PluginsPage.tsx`
- [X] T039 [P] [US4] Write plugin contract compliance test suite executing `assert_plugin_contract_compliance()` against `examples/plugins/sample_indexer.py`, `examples/plugins/sample_download_client.py`, and mock plugins in `tests/contract/test_plugin_compliance.py`

**Checkpoint**: All four user stories are independently functional and verified end-to-end.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Developer SDK documentation, OpenAPI 3.1 contract verification, static quality gates, production SPA build, and live quickstart validation.

- [X] T040 [P] Write concise Plugin Developer SDK guide covering all 7 contracts, entry-point groups, local drop-in plugins, `x-ui` schema hints, `PluginContext.http_client`, and `assert_plugin_contract_compliance()` in `docs/plugin-sdk.md`
- [X] T041 [P] Extend OpenAPI 3.1 contract and secret-redaction regression suite to verify all `/api/v1/plugins/*` paths against `specs/002-plugin-architecture-registry/contracts/openapi-plugins-v1.yaml` and confirm zero secret leaks across readbacks, failed connection tests, health reports, and logs in `tests/contract/test_openapi_contract.py`
- [X] T042 Run strict static analysis and linting across `src/`, `tests/`, `examples/`, and `frontend/src/` (`uv run mypy src tests examples`, `uv run ruff check src tests examples`, `npm --prefix frontend run typecheck`) and resolve any findings
- [X] T043 Build production frontend bundle (`npm --prefix frontend run build`) into `frontend/dist/` confirming `/plugins` SPA routing and zero per-plugin frontend coupling
- [X] T044 Run full backend (`tests/` via `uv run pytest`) and frontend (`frontend/src/` via `npm --prefix frontend run test`) suites verifying all Feature `001` and `002` (`SC-001`–`SC-005`) gates pass with zero regressions
- [X] T045 Execute runnable validation scenarios in `specs/002-plugin-architecture-registry/quickstart.md` (local drop-in discovery, dynamic schema & draft test, persisted circuit breaker across restart, and startup fault resilience)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — builds directly on shipped Feature `001`.
- **Foundational (Phase 2)**: Depends on Phase 1 — **BLOCKS** all user stories (`US1`–`US4`).
- **User Story 1 (Phase 3 — P1 MVP)**: Depends on Phase 2; establishes startup discovery, `PluginRegistry`, `PluginDiscoveryHealthCheck`, `GET /api/v1/plugins`, and reference example plugins.
- **User Story 2 (Phase 4 — P1)**: Depends on Phase 2 (`schema.py`, `contracts.py`, `http.py`) and `PluginRegistry` (`T013`); self-contained with instance persistence (`create`/`get`/`list`/`update`), `/schema`, draft/saved `/test`, and `DynamicPluginForm` + `PluginsPage`.
- **User Story 3 (Phase 5 — P1)**: Depends on Phase 2 (`0002_plugin_registry`, `http.py`) and integrates with `PluginInstanceService` (`T021`) and `HealthService` (`T014`).
- **User Story 4 (Phase 6 — P2)**: Depends on Phase 4 (`PluginInstanceService` core persistence) and Phase 5 (`PluginExecutionGuard` open-circuit filtering during priority resolution).
- **Polish (Phase 7)**: Depends on Phases 3–6 completion.

### Parallel Opportunities

- **Phase 1**: `T002` and `T003` can run in parallel after `T001`.
- **Phase 2**: `T005`, `T006`, `T007`, `T008`, and `T009` can run in parallel alongside `T004`.
- **Phase 3 (US1)**: `T011`, `T014`, and `T017` can run in parallel with `T012`–`T013`.
- **Phase 4 (US2)**: `T018`, `T019`, `T023`, and `T024` can run in parallel with backend `T020`–`T022`.
- **Phase 5 (US3)**: `T027` and `T033` can run in parallel with `T028`–`T032`.
- **Phase 6 (US4)**: `T034`, `T035`, and `T039` can run in parallel with `T036`–`T038`.
- **Phase 7**: `T040` and `T041` can run in parallel before final `T042`–`T045` checks.

---

## Parallel Example: User Story 2

```bash
# Run unit & frontend tests and independent UI/API client modules in parallel:
Task: "T018 [P] [US2] Unit tests for extract_plugin_schema() in tests/unit/test_plugin_schema.py"
Task: "T019 [P] [US2] Frontend Vitest tests for DynamicPluginForm & PluginsPage in frontend/src/Plugins.test.tsx"
Task: "T023 [P] [US2] Extend frontend/src/api/client.ts with plugin endpoints"
Task: "T024 [P] [US2] Implement DynamicPluginForm in frontend/src/components/DynamicPluginForm.tsx"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete **Phase 1: Setup** (`T001`–`T003`).
2. Complete **Phase 2: Foundational** (`T004`–`T010`).
3. Complete **Phase 3: User Story 1** (`T011`–`T017`).
4. **STOP and VALIDATE**: Confirm drop-in and entry-point plugins load cleanly, faulty plugins isolate cleanly into `HealthService`, and `GET /api/v1/plugins` lists descriptors.

### Incremental Delivery

1. **Setup + Foundational + US1** → Unified discovery & registry catalog MVP.
2. **Add US2** → Self-contained dynamic forms, instance save/edit with encrypted masked secrets, and unsaved draft/saved connection testing.
3. **Add US3** → Persisted fault-isolation guard (timeouts, `429 Retry-After`, DB-backed circuit breakers) + reusable `assert_plugin_contract_compliance()` suite.
4. **Add US4** → Deletion, ascending priority (`1..100`) media-scoped resolution, `missing_plugin` preservation, RBAC enforcement, and advanced execution-policy UI controls.
5. **Polish (Phase 7)** → SDK docs, OpenAPI contract tests, strict `mypy`/`ruff`/`tsc` (including `examples/`), SPA build, and live `quickstart.md` validation.

---

## Notes

- `[P]` tasks operate on independent files with no unmet dependencies and can execute concurrently.
- `[US#]` labels map every test and implementation task back to its user story in `specs/002-plugin-architecture-registry/spec.md`.
- Every task includes exact file paths aligned with `specs/002-plugin-architecture-registry/plan.md`.
- Mark completed tasks `[X]` as each phase finishes.
