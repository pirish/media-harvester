---

description: "Actionable, dependency-ordered task list for Core Platform & Composable Instance Runtime"
---

# Tasks: Core Platform & Composable Instance Runtime

**Input**: Design documents from `/specs/001-core-platform-runtime/`

**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories), `research.md`, `data-model.md`, `contracts/openapi-core-v1.yaml`, `contracts/protocols.md`, `quickstart.md`

**Tests**: Included across unit, contract, and integration suites per Constitution Principle VII (Contract-First Testing) and Feature Success Criteria (`SC-001`–`SC-006`).

**Organization**: Tasks are grouped by user story (P1 → P2) to enable independent implementation, verification, and incremental delivery.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: Which user story this task belongs to (`US1`, `US2`, `US3`, `US4`, `US5`)
- Include exact file paths in descriptions

## Path Conventions

- **Backend Python package**: `src/media_harvester/` (`core/` + `media/<domain>/`)
- **Frontend SPA**: `frontend/src/` (built into `frontend/dist/` and served by FastAPI)
- **Backend tests**: `tests/unit/`, `tests/contract/`, `tests/integration/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Initialize repository layout, Python/Node toolchains, linting/typechecking gates, container packaging, and shared test fixtures.

- [X] T001 Create repository package directories (`src/media_harvester/core/`, `src/media_harvester/media/`, `tests/unit/`, `tests/contract/`, `tests/integration/`) and package `__init__.py` markers per `specs/001-core-platform-runtime/plan.md`
- [X] T002 Initialize Python 3.12+ project dependencies (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `alembic`, `aiosqlite`, `asyncpg`, `structlog`, `argon2-cffi`, `authlib`, `cryptography`, `pyyaml`, `typer`), dev/test extras, and `media-harvester` CLI entry point in `pyproject.toml`
- [X] T003 [P] Initialize React 19 + TypeScript (strict) + Vite 6 + React Router v7 + TanStack Query v5 + Vitest frontend workspace in `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, and `frontend/index.html`
- [X] T004 [P] Configure strict static analysis (`mypy --strict`), linting/formatting (`ruff`), and `pytest`/`pytest-asyncio` markers (`unit`, `contract`, `integration`, `postgres`) in `pyproject.toml`
- [X] T005 [P] Create multi-stage multi-arch container packaging supporting `HARVESTER_ENABLED_MEDIA_TYPES` and `HARVESTER_PROCESS_ROLE` in `Dockerfile` and `.dockerignore`
- [X] T006 [P] Create shared async pytest fixtures (isolated temp SQLite instances, ASGI `httpx.AsyncClient` factory, optional `HARVESTER_TEST_POSTGRES_URL` fixture) in `tests/conftest.py`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Core runtime infrastructure required before ANY user story can be implemented.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T007 Implement `InstanceConfig` (`pydantic-settings` v2 custom source chain `CLI > Environment > YAML/TOML > Defaults`), strict non-empty `enabled_media_types` validation, derived `instance_mode`, and `db_schema` identifier validation in `src/media_harvester/core/config.py`
- [X] T008 [P] Implement optional Fernet encryption-at-rest (`enc:v1:` / `plain:` prefixing, HKDF key derivation, missing-key fail-fast) and SHA-256 token hashing utilities in `src/media_harvester/core/crypto.py`
- [X] T009 [P] Implement `structlog` structured logging (`json`/`console`), `contextvars` correlation IDs (`request_id`, `task_run_id`), rotating log file handler, and `RedactingProcessor` (key-name, URL-credential, and runtime secret registry redaction) in `src/media_harvester/core/logging.py`
- [X] T010 Implement SQLAlchemy 2.x async declarative base, UTC timestamp mixins, and async engine/session factory with SQLite WAL pragmas (`journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=15000`, `foreign_keys=ON`) in `src/media_harvester/core/db/base.py` and `src/media_harvester/core/db/engine.py`
- [X] T011 Define all 8 core SQLAlchemy 2.x ORM models (`ScopedSetting`, `ScheduledTask`, `TaskRun`, `HealthCheckResult`, `UserAccount`, `RoleBinding`, `ApiKey`, `AuthSession`) with composite keys, check constraints, and indexes per `specs/001-core-platform-runtime/data-model.md` in `src/media_harvester/core/db/models.py`
- [X] T012 Configure Alembic async migration environment (`version_table_schema`, `include_schemas=True`, conditional media `version_locations` hook), create initial core revision, and implement startup auto-migration / version-mismatch guard in `src/media_harvester/core/db/migrations/env.py`, `src/media_harvester/core/db/migrations/versions/0001_initial_core.py`, and `src/media_harvester/core/db/migrate.py`
- [X] T013 [P] Define `MediaModule` protocol and `MediaModuleDescriptor` model per `specs/001-core-platform-runtime/contracts/protocols.md` in `src/media_harvester/core/modules/contracts.py`
- [X] T014 [P] Implement `ScopedSettingService` (partitioned `core` vs `media:{media_type}` CRUD, write-only masked secret readback, preserve-on-null/masked update, and Fernet encryption/decryption) in `src/media_harvester/core/settings/service.py`
- [X] T015 [P] Implement in-process async `EventBus` with per-subscriber RBAC `allowed_media_types` filtering in `src/media_harvester/core/events.py`
- [X] T016 [P] Define core Pydantic v2 API request/response schemas matching `specs/001-core-platform-runtime/contracts/openapi-core-v1.yaml` in `src/media_harvester/core/api/schemas.py`
- [X] T017 Implement FastAPI application factory (`create_app`), startup/shutdown lifespan, `mount_compat_router` hook, SPA static serving (without intercepting `/api/*`), and `/api/v1` router aggregator in `src/media_harvester/core/app.py` and `src/media_harvester/core/api/router.py`
- [X] T018 Implement Typer CLI (`serve`, `db migrate`, `config check`) wiring CLI flag overrides into `InstanceConfig` in `src/media_harvester/cli.py`

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Boot as a Single Dedicated Media-Type Instance (Priority: P1) 🎯 MVP

**Goal**: Boot a single dedicated media-type instance (e.g., `audiobooks` or `movies`) in `< 3 seconds` that exposes strictly that domain's API routes, workspace UI, theme accent, settings scope, and background tasks while leaving disabled domains completely unmounted.

**Independent Test**: Start a fresh server with `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`, query `/api/v1/system/bootstrap`, `/api/v1/system/status`, `/api/v1/audiobooks/status`, and `/api/v1/movies/status`, and verify `instance_mode: "single"`, `404` on disabled routes, zero disabled tasks, and direct boot into the violet-accented Audiobooks workspace.

### Tests for User Story 1

- [X] T019 [P] [US1] Write unit tests for `InstanceConfig` precedence (`CLI > Env > YAML/TOML > Defaults`) and empty/invalid `enabled_media_types` fail-fast validation in `tests/unit/test_config.py`
- [X] T020 [P] [US1] Write unit tests for `MediaModuleRegistry` conditional mounting and zero-footprint disabled domain isolation in `tests/unit/test_module_registry.py`
- [X] T021 [P] [US1] Write integration tests verifying single-media cold start (< 3s), `instance_mode: "single"`, `404 Not Found` on disabled media routes, and zero disabled scheduled tasks in `tests/integration/test_single_instance.py`

### Implementation for User Story 1

- [X] T022 [US1] Implement `MediaModuleRegistry` loading and mounting routers, tasks, health checks, and migrations strictly for `config.enabled_media_types` in `src/media_harvester/core/modules/registry.py`
- [X] T023 [P] [US1] Implement shared foundational media-domain router helper (`GET /api/v1/{media_type}/status` and domain descriptor metadata) in `src/media_harvester/media/_scaffold.py`
- [X] T024 [P] [US1] Implement foundational `movies` (amber `#f59e0b`) and `audiobooks` (violet `#8b5cf6`) `MediaModule` modules with status routers and sample ping tasks in `src/media_harvester/media/movies/module.py` and `src/media_harvester/media/audiobooks/module.py`
- [X] T025 [P] [US1] Implement foundational `tv` (cyan `#06b6d4`), `music` (emerald `#10b981`), and `books` (terracotta `#ea580c`) `MediaModule` modules in `src/media_harvester/media/tv/module.py`, `src/media_harvester/media/music/module.py`, and `src/media_harvester/media/books/module.py`
- [X] T026 [US1] Implement `GET /api/v1/system/bootstrap` and `GET /api/v1/system/status` endpoints reporting runtime identity, `instance_mode`, `enabled_media_types`, and active workspaces in `src/media_harvester/core/api/system.py`
- [X] T027 [P] [US1] Implement typed frontend API client (`fetchBootstrap`, `fetchSystemStatus`, `fetchScopedSettings`, `upsertScopedSettings`) in `frontend/src/api/client.ts`
- [X] T028 [P] [US1] Implement lazy workspace registry (`WORKSPACE_LOADERS` via `React.lazy`), shared `WorkspaceShell`, and Movies/Audiobooks lazy workspace shells in `frontend/src/workspaces/registry.ts`, `frontend/src/workspaces/WorkspaceShell.tsx`, `frontend/src/workspaces/movies/index.tsx`, and `frontend/src/workspaces/audiobooks/index.tsx`
- [X] T029 [US1] Implement `ShellLayout` (direct single-workspace landing with theme accent variables and zero workspace switcher) and root `App.tsx` bootstrap routing in `frontend/src/components/ShellLayout.tsx`, `frontend/src/App.tsx`, and `frontend/src/main.tsx`

**Checkpoint**: User Story 1 (MVP) is independently functional and verifiable end-to-end.

---

## Phase 4: User Story 2 - Run Concurrent Dedicated Instances per Media Type (Priority: P1)

**Goal**: Run up to five dedicated Media Harvester instances simultaneously—one per media type—with distinct runtime identities, isolated SQLite WAL directories or PostgreSQL `db_schema` namespaces, and zero cross-instance lock contention or settings contamination.

**Independent Test**: Launch five dedicated instances concurrently against isolated SQLite directories (and separately against distinct PostgreSQL schemas in one shared DB), write settings concurrently on each instance, and assert zero lock errors and zero cross-instance interference.

### Tests for User Story 2

- [X] T030 [P] [US2] Write integration test launching 5 concurrent dedicated instances (one per media type) on isolated SQLite WAL directories with concurrent settings writes and zero lock/cross-contamination failures in `tests/integration/test_multi_instance_fleet.py`
- [X] T031 [P] [US2] Write PostgreSQL-marked (`@pytest.mark.postgres`) integration test verifying concurrent multi-instance Alembic migrations and isolated read/write operations across distinct `db_schema` namespaces in `tests/integration/test_multi_instance_fleet.py`

### Implementation for User Story 2

- [X] T032 [US2] Implement PostgreSQL per-instance schema isolation (`CREATE SCHEMA IF NOT EXISTS`, `schema_translate_map={None: db_schema}`, and Alembic `version_table_schema`) in `src/media_harvester/core/db/engine.py` and `src/media_harvester/core/db/migrate.py`
- [X] T033 [US2] Implement `GET /api/v1/settings/{scope}` and `PUT /api/v1/settings/{scope}` endpoints returning `404 Not Found` for disabled or invalid media scopes in `src/media_harvester/core/api/settings.py`
- [X] T034 [US2] Expose `instance_id` and `instance_name` consistently across system status, response middleware header (`X-Harvester-Instance-Id`), `structlog` bound context, and SPA header chrome in `src/media_harvester/core/app.py` and `frontend/src/components/ShellLayout.tsx`

**Checkpoint**: User Stories 1 and 2 both pass independently across single and 5-instance concurrent fleet deployments.

---

## Phase 5: User Story 3 - Run a Combined Multi-Media Instance with Isolated Workspaces (Priority: P2)

**Goal**: Enable multiple (or all five) media types inside one Media Harvester instance with a lazy-loaded top-level workspace switcher (`< 500ms` switching), distinct per-media visual accents, non-colliding `media:{media_type}` settings, and non-destructive dormant preservation when a previously enabled media type is toggled off.

**Independent Test**: Boot one instance with `HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks`, verify `instance_mode: "multi"`, switch workspaces with distinct accent colors, verify independent settings writes, verify disabled domains return `404`, and restart with `audiobooks` only then back to `movies,audiobooks` to prove dormant preservation.

### Tests for User Story 3

- [X] T035 [P] [US3] Write integration tests verifying combined multi-media mode (`movies,audiobooks`), independent `media:movies` vs `media:audiobooks` settings, `404` on disabled domains (`tv`, `music`, `books`), and dormant preservation + seamless restoration on disable/re-enable in `tests/integration/test_combined_workspaces.py`
- [X] T036 [P] [US3] Write frontend Vitest tests verifying conditional workspace switcher rendering in `multi` mode, accent token updates, and zero dynamic loading of disabled workspace modules in `frontend/src/App.test.tsx`

### Implementation for User Story 3

- [X] T037 [P] [US3] Implement remaining foundational lazy workspace shells (`tv`, `music`, `books`) with distinct visual accent tokens (`cyan`, `emerald`, `terracotta`) in `frontend/src/workspaces/tv/index.tsx`, `frontend/src/workspaces/music/index.tsx`, and `frontend/src/workspaces/books/index.tsx`
- [X] T038 [P] [US3] Implement write-only masked `SecretField` component for scoped settings forms in `frontend/src/components/SecretField.tsx`
- [X] T039 [US3] Enhance `ShellLayout` with conditional top-level workspace switcher (`instance_mode === "multi"`), last-visited permitted workspace landing, and live `--accent-primary` CSS custom property updates in `frontend/src/components/ShellLayout.tsx`
- [X] T040 [US3] Wire isolated per-media settings editor backed by `/api/v1/settings/media:{media_type}` inside `frontend/src/workspaces/WorkspaceShell.tsx`
- [X] T041 [US3] Enforce non-destructive dormant preservation of disabled media settings and domain tables across restarts (never dropping or deleting disabled domain data) in `src/media_harvester/core/settings/service.py` and `src/media_harvester/core/modules/registry.py`

**Checkpoint**: User Stories 1, 2, and 3 all work independently with verified UI and settings isolation.

---

## Phase 6: User Story 4 - Pragmatic Authentication, Optional Multi-User Access Control & External Sign-In (Priority: P2)

**Goal**: Deliver default `forms` authentication with headless admin bootstrap + permanently locking one-time web setup, rotatable API keys, pragmatic modes (`none`, `basic`, `forms`, `external`), optional multi-user RBAC (`admin`, `curator` w/ per-media settings access, `readonly`), and OIDC/OAuth2 login with configurable break-glass local admin fallback.

**Independent Test**: Exercise fresh-install `/api/v1/auth/setup` lock (`403` on repeat), API key creation/rotation, `none`/`basic`/`forms`/`external` modes, scoped `curator` vs `readonly` RBAC enforcement (`403` on disallowed domains and `core` settings), and mocked OIDC login + local break-glass admin fallback during simulated OIDC outage.

### Tests for User Story 4

- [X] T042 [P] [US4] Write unit tests for `AuthorizationService` RBAC matrix (`admin` full access, `curator` read/write on allowed `media:{type}` library & settings + `core`/user/API-key deny, `readonly` read-only, zero-permitted-media principal) in `tests/unit/test_rbac_policy.py`
- [X] T043 [P] [US4] Write integration tests covering default `forms` auth, headless bootstrap, one-time `/api/v1/auth/setup` lock, API key rotation/revocation, `none`/`basic`/`external` modes, scoped RBAC `403` enforcement, and mocked OIDC PKCE callback + break-glass local admin fallback in `tests/integration/test_auth_rbac_oidc.py`

### Implementation for User Story 4

- [X] T044 [P] [US4] Define `AuthProvider` protocol, `Principal`, `Role`, `AuthMode`, and `AuthorizationService` policy enforcement in `src/media_harvester/core/auth/contracts.py`
- [X] T045 [US4] Implement `AuthService` (Argon2id hashing via `argon2-cffi`, atomic first-run admin bootstrap & setup lock, auto-generated initial rotatable API key, user/role-binding CRUD, and DB-backed opaque session management) in `src/media_harvester/core/auth/service.py`
- [X] T046 [US4] Implement `NoneAuthProvider`, `BasicAuthProvider`, `FormsAuthProvider`, `ExternalHeaderAuthProvider`, and `OIDCAuthProvider` (`authlib` PKCE + claim/group-to-role mapping + `auth_oidc_allow_local_admin_fallback`) in `src/media_harvester/core/auth/providers.py`
- [X] T047 [US4] Implement FastAPI auth and RBAC dependencies (`get_current_principal` checking `X-Api-Key` first then active `AuthProvider`, `require_auth`, `require_admin`, `require_media_access`, `require_settings_access`) in `src/media_harvester/core/auth/dependencies.py`
- [X] T048 [US4] Implement `/api/v1/auth/*` endpoints (`/setup`, `/login`, `/logout`, `/me`, `/oidc/login`, `/oidc/callback`, `/users`, `/api-keys`, `/api-keys/{key_id}/rotate`, `/api-keys/{key_id}`) in `src/media_harvester/core/api/auth.py`
- [X] T049 [US4] Enforce auth/RBAC dependencies across `/api/v1/system/*`, `/api/v1/settings/{scope}`, and `/api/v1/{media_type}/*`, and filter `/api/v1/system/bootstrap` workspaces by principal permissions in `src/media_harvester/core/api/system.py`, `src/media_harvester/core/api/settings.py`, and `src/media_harvester/media/_scaffold.py`
- [X] T050 [P] [US4] Implement one-time first-run administrator setup screen (`SetupPage`) in `frontend/src/pages/SetupPage.tsx`
- [X] T051 [P] [US4] Implement `LoginPage` supporting forms login, OIDC redirect button, and break-glass local admin fallback toggle in `frontend/src/pages/LoginPage.tsx`
- [X] T052 [P] [US4] Implement `ProtectedRoute` (setup redirect, auth gate) and `NoAccessPage` (empty-permissions state for authenticated users with zero permitted enabled media types) in `frontend/src/components/ProtectedRoute.tsx` and `frontend/src/pages/NoAccessPage.tsx`
- [X] T053 [P] [US4] Implement admin `SettingsPage` for `core` scoped settings, user/RBAC role-binding management, and rotatable API key management in `frontend/src/pages/SettingsPage.tsx`
- [X] T054 [US4] Wire `/setup`, `/login`, `/no-access`, `/settings`, and `ProtectedRoute` guards into `frontend/src/App.tsx`

**Checkpoint**: Full authentication, first-run setup security, API key rotation, RBAC scoping, and OIDC + break-glass fallback are independently verified.

---

## Phase 7: User Story 5 - Background Task Scheduling, Pluggable Queueing, System Health & Structured Logs (Priority: P2)

**Goal**: Provide a pluggable `TaskQueueBackend` (built-in `DatabaseTaskQueue` with SQLite async pool + PostgreSQL `SKIP LOCKED`, singleton conflict protection, heartbeat leases, and bounded crash-recovery retries up to `max_attempts`), System Health checks, RBAC-filtered SSE live updates, and redacted structured log viewing/download.

**Independent Test**: Run the shared `TaskQueueBackend` contract suite on both `DatabaseTaskQueue` and a mock external broker, manually trigger a task and verify live SSE status delivery + singleton `409`, expire a task lease to verify `interrupted` -> retry -> `failed` progression, trigger an unwritable `data_dir` health warning, and download logs verifying zero plaintext secrets.

### Tests for User Story 5

- [X] T055 [P] [US5] Write shared `TaskQueueBackend` contract test suite executing against both `DatabaseTaskQueue` (SQLite + optional PostgreSQL `SKIP LOCKED`) and a `MockExternalBrokerBackend` (enqueue, singleton `409`, claim, heartbeat, ack/nack, cancel, stale-lease reap -> `interrupted` -> bounded retry -> `failed`, and unreachable broker health check) in `tests/contract/test_task_queue_contract.py`
- [X] T056 [P] [US5] Write unit tests for Fernet encryption-at-rest (including missing-key startup fail-fast) and `structlog`/status secret redaction in `tests/unit/test_crypto_redaction.py`
- [X] T057 [P] [US5] Write integration tests for manual task triggering, singleton `409`, RBAC-filtered SSE event stream, stale-lease recovery, unwritable `data_dir` health check remediation, and redacted log viewer/download in `tests/integration/test_tasks_health_logs.py`

### Implementation for User Story 5

- [X] T058 [P] [US5] Define `TaskQueueBackend` protocol, `ScheduledTaskDefinition`, `TaskRunDTO`, and `SingletonTaskConflictError` per `specs/001-core-platform-runtime/contracts/protocols.md` in `src/media_harvester/core/tasks/contracts.py`
- [X] T059 [US5] Implement `DatabaseTaskQueue` (SQLite transactional claiming + PostgreSQL `FOR UPDATE SKIP LOCKED`, singleton lock enforcement, lease heartbeats, stale-lease reaper marking `interrupted` and re-enqueuing up to `max_attempts` before terminal `failed`, and retention cleanup) in `src/media_harvester/core/tasks/database_queue.py`
- [X] T060 [US5] Implement `TaskQueueRegistry` (pluggable backend factory with startup health verification) and async `TaskRunner` (scheduler loop, worker loop honoring `process_role`, heartbeat renewal, startup orphan reaping, and `EventBus` publishing) in `src/media_harvester/core/tasks/registry.py` and `src/media_harvester/core/tasks/runner.py`
- [X] T061 [P] [US5] Define `HealthCheck` protocol and implement `HealthService` with built-in checks (`core.data_dir_writable`, `core.database_connectivity`, `core.task_queue_readiness`, `core.auth_security_notice`, `core.oidc_connectivity`) in `src/media_harvester/core/health/contracts.py` and `src/media_harvester/core/health/service.py`
- [X] T062 [US5] Implement `/api/v1/tasks`, `/api/v1/tasks/{task_key}/trigger` (`409` on singleton conflict), `/api/v1/tasks/runs`, and `/api/v1/tasks/runs/{run_id}/cancel` endpoints with RBAC filtering in `src/media_harvester/core/api/tasks.py`
- [X] T063 [US5] Implement `/api/v1/system/health` (`GET`/`POST`), `/api/v1/system/events` (RBAC-filtered SSE), `/api/v1/system/logs`, and `/api/v1/system/logs/download` endpoints in `src/media_harvester/core/api/system.py`
- [X] T064 [US5] Integrate `TaskRunner` startup/shutdown, periodic `HealthService` scheduling, and unreachable external broker readiness check into FastAPI lifespan in `src/media_harvester/core/app.py`
- [X] T065 [P] [US5] Implement browser SSE hook (`useSystemEvents`) with auto-reconnect and TanStack Query live invalidation in `frontend/src/api/events.ts`
- [X] T066 [US5] Implement `SystemStatusPage` (instance identity, System Health diagnostics with remediation steps, live task list with manual trigger/cancel controls, and redacted log viewer/download) in `frontend/src/pages/SystemStatusPage.tsx` and wire `/system` route into `frontend/src/App.tsx`

**Checkpoint**: All five user stories are independently functional and verified.

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: Contract validation, static analysis gates, production SPA bundling, and end-to-end quickstart verification.

- [X] T067 [P] Write OpenAPI 3.1 contract and secret-redaction regression suite validating FastAPI schema alignment against `specs/001-core-platform-runtime/contracts/openapi-core-v1.yaml` in `tests/contract/test_openapi_contract.py`
- [X] T068 [P] Add unit test verifying `mount_compat_router` extension hook cleanly mounts post-MVP compatibility routes without polluting `/api/v1` in `tests/unit/test_module_registry.py`
- [X] T069 Run strict static analysis and linting across `src/`, `tests/`, and `frontend/src/` (`uv run mypy src tests`, `uv run ruff check src tests`, `npm --prefix frontend run typecheck`) and resolve any findings
- [X] T070 Build production SPA assets (`npm --prefix frontend run build`) into `frontend/dist/` and verify FastAPI static serving and SPA route fallback in `src/media_harvester/core/app.py`
- [X] T071 Run full backend (`tests/` via `uv run pytest`) and frontend (`frontend/src/` via `npm --prefix frontend run test`) suites confirming all `SC-001`–`SC-006` gates pass
- [X] T072 Execute and verify all end-to-end validation scenarios documented in `specs/001-core-platform-runtime/quickstart.md`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately.
- **Foundational (Phase 2)**: Depends on Phase 1 completion — **BLOCKS** all user stories (`US1`–`US5`).
- **User Story 1 (Phase 3 — P1 MVP)**: Depends on Phase 2; establishes `MediaModuleRegistry`, foundational media modules, bootstrap/status API, and single-mode SPA shell.
- **User Story 2 (Phase 4 — P1)**: Depends on Phase 2 and `T022`–`T026` (uses foundational media modules and status endpoints to validate 5-instance concurrent fleet + PostgreSQL `db_schema` + `/api/v1/settings/{scope}`).
- **User Story 3 (Phase 5 — P2)**: Depends on Phase 3 (`ShellLayout`, `WorkspaceShell`, `registry.ts`) and `T033` (`/api/v1/settings/{scope}`).
- **User Story 4 (Phase 6 — P2)**: Depends on Phase 2 (`UserAccount`/`RoleBinding`/`ApiKey`/`AuthSession` models) and Phase 3/4 endpoints (`system.py`, `settings.py`, `_scaffold.py`) to wire auth & RBAC guards.
- **User Story 5 (Phase 7 — P2)**: Depends on Phase 2 (`ScheduledTask`/`TaskRun`/`HealthCheckResult` models, `EventBus`, `logging.py`) and integrates with `US4` RBAC filtering on `/api/v1/tasks/*`, `/api/v1/system/events`, and `/api/v1/system/logs*`.
- **Polish (Phase 8)**: Depends on completion of Phases 3–7.

### Within Each User Story

- Write unit/contract/integration tests FIRST and verify they fail before implementation (Constitution Principle VII).
- Protocols/contracts before concrete services/providers.
- Backend services before FastAPI endpoints.
- Frontend API/component primitives before page and router wiring.

### Parallel Opportunities

- **Phase 1**: `T003`, `T004`, `T005`, `T006` can run in parallel after `T001`–`T002`.
- **Phase 2**: `T008`, `T009`, `T013`, `T014`, `T015`, `T016` can run in parallel once `T007` and `T010`–`T011` are defined.
- **Phase 3 (US1)**: Tests `T019`, `T020`, `T021` in parallel; media modules `T023`, `T024`, `T025` in parallel; frontend `T027`, `T028` in parallel with backend `T026`.
- **Phase 4 (US2)**: Integration tests `T030`, `T031` in parallel; `T032` and `T033` can progress in parallel before `T034`.
- **Phase 5 (US3)**: Tests `T035`, `T036` in parallel; frontend `T037`, `T038` in parallel with backend `T041`.
- **Phase 6 (US4)**: Tests `T042`, `T043` in parallel; frontend pages `T050`, `T051`, `T052`, `T053` in parallel with backend `T044`–`T049`.
- **Phase 7 (US5)**: Tests `T055`, `T056`, `T057` in parallel; `T058` + `T061` + `T065` in parallel before wiring `T062`–`T066`.

---

## Parallel Example: User Story 1 (MVP)

```bash
# Launch all User Story 1 tests in parallel:
Task: "T019 [P] [US1] Unit tests for InstanceConfig precedence & fail-fast in tests/unit/test_config.py"
Task: "T020 [P] [US1] Unit tests for MediaModuleRegistry isolation in tests/unit/test_module_registry.py"
Task: "T021 [P] [US1] Integration tests for single-media boot & 404 disabled routes in tests/integration/test_single_instance.py"

# Launch foundational media modules and frontend workspace primitives in parallel:
Task: "T024 [P] [US1] Movies & Audiobooks MediaModule registrations"
Task: "T025 [P] [US1] TV, Music & Books MediaModule registrations"
Task: "T027 [P] [US1] Typed frontend API client in frontend/src/api/client.ts"
Task: "T028 [P] [US1] Lazy workspace registry & Movies/Audiobooks shells"
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete **Phase 1: Setup** (`T001`–`T006`).
2. Complete **Phase 2: Foundational** (`T007`–`T018`).
3. Complete **Phase 3: User Story 1** (`T019`–`T029`).
4. **STOP and VALIDATE**: Run `tests/unit/test_config.py`, `tests/unit/test_module_registry.py`, and `tests/integration/test_single_instance.py` and boot a single-media Audiobooks instance in `< 3 seconds`.

### Incremental Delivery

1. **Setup + Foundational + US1** → Bootable single-media dedicated runtime + lazy SPA MVP.
2. **Add US2** → Verified 5-instance concurrent fleet (SQLite WAL + PostgreSQL `db_schema`) & scoped settings API.
3. **Add US3** → Combined multi-media workspace switcher, all 5 lazy workspace shells, and dormant disable/re-enable preservation.
4. **Add US4** → Complete pragmatic auth, locked first-run setup, rotatable API keys, RBAC scoping, and OIDC + break-glass admin fallback.
5. **Add US5** → Pluggable `TaskQueueBackend` with lease heartbeats & crash-recovery retries, System Health checks, RBAC-filtered SSE, and redacted log viewer/download.
6. **Polish (Phase 8)** → OpenAPI contract tests, strict mypy/ruff/tsc gates, production SPA bundle, and full `quickstart.md` validation.

---

## Notes

- `[P]` tasks operate on separate files with no unmet dependencies and can execute concurrently.
- `[US#]` labels trace every implementation and test task back to its user story in `specs/001-core-platform-runtime/spec.md`.
- Every task includes exact file paths aligned with `specs/001-core-platform-runtime/plan.md`.
- Commit cleanly after each phase or verified checkpoint.
