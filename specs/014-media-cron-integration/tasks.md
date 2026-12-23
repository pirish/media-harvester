---

description: "Actionable, dependency-ordered implementation tasks for Feature 014: Media-Cron Delegated Processing & Ad-Hoc Integration"
---

# Tasks: Media-Cron Delegated Processing & Ad-Hoc Integration (`014-media-cron-integration`)

**Input**: Design documents from `/specs/014-media-cron-integration/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/media-cron-integration-api.md](contracts/media-cron-integration-api.md), [quickstart.md](quickstart.md)

**Tests**: Explicitly required by Constitution Principle VII and `spec.md` (`SC-001`–`SC-007`) — includes unit tests (path containment/traversal, protocol `426`, RBAC matrix, atomic lease fencing, idempotency, reaper/backoff, Principle-II fallback directives), plugin contract compliance tests (`assert_plugin_contract_compliance` + HMAC webhook + `local_cli` security gate), async ASGI E2E integration tests (SQLite + optional PostgreSQL `0009` migration), and Vitest frontend tests.

**Organization**: Tasks are grouped by User Story (`US1`–`US6`) in priority order so each slice can be implemented and validated independently.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`–`[US6]`) — omitted for Setup, Foundational, and Polish phases
- Exact file paths included in every task description

---

## Phase 1: Setup (Configuration, Triggers & Metrics)

**Purpose**: Add Media-Cron runtime tuning settings, the `on_delegated_job_ready` notification trigger, and Prometheus telemetry counters.

- [X] T001 Add Media-Cron integration runtime settings (`media_cron_worker_stale_seconds`, `media_cron_default_lease_seconds`, `media_cron_reaper_interval_seconds`, `media_cron_job_retention_days`) to `InstanceConfig` in `src/media_harvester/core/config.py`
- [X] T002 [P] Add `"on_delegated_job_ready"` to `NotificationTrigger` in `src/media_harvester/core/plugins/contracts.py` and update trigger support in `src/media_harvester/core/notifications/models.py`
- [X] T003 [P] Add `media_harvester_media_cron_jobs_total` and `media_harvester_media_cron_adhoc_total` Prometheus counters and `media_cron.*` EventBus listener handling in `src/media_harvester/core/observability/metrics.py`

---

## Phase 2: Foundational (Persistence, Migration `0009`, DTOs, Path Validator & Domain Adapters)

**Purpose**: Establish core Media-Cron persistence tables (`0009_media_cron_integration`), per-domain `ImportSettings` delegation extensions, typed Pydantic v2 contracts, canonical path-containment validation, and enabled-domain adapters before user story implementation begins.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Extend `ImportSettings` (`execution_mode`, `media_cron_options_json`) and add `DelegatedImportJob`, `RegisteredIntegrationWorker`, `AdHocIntakeSubmission`, and `ExternalReviewItem` SQLAlchemy 2.x ORM models in `src/media_harvester/core/db/models.py`
- [X] T005 Create core Alembic migration `0009_media_cron_integration` (revising `0008_chatops_messaging`, compatible with SQLite WAL and PostgreSQL 16+ with `db_schema` isolation) in `src/media_harvester/core/db/migrations/versions/0009_media_cron_integration.py`
- [X] T006 [P] Extend `ImportSettingsDTO` with `execution_mode` and `MediaCronOptionsDTO` (including `auto_add_untracked_adhoc` and Books-only conversion flags) in `src/media_harvester/core/importing/models.py`, persist/load them in `src/media_harvester/core/importing/service.py`, and expose them on `GET`/`PUT /api/v1/{media_type}/import-settings` in `src/media_harvester/media/_scaffold.py`
- [X] T007 [P] Define Pydantic v2 Media-Cron integration request/response DTOs (Handshake, WorkerHeartbeat, ManagedDownloadsSnapshot, JobClaimRequest/Response, DelegatedJobPayload, JobHeartbeat, JobComplete, JobFail, AdHocIntake, ReviewEvent, AdminStatus/JobSummary) in `src/media_harvester/core/integrations/media_cron/models.py` and package exports in `src/media_harvester/core/integrations/__init__.py` and `src/media_harvester/core/integrations/media_cron/__init__.py`
- [X] T008 [P] Implement canonical Harvester local path validation, `..`/NUL traversal rejection, and async read-only root-folder containment checks (`validate_canonical_path`, `verify_paths_within_roots`) in `src/media_harvester/core/integrations/media_cron/paths.py`
- [X] T009 [P] Implement enabled-domain Media-Cron delegation adapters (`MediaCronDomainAdapter`, `build_enabled_media_cron_adapters` strictly for boot-enabled domains: authoritative metadata/external IDs/root folder/destination mapping/upgrade existing-file resolution and read-only post-completion library file registration across `movies`, `audiobooks`, `tv`, `music`, `books`) in `src/media_harvester/core/integrations/media_cron/adapters.py`

**Checkpoint**: Database migration `0009`, per-domain `ImportSettings` extensions, DTOs, path validator, and enabled-domain adapters are ready for independent user story implementation.

---

## Phase 3: User Story 1 - Delegate Post-Download Processing & File Transfers to Media-Cron (Priority: P1) 🎯 MVP

**Goal**: Allow opting in per media domain to enqueue durable unified `import_download` jobs instead of running local transfers, supporting atomic single-owner claiming (with `dry_run` preview), fencing lease-token renewal, read-only verified idempotent completion callbacks, centralized notifications, and 100% standalone independence when disabled.

**Independent Test**: Enable `execution_mode="media_cron"` for Movies while leaving Books on `"builtin"`. Complete a Movie download, claim the unified `import_download` job as a `curator` worker (`X-Integration-Protocol: 1`), renew lease, verify stale lease token returns `409`, submit completion callback with `idempotency_key` (and replay it), verify Movie file & History registration + centralized notifications, and confirm Books imports via built-in transfer with zero Media-Cron dependency.

### Unit Tests for User Story 1 ⚠️

- [X] T010 [P] [US1] Write unit tests covering canonical path validation & traversal rejection, protocol header `426 Upgrade Required`, RBAC matrix (`curator`+ domain-scoped vs `readonly` rejected), atomic single-owner leasing & `dry_run` preview, stale `lease_token` `409 Conflict` fencing, and idempotent completion replay in `tests/unit/test_media_cron_integration.py`

### Implementation for User Story 1

- [X] T011 [US1] Add optional `MediaCronDelegationHook` interception and `force_builtin: bool = False` flag at the top of `ImportPipelineService.handle_completed_download` (plus helper to record delegated completion `TrackedLibraryFile` + `MediaHistoryEvent` + centralized notifications) in `src/media_harvester/core/importing/service.py`
- [X] T012 [US1] Implement core `MediaCronIntegrationService` (handshake, worker heartbeat upsert, `enqueue_delegated_import` creating unified `import_download` job with authoritative metadata/paths/recycle bin/`suppress_media_server_notify=True`, atomic PostgreSQL `SKIP LOCKED` / SQLite CAS `claim_jobs` with `dry_run`, fenced `renew_job_lease`, cancellation of open delegated jobs when a tracked download is removed or superseded by a newer upgrade, and read-only path-verified idempotent `complete_job` that guards against removed/superseded downloads before registering library files, history, `imported` status, and notifications) in `src/media_harvester/core/integrations/media_cron/service.py`
- [X] T013 [US1] Implement core `/api/v1/integrations/media-cron` endpoints (`/handshake`, `/workers/heartbeat`, `/jobs/claim`, `/jobs/{job_id}/heartbeat`, `/jobs/{job_id}/complete`) with `X-Integration-Protocol: 1` validation/echo, `curator`+ domain-scoped RBAC, and disabled-domain `404` enforcement in `src/media_harvester/core/integrations/media_cron/router.py` and mount it in `src/media_harvester/core/api/router.py`
- [X] T014 [US1] Wire `MediaCronIntegrationService`, enabled-domain adapters, and `ImportPipelineService` delegation hook into application startup in `src/media_harvester/core/app.py`
- [X] T015 [US1] Write async ASGI E2E tests for User Story 1 covering standalone zero-regression (`SC-001`), per-domain delegation opt-in, unified `import_download` job payload, concurrent multi-worker claim race, lease heartbeat & stale-token `409` fencing, converted file extension registration (e.g., `.mobi` → `.epub`), late-callback safety after download removal or newer upgrade, and idempotent callback replay (`SC-002`, `SC-004`) in `tests/integration/test_media_cron_e2e.py`

**Checkpoint**: User Story 1 delivers a complete, independently testable delegated import MVP with 100% standalone fallback when disabled.

---

## Phase 4: User Story 2 - Hybrid Low-Latency Push Triggers & Multi-Instance Fleet Compatibility (Priority: P1)

**Goal**: Provide the optional built-in `notifications.media_cron` push trigger plugin (HMAC-SHA256 signed webhook wake-ups + admin-only `HARVESTER_ALLOW_CUSTOM_SCRIPTS=true`-gated local CLI trigger), reconcilable via Shared Config Sync, firing asynchronously on job enqueue while keeping durable pull claiming resilient to missed pushes and preserving multi-instance domain isolation.

**Independent Test**: Configure `notifications.media_cron` with a webhook URL and signing secret, run connectivity test (`media_cron.test`), enqueue a delegated job and verify signed `media_cron.job_available` wake-up arrives within `<5s`, simulate an unreachable webhook and confirm the job remains durable and claimable by pull, and verify Shared Config Sync reconciliation + disabled-domain `404` in multi-instance mode.

### Contract Tests for User Story 2 ⚠️

- [X] T016 [P] [US2] Write plugin contract tests (`assert_plugin_contract_compliance`, HMAC-SHA256 `X-Harvester-Signature` verification over `"{timestamp}.{raw_body}"`, `media_cron.test` connectivity check, secret redaction, and `local_cli` admin + `allow_custom_scripts` security gate) in `tests/contract/test_media_cron_plugin.py`

### Implementation for User Story 2

- [X] T017 [US2] Implement `MediaCronPushConfig` and `MediaCronPushNotificationPlugin` (`notifications.media_cron`, `default_triggers=("on_delegated_job_ready",)`, `default_debounce_seconds=0.0`, HMAC-SHA256 signed webhook transport + `create_subprocess_exec` `shell=False` `local_cli` transport with `x-ui.visible_when`) in `src/media_harvester/core/notifications/plugins/media_cron.py`, export in `src/media_harvester/core/notifications/plugins/__init__.py`, and register in `src/media_harvester/core/plugins/builtins.py`
- [X] T018 [US2] Enforce `admin` role + `allow_custom_scripts=True` guard for `notifications.media_cron` when `transport="local_cli"` in `src/media_harvester/core/notifications/service.py` and `src/media_harvester/core/fleet/sync.py`, and publish `NotificationEvent(trigger="on_delegated_job_ready")` upon job enqueue in `src/media_harvester/core/integrations/media_cron/service.py`
- [X] T019 [US2] Extend `tests/integration/test_media_cron_e2e.py` with User Story 2 E2E tests covering signed push wake-up dispatch (`SC-003`), unreachable push delivery leaving durable job claimable via poll, `shared-infra.yaml` reconciliation with secret masking, and disabled-domain `404` isolation (`SC-007`)

**Checkpoint**: Hybrid push + durable pull architecture works across single-domain, combined, and multi-instance fleet deployments with zero missed jobs.

---

## Phase 5: User Story 3 - Torrent Client Deconfliction & Seeding Relocation Coordination (Priority: P2)

**Goal**: Expose an authoritative domain-scoped `/managed-downloads` snapshot (managed categories, download client profiles, active tracked download hashes, and managed source root paths) and coordinate post-import torrent seeding preservation & optional relocation directives/history tracking.

**Independent Test**: Configure download clients with per-media Harvester categories and active tracked downloads, query `GET /api/v1/integrations/media-cron/managed-downloads` as a `curator` worker, confirm only enabled-domain categories/hashes/paths are returned, and verify delegated torrent jobs carry `preserve_seeding` + `relocate_seed` directives and record relocation outcomes in History on completion.

### Implementation & Tests for User Story 3

- [X] T020 [US3] Implement `get_managed_downloads_snapshot` (aggregating enabled-domain download client categories, active tracked download hashes, and canonical source root paths), populate `preserve_seeding` & `relocate_seed` directives on torrent jobs, and persist `torrent_relocation` telemetry in History on `/complete` in `src/media_harvester/core/integrations/media_cron/service.py` and expose `GET /managed-downloads` in `src/media_harvester/core/integrations/media_cron/router.py`
- [X] T021 [US3] Extend `tests/integration/test_media_cron_e2e.py` with User Story 3 E2E tests verifying `/managed-downloads` snapshot accuracy, domain scoping, disabled-domain `404`, and seeding preservation + relocation directive/history persistence (`SC-005`)

**Checkpoint**: Media Harvester and Media-Cron safely share torrent clients with deterministic ownership filtering and seeding-safe relocation coordination.

---

## Phase 6: User Story 4 - Accept Ad-Hoc / Unmanaged Media Intake from Media-Cron (Priority: P2)

**Goal**: Accept idempotent ad-hoc media submissions (`staged_for_import` and `already_organized`) for enabled domains, routing untracked items to interactive Manual Import by default while honoring per-domain opt-in `auto_add_untracked_adhoc` (creating high-confidence matches unmonitored by default), recording history, and triggering centralized notifications.

**Independent Test**: Submit `POST /api/v1/integrations/media-cron/adhoc-intake` for (a) an existing tracked item (`staged_for_import` & `already_organized`), (b) an untracked item with `auto_add_untracked_adhoc=False` (routed to `manual_import_required` + alert), (c) an untracked item with `auto_add_untracked_adhoc=True` (`auto_created=True`, created unmonitored), (d) a duplicate `idempotency_key` replay, and (e) a disabled domain (`404`).

### Implementation & Tests for User Story 4

- [X] T022 [US4] Extend `MediaCronDomainAdapter` implementations (`movies`, `audiobooks`, `tv`, `music`, `books`) with deterministic existing-library matching (by external IDs then title+year), read-only `already_organized` file registration, and opt-in high-confidence unmonitored catalog creation (`auto_add_untracked_adhoc`) in `src/media_harvester/core/integrations/media_cron/adapters.py`
- [X] T023 [US4] Implement idempotent `submit_adhoc_intake` (`staged_for_import` and `already_organized`, path containment checks, Manual Import triage fallback + `on_manual_interaction_required` for untracked items when opt-in is off, centralized notifications on import/registration) in `src/media_harvester/core/integrations/media_cron/service.py` and expose `POST /adhoc-intake` in `src/media_harvester/core/integrations/media_cron/router.py`
- [X] T024 [US4] Extend `tests/integration/test_media_cron_e2e.py` with User Story 4 E2E tests covering `staged_for_import`, `already_organized`, untracked Manual Import default vs opt-in `auto_add_untracked_adhoc` (asserting `monitored=False` and `auto_created=True`), idempotent replay, path traversal `422`, and disabled-domain `404`

**Checkpoint**: Unmanaged ad-hoc downloads cleaned/converted by Media-Cron flow seamlessly into Media Harvester's authoritative catalog and notifications.

---

## Phase 7: User Story 5 - Unified Failure, Quarantine & Unrecognized Triage with Resilient Fallback (Priority: P2)

**Goal**: Surface Media-Cron retryable/terminal failures and external review escalations directly in Media Harvester's queue, triage list, and unified `on_manual_interaction_required` alerts, reclaim expired leases via background reaper, report worker staleness health warnings only when delegation is active, and execute Principle-II-safe built-in fallback recording skipped Media-Cron-only directives in History.

**Independent Test**: Submit retryable and terminal `/fail` callbacks (verifying backoff vs `import_blocked`/`manual_import_required` + quarantine path + alert), submit `/review-events` and sync `/review-events/{id}/status`, expire a leased job and run `core.media_cron_lease_reaper`, check `media_cron.worker_health` (silent `ok` when unused vs `warning` when delegated & stale), and verify automatic/manual fallback runs standard built-in import with skipped directives logged in History.

### Implementation & Tests for User Story 5

- [X] T025 [US5] Implement `fail_job` (fenced `lease_token` check, idempotent replay, exponential retry backoff vs terminal `import_blocked`/`manual_import_required` + quarantine diagnostics + `on_manual_interaction_required`), `submit_review_event`, and `update_review_event_status` in `src/media_harvester/core/integrations/media_cron/service.py` and expose `POST /jobs/{job_id}/fail`, `POST /review-events`, and `POST /review-events/{review_item_id}/status` in `src/media_harvester/core/integrations/media_cron/router.py`
- [X] T026 [US5] Implement `reap_expired_leases_and_timeouts` (reclaiming expired leases with backoff/terminal exhaustion, running opt-in timeout fallback, and pruning aged terminal `delegated_import_jobs` and `ad_hoc_intake_submissions` beyond `media_cron_job_retention_days`) and `execute_builtin_fallback` (invalidating `lease_token`, invoking `ImportPipelineService.handle_completed_download(..., force_builtin=True)` with zero conversion/sidecars/relocation, and recording `skipped_media_cron_directives` in History) in `src/media_harvester/core/integrations/media_cron/service.py`
- [X] T027 [P] [US5] Implement `media_cron.worker_health` check (returning `ok` silently when no enabled domain uses `execution_mode="media_cron"`, warning when a delegated domain lacks a fresh compatible worker heartbeat) in `src/media_harvester/core/integrations/media_cron/health.py`, and register `media_cron.worker_health` and the singleton periodic `core.media_cron_lease_reaper` task in `src/media_harvester/core/app.py`
- [X] T028 [US5] Expand `tests/unit/test_media_cron_integration.py` and `tests/integration/test_media_cron_e2e.py` to test retryable vs terminal failure callbacks, external review escalation & status sync (`SC-006`), lease reaper recovery & retention pruning, split `process_role` (`web` vs `worker`) reaper/push isolation, `media_cron.worker_health` (standalone vs delegated stale vs healthy), and Principle-II-safe built-in fallback logging skipped directives

**Checkpoint**: Failures, quarantines, unrecognized items, and worker outages are safely handled with unified alerts and zero-risk built-in recovery.

---

## Phase 8: User Story 6 - Operator Visibility, Health Monitoring & Zero-Coupling Administration (Priority: P3)

**Goal**: Provide admin management endpoints and Settings UI controls for monitoring connected Media-Cron workers, inspecting/retrying/falling back delegated jobs, toggling per-domain delegation & options, and dismissing external review items under strict `admin` RBAC.

**Independent Test**: Render `<MediaCronIntegrationPanel />` and updated `<ImportPipelinePanel />` in Vitest to verify worker status, job retry/fallback buttons, review dismissal, and per-domain delegation controls; verify admin API endpoints reject `readonly` and `curator` roles and succeed for `admin` across SQLite and optional PostgreSQL `0009_media_cron_integration`.

### Implementation & Tests for User Story 6

- [X] T029 [US6] Implement admin management service methods (`get_admin_status`, `list_jobs`, `retry_job`, `list_review_items`, `dismiss_review_item` resolving by internal `id` or `review_item_id`) in `src/media_harvester/core/integrations/media_cron/service.py` and mount admin-only routes (`GET /status`, `GET /jobs`, `POST /jobs/{job_id}/retry`, `POST /jobs/{job_id}/fallback-builtin`, `GET /review-items`, `POST /review-items/{id}/dismiss`) in `src/media_harvester/core/integrations/media_cron/router.py`
- [X] T030 [P] [US6] Create typed `/api/v1/integrations/media-cron/*` frontend API client in `frontend/src/api/mediaCron.ts`, extend per-domain import settings UI with `execution_mode` & Media-Cron options (including `auto_add_untracked_adhoc` and Books-only e-book directives) in `frontend/src/components/ImportPipelinePanel.tsx`, build `<MediaCronIntegrationPanel />` in `frontend/src/components/MediaCronIntegrationPanel.tsx`, and mount it in `frontend/src/pages/SettingsPage.tsx`
- [X] T031 [P] [US6] Write Vitest + React Testing Library tests for `<MediaCronIntegrationPanel />` and Media-Cron per-domain import settings controls in `frontend/src/__tests__/MediaCronIntegrationPanel.test.tsx`
- [X] T032 [US6] Extend `tests/integration/test_media_cron_e2e.py` with admin management E2E tests (worker status, job retry, one-click built-in fallback, review dismissal, `readonly`/`curator` rejection on admin routes) and an optional PostgreSQL `0009_media_cron_integration` migration test (`HARVESTER_TEST_POSTGRES_URL`)

**Checkpoint**: Administrators have full visibility, per-domain toggle control, one-click retry/fallback, and RBAC-enforced triage in both API and Web UI.

---

## Phase 9: Polish, Documentation & Full Verification Gates

**Purpose**: Complete operator & plugin documentation (Constitution Principle VIII) and pass every backend, frontend, docs, and Helm quality gate.

- [X] T033 [P] Write operator integration guide in `docs/integrations/media-cron.md` and dedicated push-trigger plugin reference in `docs/plugins/notifications/media-cron.md` (covering all `MediaCronPushConfig` fields, HMAC signature verification, `local_cli` security gate, canonical path translation, deconfliction, ad-hoc opt-in auto-add, and built-in fallback), and link them from `docs/plugins/README.md` and `README.md`
- [X] T034 Run full backend verification gates (`uv run ruff check src tests examples scripts`, `uv run mypy src tests examples`, `uv run pytest -q`) and fix any issues
- [X] T035 Run full frontend, documentation field-coverage/link, and Helm verification gates (`cd frontend && npx tsc --noEmit && npm test -- --run && npm run build`, plugin field-coverage + relative Markdown link validation across `README.md` & `docs/**`, and `helm lint --strict charts/media-harvester`)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup, `T001`–`T003`)**: Starts immediately (`T002`, `T003` parallel with `T001`).
- **Phase 2 (Foundational, `T004`–`T009`)**: Depends on Phase 1; **BLOCKS** all user stories (`T006`, `T007`, `T008`, `T009` parallelize cleanly alongside `T004` → `T005`).
- **Phase 3 (`US1` 🎯 MVP, `T010`–`T015`)**: Depends on Phase 2 (`T010` parallel with `T011` → `T012` → `T013` → `T014` → `T015`).
- **Phase 4 (`US2`, `T016`–`T019`)**: Depends on `T002`, `T012`, `T014` (`T016` parallel with `T017` → `T018` → `T019`).
- **Phase 5 (`US3`, `T020`–`T021`)**: Depends on `T012`, `T013`.
- **Phase 6 (`US4`, `T022`–`T024`)**: Depends on `T008`, `T009`, `T012`, `T013`.
- **Phase 7 (`US5`, `T025`–`T028`)**: Depends on `T011`, `T012`, `T013`, `T014` (`T027` parallel with `T025` → `T026` → `T028`).
- **Phase 8 (`US6`, `T029`–`T032`)**: Depends on `T006`, `T025`, `T026` (`T030`, `T031` parallelize with `T029` → `T032`).
- **Phase 9 (Polish, `T033`–`T035`)**: `T033` can run after `T017`/`T029`; `T034`–`T035` run once all user stories complete.

### Parallel Opportunities per Phase

```bash
# Phase 1 parallel batch:
T001 (core/config.py) + T002 (NotificationTrigger) + T003 (core/observability/metrics.py)

# Phase 2 Foundational parallel batch (after T004):
T005 (0009_media_cron_integration.py) + T006 (ImportSettingsDTO & _scaffold.py) + T007 (media_cron/models.py) + T008 (media_cron/paths.py) + T009 (media_cron/adapters.py)

# Phase 4 (US2) parallel batch:
T016 (tests/contract/test_media_cron_plugin.py) + T017 (core/notifications/plugins/media_cron.py)

# Phase 8 (US6) parallel batch:
T029 (admin backend endpoints) + T030 (frontend/src/api/mediaCron.ts + MediaCronIntegrationPanel.tsx + ImportPipelinePanel.tsx) + T031 (MediaCronIntegrationPanel.test.tsx)
```

---

## Implementation Strategy

1. **MVP First (`Phases 1–3`, `T001`–`T015`)**: Delivers `0009_media_cron_integration`, per-domain `ImportSettings` opt-in, canonical path containment, enabled-domain adapters, unified `import_download` job delegation, atomic single-owner leasing with fencing tokens, idempotent completion callbacks, and 100% standalone independence.
2. **Hybrid Wake-Up & Fleet Scale (`Phase 4`, `T016`–`T019`)**: Adds `notifications.media_cron` (signed webhook + gated `local_cli`), Shared Config Sync compatibility, and multi-instance domain isolation.
3. **Deconfliction, Ad-Hoc Intake & Resilient Triage (`Phases 5–7`, `T020`–`T028`)**: Completes `/managed-downloads`, idempotent `/adhoc-intake` (Manual Import default + opt-in unmonitored auto-add), `/fail` + `/review-events`, background lease reaper, `media_cron.worker_health`, and Principle-II-safe built-in fallback.
4. **Admin UX, Docs & CI Gates (`Phases 8–9`, `T029`–`T035`)**: Delivers `<MediaCronIntegrationPanel />`, per-domain Import Settings UI, operator/plugin documentation, and full repository-wide lint/typecheck/test/Helm verification.


---

## Phase 10: Convergence

**Purpose**: Close gaps identified during `/speckit-converge` assessment against `spec.md`, `plan.md`, `contracts/media-cron-integration-api.md`, and the Constitution.

- [X] T036 Enforce `admin`-only RBAC for all `notifications.media_cron` target mutations, tests, and deletions (setting `MediaCronPushNotificationPlugin.requires_admin = True` in `src/media_harvester/core/notifications/plugins/media_cron.py` and enforcing admin check on delete/update/test in `src/media_harvester/core/notifications/service.py`) while keeping the additional `allow_custom_scripts` guard for `transport="local_cli"`, with unit/E2E RBAC tests in `tests/contract/test_media_cron_plugin.py` and `tests/integration/test_media_cron_e2e.py` per FR-003 (partial)
- [X] T037 Implement authoritative catalog context resolution (`title`, `year`, `parent_title`, `external_ids`, `upgrade_existing_files`), external-ID/entity ad-hoc matching, and opt-in high-confidence unmonitored auto-creation across `tv`, `music`, and `audiobooks` in `src/media_harvester/core/integrations/media_cron/adapters.py`, with unit tests in `tests/unit/test_media_cron_integration.py` per FR-004, FR-005, FR-015 (partial)
- [X] T038 Guard `complete_job` against late callbacks superseded by a newer library upgrade (`TrackedLibraryFile` imported after job creation or newer completed upgrade), cancel superseded open delegated jobs on upgrade completion, and remove superseded `TrackedLibraryFile` rows referenced in `recycled_files` in `src/media_harvester/core/integrations/media_cron/service.py` and `src/media_harvester/core/importing/service.py`, with tests in `tests/integration/test_media_cron_e2e.py` per FR-008, SC-004 (partial)
- [X] T039 Update linked `TrackedDownload` rows during `claim_jobs` (`status="importing"`) and `renew_job_lease` (`progress_percent`) so live delegated progress appears in the download queue, and include subtitle companion files (`media_role="subtitle"`) in `enqueue_delegated_import` `file_mappings` in `src/media_harvester/core/integrations/media_cron/service.py`, with tests in `tests/integration/test_media_cron_e2e.py` per US1/AC3, FR-004 (partial)
- [X] T040 Route `complete_job` download finalization through `DownloadOrchestrationService.mark_imported(...)` in `src/media_harvester/core/integrations/media_cron/service.py` so Media Harvester honors its post-import removal safeguards (opt-in Usenet/completed-seed cleanup without prematurely removing actively seeding torrents), with E2E coverage in `tests/integration/test_media_cron_e2e.py` per US3/AC3, FR-008 (partial)
- [X] T041 Honor per-target `MediaCronPushConfig.verify_tls` when dispatching webhook requests in `MediaCronPushNotificationPlugin._send_webhook` (`src/media_harvester/core/notifications/plugins/media_cron.py`) while preserving injected test transports, with contract tests in `tests/contract/test_media_cron_plugin.py` per FR-012 (partial)
- [X] T042 Expose seeding relocation policy controls (`relocate_seed_*`), `fallback_to_builtin_after_seconds`, and always-accessible `auto_add_untracked_adhoc` in `frontend/src/components/ImportPipelinePanel.tsx`, and display worker `capabilities`, active leases (`active_job_ids`), and per-domain `queue_counts` in `frontend/src/components/MediaCronIntegrationPanel.tsx` with updated Vitest assertions in `frontend/src/__tests__/MediaCronIntegrationPanel.test.tsx` per FR-002, US6/AC1 (partial)
