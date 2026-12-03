---

description: "Actionable, dependency-ordered implementation tasks for Feature 012: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling"
---

# Tasks: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling (`012-multi-instance-federation-scaling`)

**Input**: Design documents from `/specs/012-multi-instance-federation-scaling/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/fleet-scaling-api.md](contracts/fleet-scaling-api.md), [quickstart.md](quickstart.md)

**Tests**: Explicitly required by Constitution Principle VII and `spec.md` (`SC-001`–`SC-007`) — includes unit tests for manifest secret sandboxing, sync diffing, peer caching, and per-instance metrics; contract tests for the built-in Redis `TaskQueueBackendPlugin`; async ASGI E2E tests covering 3-instance fleets, same-domain coexistence, split web+worker scaling, crash lease recovery, offline peer isolation, probes, and metrics; and Vitest UI tests.

**Organization**: Tasks are grouped by User Story (`US1`–`US4`) in priority order so each slice can be implemented and validated independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`, `[US4]`) — omitted for Setup, Foundational, and Polish phases
- Exact file paths included in every task description

---

## Phase 1: Setup (Dependencies & Instance Configuration)

**Purpose**: Add lightweight async Redis & Prometheus dependencies and extend `InstanceConfig` with fleet sync, peer switcher, external broker, and metrics settings.

- [X] T001 Add `redis>=5.2,<6` and `prometheus-client>=0.21,<1` to `pyproject.toml` and sync `uv.lock`
- [X] T002 [P] Add fleet sync (`shared_config_source`, `shared_config_sync_interval_seconds`, `sync_secret_allowed_dirs`), peer switcher (`peer_instances`, `peer_health_poll_interval_seconds`, `peer_health_timeout_seconds`), Redis queue (`task_queue_redis_url`), and metrics (`metrics_enabled`, `metrics_public`) configuration options to `InstanceConfig` in `src/media_harvester/core/config.py`

---

## Phase 2: Foundational (Persistence, Fleet Models & Sandboxed Secret Resolver)

**Purpose**: Establish core fleet sync persistence tables (`0007_fleet_federation_and_sync`), typed manifest/peer DTOs, and allowlist-sandboxed `${ENV_VAR}` / `file://` secret substitution before any user story begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Add `SharedSyncBinding` and `SharedSyncRun` SQLAlchemy 2.x ORM models to `src/media_harvester/core/db/models.py`
- [X] T004 Create core Alembic migration `0007_fleet_federation_and_sync` (revising `0006_notifications`, compatible with SQLite WAL and PostgreSQL 16+ with `db_schema` isolation) in `src/media_harvester/core/db/migrations/versions/0007_fleet_federation_and_sync.py`
- [X] T005 [P] Define Pydantic v2 fleet manifest, binding, sync run, and peer DTOs (`SharedInfraManifest`, `SharedPluginResourceSpec`, `SharedRemotePathMappingSpec`, `SharedNotificationResourceSpec`, `SharedSyncBindingDTO`, `SharedSyncRunDTO`, `SharedSyncStatusDTO`, `PeerInstanceConfig`, `PeerHealthSnapshotDTO`) in `src/media_harvester/core/fleet/models.py` and export package symbols in `src/media_harvester/core/fleet/__init__.py`
- [X] T006 [P] Implement allowlist-sandboxed `${ENV_VAR}` and `file://...` secret substitution resolver (`ManifestSecretResolver`, blocking path traversal and symlink escapes outside `sync_secret_allowed_dirs`, registering all resolved values with `get_secret_registry()`, `Q4`) in `src/media_harvester/core/fleet/secrets.py`

**Checkpoint**: Database schema, fleet models, and sandboxed secret resolution are ready for independent user story implementation.

---

## Phase 3: User Story 1 - Deploy a Dedicated Multi-Instance Fleet with Shared Declarative Config Sync (Priority: P1) 🎯 MVP

**Goal**: Deliver the declarative Shared Infrastructure Config Sync engine reconciling Download Clients, Indexers, Remote Path Mappings, and Notification Targets across dedicated instances while preserving local per-domain overrides, enforcing managed-field write protection (`409 Conflict`), and surfacing `"Managed by Shared Sync"` badges and admin sync controls in the UI.

**Independent Test**: Boot 3 dedicated single-domain instances (`movies`, `audiobooks`, `tv`) referencing a shared `shared-infra.yaml` with `${ENV}` and `file://` secrets; verify each instance upserts shared resources while preserving local categories/overrides, blocks conflicting edits to synced connection fields, skips disabled-domain items, and safely disables entries removed from the manifest (`Q3`).

### Tests for User Story 1 ⚠️

- [X] T007 [P] [US1] Write unit tests for manifest validation, duplicate `sync_id` rejection, allowlist-sandboxed `file://` & `${ENV}` secret resolution (`Q4`), disabled-domain skipping, local override preservation, and `on_missing` (`disable`/`detach`/`delete`, `Q3`) in `tests/unit/test_fleet_sync.py`

### Implementation for User Story 1

- [X] T008 [US1] Implement `SharedConfigSyncService` (atomic YAML/JSON local file & read-only HTTP fetch, SHA-256 content-hash idempotency, upserting Download Clients, Indexers, Remote Path Mappings, and Notification Targets while preserving local overrides, `on_missing` lifecycle handling, and `SharedConfigSyncHealthCheck`) in `src/media_harvester/core/fleet/sync.py`
- [X] T009 [US1] Surface `managed_by`, `sync_id`, and `locked_fields` on `PluginInstanceDTO`, `NotificationTargetDTO`, and `RemotePathMappingDTO`, enforce `SharedSyncBinding` write/delete lock protection centrally via `ManagedResourceConflictError` inside `PluginInstanceService` (`update_instance` / `delete_instance` with an internal `allow_managed_mutation` bypass for sync reconciliation) and `DownloadOrchestrationService.delete_remote_path_mapping()` (while keeping local overrides editable), and map `ManagedResourceConflictError` to HTTP `409 Conflict` across `src/media_harvester/core/api/plugins.py`, `src/media_harvester/core/api/indexers.py`, `src/media_harvester/core/api/downloads.py`, and `src/media_harvester/core/notifications/router.py`
- [X] T010 [US1] Implement `/api/v1/fleet/sync`, `/api/v1/fleet/sync/status`, `/api/v1/fleet/sync/history` (admin-only) and `/api/v1/fleet/peers` endpoints in `src/media_harvester/core/fleet/router.py` and mount the fleet router in `src/media_harvester/core/api/router.py`
- [X] T011 [P] [US1] Create typed `/api/v1/fleet/*` frontend API client in `frontend/src/api/fleet.ts`, extend `frontend/src/api/client.ts` with `has_peers` and `managed_by`/`sync_id`/`locked_fields`, and display `"Managed by Shared Sync"` badges and locked-field guidance in `frontend/src/pages/PluginsPage.tsx`
- [X] T012 [US1] Build admin `<FleetSyncPanel />` (sync source summary, last run counts, managed bindings table, and manual "Sync Now" trigger) in `frontend/src/components/FleetSyncPanel.tsx` and mount it in `frontend/src/pages/SettingsPage.tsx`

**Checkpoint**: User Story 1 delivers a complete, independently testable Shared Infrastructure Config Sync MVP across backend, REST API, and React UI.

---

## Phase 4: User Story 2 - Seamless Cross-Instance Peer Navigation Switcher (Priority: P2)

**Goal**: Deliver optional server-side cached peer health probing against unauthenticated `/readyz` & `/healthz` endpoints (`Q5`) and the non-blocking `<PeerSwitcher />` navigation component in `ShellLayout`.

**Independent Test**: Configure `peer_instances` on Instance A (`movies`) pointing to Instance B (`audiobooks`) and Instance C (`tv`); verify `<PeerSwitcher />` displays peer links with domain accents and cached `healthy`/`degraded`/`unreachable` indicators, hides completely when no peers are configured, and adds `< 5 ms` latency when Instance B goes offline.

### Implementation & Frontend Tests for User Story 2

- [X] T013 [P] [US2] Implement non-blocking `PeerHealthService` (deduplicating local `instance_id`, probing unauthenticated peer `/readyz` and `/healthz` on cached 30s background interval with 2s timeout, mapping `healthy`/`degraded`/`unreachable`, `Q5`) in `src/media_harvester/core/fleet/peers.py` and expose `has_peers` on `BootstrapResponse` in `src/media_harvester/core/api/schemas.py` and `src/media_harvester/core/api/system.py`
- [X] T014 [P] [US2] Build `<PeerSwitcher />` component displaying configured peer instances with domain accents and cached health status dots in `frontend/src/components/PeerSwitcher.tsx` and mount conditionally in `frontend/src/components/ShellLayout.tsx` when `bootstrap.has_peers` is true
- [X] T015 [P] [US2] Write Vitest + React Testing Library tests for `<PeerSwitcher />` (healthy/degraded/unreachable indicators, hidden when unconfigured), `<FleetSyncPanel />` (sync status + manual sync action), and `"Managed by Shared Sync"` badges in `frontend/src/__tests__/FleetPeerSwitcher.test.tsx`

**Checkpoint**: User Stories 1 AND 2 deliver declarative fleet sync plus seamless, fault-isolated cross-instance navigation.

---

## Phase 5: User Story 3 - Split Web and Background Worker Horizontal Scaling (Priority: P2)

**Goal**: Deliver the built-in `RedisTaskQueueBackend` + `RedisTaskQueuePlugin` (`Q2`) alongside hardened zero-broker `DatabaseTaskQueue` (`SKIP LOCKED`) and clean `process_role` (`all` | `web` | `worker`) execution wiring.

**Independent Test**: Run `role=web` + 2x `role=worker` against both the shared database queue and the built-in Redis `TaskQueueBackendPlugin`; enqueue 100 concurrent tasks and verify 0 duplicate executions, full System Tasks visibility, and automatic lease recovery after a simulated worker crash.

### Contract Tests & Implementation for User Story 3

- [X] T016 [P] [US3] Write contract tests for `RedisTaskQueueBackend` and `RedisTaskQueuePlugin` (enqueue, zero-duplicate multi-worker claim across 100 jobs, heartbeat renewal, crash lease reaping, singleton conflict, health check disconnect, plus optional live Redis test via `HARVESTER_TEST_REDIS_URL`) in `tests/contract/test_redis_task_queue.py`
- [X] T017 [US3] Implement `RedisTaskQueueBackend` (instance-namespaced Redis List + atomic `SET NX EX` lease keys paired with durable DB `ScheduledTask`/`TaskRun` persistence) and `RedisTaskQueuePlugin(TaskQueueBackendPlugin)` (`Q2`) in `src/media_harvester/core/tasks/redis_queue.py`, register it in `src/media_harvester/core/plugins/builtins.py`, and auto-wire discovered `TaskQueueBackendPlugin` adapters in `src/media_harvester/core/tasks/registry.py`
- [X] T018 [US3] Wire `SharedConfigSyncService` (startup sync, `core.shared_config_sync` scheduled task, health check), `PeerHealthService` (background poller & shutdown), discovered `TaskQueueBackendPlugin` resolution, and clean `process_role` (`all` | `web` | `worker`) lifecycle handling in `src/media_harvester/core/app.py` and `src/media_harvester/cli.py` (adding a `media-harvester worker` CLI alias for `serve --role worker` so worker pods serve `/healthz`, `/readyz`, and `/metrics` probes alongside the `TaskRunner` worker loop while `web` serves HTTP API/SPA without starting the worker polling loop)

**Checkpoint**: User Story 3 enables zero-duplicate horizontal worker scaling on both PostgreSQL `SKIP LOCKED` and Redis.

---

## Phase 6: User Story 4 - Production Health Probes, Operational Metrics & Reference Fleet Topologies (Priority: P2)

**Goal**: Deliver root `/healthz` liveness and `/readyz` readiness probes, opt-in per-instance Prometheus `/metrics` (`Q1`), 4 reference Docker Compose stacks (`FR-011`), Kubernetes Helm chart parity, and full multi-instance E2E integration verification.

**Independent Test**: Probe `/healthz`, `/readyz`, and `/metrics` on running instances; verify `/readyz` returns `503` on DB or Redis disconnect; verify `/metrics` enforces admin/API-key auth by default and exports labeled secret-free series; validate all 4 Docker Compose stacks and Helm chart topologies.

### Tests, Observability & Deployment Artifacts for User Story 4

- [X] T019 [P] [US4] Write unit tests for `PeerHealthService` (self-dedup, cached offline fault isolation, `Q5` status mapping) and `MetricsService` (isolated per-app `CollectorRegistry`, auth enforcement `Q1`, secret-free exposition) in `tests/unit/test_observability_and_peers.py`
- [X] T020 [P] [US4] Implement per-instance `MetricsService` (`prometheus-client` `CollectorRegistry`, HTTP request counters/histograms, EventBus listeners for indexers/imports/tasks, on-scrape DB & cache gauges for download queue depth, task queue depth, plugin circuit states, sync status, and peer health) in `src/media_harvester/core/observability/metrics.py` and `src/media_harvester/core/observability/__init__.py`
- [X] T021 [US4] Implement root `/healthz` (liveness), `/readyz` (DB + task queue readiness), and opt-in `/metrics` (`metrics_enabled`, authenticated by default unless `metrics_public=True`, `Q1`) in `src/media_harvester/core/observability/router.py` and mount root routes + HTTP metrics middleware (bypassing SPA fallback) in `src/media_harvester/core/app.py`
- [X] T022 [P] [US4] Create the 4 reference Docker Compose topologies (`deploy/compose/single-media/docker-compose.yml`, `deploy/compose/fleet-5-instances/docker-compose.yml` + `deploy/compose/fleet-5-instances/shared-infra.yaml` + `deploy/compose/fleet-5-instances/Caddyfile`, `deploy/compose/split-web-worker-redis/docker-compose.yml`, and `deploy/compose/combined-homelab/docker-compose.yml`) (`FR-011`)
- [X] T023 [P] [US4] Update Kubernetes Helm chart (`charts/media-harvester/values.yaml`, `charts/media-harvester/templates/configmap.yaml`, `charts/media-harvester/templates/secret.yaml`, `charts/media-harvester/templates/deployment.yaml`, `charts/media-harvester/templates/_helpers.tpl`) to expose non-secret `config.fleet.*` and `config.metrics.*` in `ConfigMap`, place `secret.taskQueueRedisUrl` (`HARVESTER_TASK_QUEUE_REDIS_URL`) in `Secret` (`hasManagedSecret` parity), and wire `/healthz` liveness + `/readyz` readiness probes
- [X] T024 [US4] Write comprehensive async ASGI E2E integration test suite covering 3-instance fleet shared config sync & credential rotation (`SC-001`), same-domain `movies-hd`/`movies-4k` coexistence (`SC-002`), split `web` + 2x `worker` executing 100 jobs with 0 duplicates across DB & Redis backends (`SC-003`), worker crash lease recovery (`SC-004`), offline peer fault isolation (`SC-005`), `/healthz`/`/readyz` outage & `/metrics` auth/redaction (`SC-006`), secret sandboxing & disabled-domain skip (`SC-007`), and SQLite + optional PostgreSQL `0007_fleet_federation_and_sync` migration in `tests/integration/test_fleet_federation_e2e.py`

**Checkpoint**: All 4 User Stories are verified end-to-end across backend, plugins, migrations, frontend, Docker Compose, and Kubernetes Helm.

---

## Phase 7: Polish & Full Verification Gates

**Purpose**: Pass every repository-wide lint, strict typecheck, test, build, Helm lint, and Compose validation gate.

- [X] T025 Run full backend verification gates (`uv run ruff check src tests examples scripts`, `uv run mypy src tests examples`, `uv run pytest -q`) and resolve any issues
- [X] T026 Run full frontend, Helm, and Docker Compose verification gates (`cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`, `helm lint --strict charts/media-harvester`, and YAML/Compose syntax validation of `deploy/compose/*`)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup, `T001`–`T002`)**: Starts immediately (`T002` parallel with `T001`).
- **Phase 2 (Foundational, `T003`–`T006`)**: Depends on Phase 1; **BLOCKS** all user stories (`T005` and `T006` parallelize cleanly alongside `T003`–`T004`).
- **Phase 3 (`US1`, `T007`–`T012`)**: Depends on Phase 2; `T007` and `T011` run in parallel with backend sync service implementation (`T008` -> `T009` -> `T010`).
- **Phase 4 (`US2`, `T013`–`T015`)**: Depends on Phase 2 (`T013`, `T014`, `T015` parallelize cleanly; integrates with `/api/v1/fleet/peers` from `T010`).
- **Phase 5 (`US3`, `T016`–`T018`)**: Depends on Phase 1–2 (`T016` contract tests before/parallel with `T017` -> `T018`).
- **Phase 6 (`US4`, `T019`–`T024`)**: Depends on Phase 2 (`T019`, `T020`, `T022`, `T023` parallelize cleanly before `T021` -> `T024`).
- **Phase 7 (Polish, `T025`–`T026`)**: Depends on all user stories completing cleanly.

### Parallel Opportunities per User Story

```bash
# US1 parallel batch:
T007 (tests/unit/test_fleet_sync.py) + T011 (frontend/src/api/fleet.ts + PluginsPage.tsx)

# US2 parallel batch:
T013 (core/fleet/peers.py + system bootstrap) + T014 (PeerSwitcher.tsx + ShellLayout.tsx) + T015 (FleetPeerSwitcher.test.tsx)

# US4 parallel batch:
T019 (test_observability_and_peers.py) + T020 (core/observability/metrics.py) + T022 (deploy/compose/*) + T023 (charts/media-harvester/*)
```

---

## Implementation Strategy

1. **MVP First (`Phases 1–3`, `T001`–`T012`)**: Delivers `0007_fleet_federation_and_sync`, sandboxed secret resolution (`Q4`), Shared Declarative Config Sync (`Q3`), `409 Conflict` managed-field protection, `"Managed by Shared Sync"` UI badges, and `<FleetSyncPanel />`.
2. **Fleet UX & Horizontal Scale (`Phases 4–5`, `T013`–`T018`)**: Adds non-blocking server-side peer probing (`Q5`) + `<PeerSwitcher />`, built-in `RedisTaskQueuePlugin` (`Q2`), and clean `all`/`web`/`worker` role wiring.
3. **Production Observability, Topologies & Verification (`Phases 6–7`, `T019`–`T026`)**: Adds `/healthz`, `/readyz`, opt-in `/metrics` (`Q1`), 4 Docker Compose reference stacks, Helm chart parity, full E2E integration suite (`SC-001`–`SC-007`), and CI quality gates.
