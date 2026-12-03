---

description: "Actionable, dependency-ordered implementation tasks for Feature 011: Notifications & Media Server Refresh Hooks"
---

# Tasks: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

**Input**: Design documents from `/specs/011-notifications-media-hooks/`
**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md), [contracts/notifications-api.md](contracts/notifications-api.md), [quickstart.md](quickstart.md)

**Tests**: Explicitly required by Constitution Principle VII and `spec.md` (`SC-001`–`SC-007`) — includes unit tests for routing/path-translation/debouncer/health-edges, mocked-server contract tests for all 12 built-in notification plugins, async ASGI E2E + retry + third-party plugin + RBAC + isolation integration tests, and Vitest frontend tests.

**Organization**: Grouped by User Story (`US1`–`US3`) in priority order so each increment is independently implementable and testable.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies on incomplete tasks)
- **[Story]**: User story label (`[US1]`, `[US2]`, `[US3]`) — omitted for Setup, Foundational, and Polish phases
- Exact file paths included in every task description

---

## Phase 1: Setup (Configuration & Plugin/Event Contracts)

**Purpose**: Add boot-time security & delivery config options, extend the public `NotificationPlugin` contract (backward-compatibly), and add lightweight async listener support to `EventBus`.

- [X] T001 Add `allow_custom_scripts: bool = False`, `notification_default_debounce_seconds: float = 5.0`, `notification_max_retry_attempts: int = 3`, and `notification_delivery_retention_days: int = 30` to `InstanceConfig` in `src/media_harvester/core/config.py`
- [X] T002 [P] Extend `NotificationPlugin` contract (`supported_triggers`, `default_triggers`, `default_debounce_seconds`, `supports_path_mapping`, `requires_admin`, and backward-compatible `send_event()` delegating to legacy `send()`) in `src/media_harvester/core/plugins/contracts.py`
- [X] T003 [P] Add lightweight non-blocking async listener registration (`add_listener` / `remove_listener`) to `EventBus` in `src/media_harvester/core/events.py`

---

## Phase 2: Foundational (Persistence, Coalescing Engine & Lifecycle Emitters)

**Purpose**: Establish core notification tables (`0006_notifications`), typed event/delivery models, remote path translation & burst coalescing debouncer, and zero-duplication lifecycle hooks across all enabled domains and Health Checks.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T004 Add `NotificationTargetConfig` and `NotificationDelivery` SQLAlchemy 2.x ORM models linked to `plugin_instances` in `src/media_harvester/core/db/models.py`
- [X] T005 Create core Alembic migration `0006_notifications` (revising `0005_decision_engine_and_import`, compatible with SQLite WAL and PostgreSQL 16+) in `src/media_harvester/core/db/migrations/versions/0006_notifications.py`
- [X] T006 [P] Define `NotificationTrigger`, `PathMappingDTO`, `NotificationEvent`, `NotificationDispatchResult`, and `/api/v1/notifications/*` Pydantic v2 request/response DTOs in `src/media_harvester/core/notifications/models.py`
- [X] T007 [P] Implement longest-prefix remote path translator and keyed async burst coalescing debouncer (`NotificationDebouncer`, `Q3`, `SC-002`) in `src/media_harvester/core/notifications/debouncer.py`
- [X] T008 Hook `ImportPipelineService.record_history_event` (supporting optional `tags: Sequence[str] | None = None` plus `details.get("tags")` extraction for `FR-005` tag filtering, emitting mutually exclusive `on_import` vs. `on_upgrade` per `Q4`, plus `on_grab`, `on_rename`, `on_delete`, `on_download_failed`) and `set_download_blocked_status` (`on_manual_interaction_required`) for non-blocking lifecycle event publication in `src/media_harvester/core/importing/service.py`
- [X] T009 [P] Hook `HealthService.run_all` to compare prior persisted `HealthCheckResult.severity` and emit strictly edge-triggered `on_health_issue` and `on_health_restored` events (`Q5`) in `src/media_harvester/core/health/service.py`

**Checkpoint**: Database schema, event envelopes, path translation, coalescing debouncer, and all 9 canonical lifecycle triggers are ready.

---

## Phase 3: User Story 1 - Trigger Targeted Read-Only Media Server Library Refreshes (Priority: P1) 🎯 MVP

**Goal**: Deliver all 6 strictly read-only Media Server refresh plugins (`Plex`, `Jellyfin / Emby`, `Navidrome`, `Audiobookshelf`, `Kavita`, `Komga`), out-of-band persisted delivery & retry orchestration (`NotificationService`), `/api/v1/notifications/*` REST API, and core runtime wiring.

**Independent Test**: Configure mocked Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, and Komga targets bound to distinct enabled media types; emit a Movie import event and verify only Plex Movies receives a targeted path refresh (with translated path) while unreachable endpoints retry asynchronously with `< 10 ms` import overhead and zero metadata/DB mutations.

### Tests for User Story 1 ⚠️

- [X] T010 [P] [US1] Write unit tests for remote path prefix translation, per-domain & tag routing isolation, mutually exclusive `on_import`/`on_upgrade` (`Q4`), keyed burst coalescing (`Q3`, `SC-002`), and edge-triggered health alerts (`Q5`) in `tests/unit/test_notifications_engine.py`

### Implementation for User Story 1

- [X] T011 [P] [US1] Implement 6 strictly read-only Media Server refresh plugins (`PlexNotificationPlugin`, `JellyfinEmbyNotificationPlugin`, `NavidromeNotificationPlugin`, `AudiobookshelfNotificationPlugin`, `KavitaNotificationPlugin`, `KomgaNotificationPlugin`) with encrypted secret fields, remote path translation, `test_connection()`, and `default_debounce_seconds=5.0` in `src/media_harvester/core/notifications/plugins/media_servers.py` and register them in `src/media_harvester/core/plugins/builtins.py`
- [X] T012 [US1] Implement `NotificationService` (catalog discovery, target CRUD with enabled-domain & RBAC validation, draft & saved test execution, non-blocking out-of-band enqueueing `< 10 ms`, debouncer flush, persisted exponential-backoff retries `30s`/`120s`/`300s`, delivery history listing, manual retry, retention pruning, and secret redaction) in `src/media_harvester/core/notifications/service.py`
- [X] T013 [US1] Implement `/api/v1/notifications/*` FastAPI router (`/catalog`, `/targets`, `/targets/test-draft`, `/targets/{id}/test`, `/deliveries`, `/deliveries/{id}/retry`) with strict RBAC in `src/media_harvester/core/notifications/router.py`
- [X] T014 [US1] Wire `NotificationService`, `/api/v1/notifications` router, lifecycle event listeners, and periodic `core.notification_retry_dispatch` background task in `src/media_harvester/core/app.py`

**Checkpoint**: User Story 1 delivers a complete, independently testable media-server refresh and out-of-band delivery MVP.

---

## Phase 4: User Story 2 - Route Rich Human-Readable Alerts to Chat, Push, Email, Webhooks & Custom Scripts (Priority: P1)

**Goal**: Deliver all 6 messaging & automation plugins (`Generic HTTP Webhook`, `Discord`, `Ntfy`, `Gotify`, `SMTP Email`, and admin-only boot-opt-in `Custom Script`), register all 12 built-ins, contract-test all 12 plugins, and ship the dynamically rendered `<NotificationsPanel />` UI.

**Independent Test**: Configure Discord (`movies`, tag `4k-requests`), Generic HTTP Webhook (`tv`, HMAC signed), Ntfy, Gotify, SMTP Email, and boot-opt-in Custom Script; verify tag/domain routing, secret masking, `Test` button diagnostics, and dynamic `<DynamicPluginForm />` rendering with zero hardcoded plugin forms.

### Implementation & Contract Tests for User Story 2

- [X] T015 [P] [US2] Implement 6 messaging & automation plugins (`WebhookNotificationPlugin` with custom headers & HMAC-SHA256 signing, `DiscordNotificationPlugin` with masked `webhook_url` & rich embeds, `NtfyNotificationPlugin`, `GotifyNotificationPlugin`, `SmtpEmailNotificationPlugin` via `asyncio.to_thread()`, and boot-opt-in admin-only `CustomScriptNotificationPlugin` via `asyncio.create_subprocess_exec` with `shell=False` & `HARVESTER_*` env vars) in `src/media_harvester/core/notifications/plugins/messaging.py`
- [X] T016 [US2] Register the 6 messaging & automation plugins (completing all 12 built-ins) in `src/media_harvester/core/plugins/builtins.py` and enforce `allow_custom_scripts` + `admin` security gating across catalog, CRUD, test, and dispatch in `src/media_harvester/core/notifications/service.py`
- [X] T017 [P] [US2] Write mocked-HTTP / SMTP / sandboxed script contract tests verifying payload formatting, HMAC signing, remote path translation, `test_connection()`, boot-time Custom Script gating, and 100% secret masking across all 12 built-in plugins (`SC-001`) in `tests/contract/test_notification_plugins.py`
- [X] T018 [P] [US2] Create typed `/api/v1/notifications/*` frontend API client in `frontend/src/api/notifications.ts`
- [X] T019 [US2] Build reusable `<NotificationsPanel />` powered by `<DynamicPluginForm />` (zero hardcoded per-plugin forms; bound enabled media types, trigger toggles, tag filters, path mappings, debounce window, Test Draft/Saved diagnostics, Delivery History & manual Retry) in `frontend/src/components/NotificationsPanel.tsx` and mount it in `frontend/src/pages/SettingsPage.tsx`

**Checkpoint**: User Stories 1 AND 2 deliver all 12 built-in plugins, full routing/filtering, and dynamic Notifications Settings UI.

---

## Phase 5: User Story 3 - Pluggable Third-Party Notifiers, Burst Coalescing & Delivery Audit History (Priority: P2)

**Goal**: Verify third-party `NotificationPlugin` extensibility (including `on_manual_interaction_required`), multi-file burst coalescing (`<= 1` scan for 20-track albums / 24-episode packs), persisted retry recovery, RBAC, disabled-domain isolation, and frontend Vitest coverage.

**Independent Test**: Register a custom third-party `NotificationPlugin` subscribed to `on_manual_interaction_required`, trigger a blocked import, import a 20-track album burst into Navidrome/Jellyfin verifying `<= 1` scan call, simulate transient outage -> verify persisted retry recovery, and confirm disabled domains fail binding with `422`.

- [X] T020 [P] [US3] Write comprehensive async ASGI integration test suite covering targeted Plex/Jellyfin/Navidrome/Audiobookshelf/Kavita/Komga refreshes, mutually exclusive `on_import`/`on_upgrade` (`Q4`), 20-track album & 24-episode burst coalescing (`SC-002`), `< 10 ms` failing-endpoint isolation (`SC-003`), persisted retry recovery (`SC-006`), third-party `NotificationPlugin` receiving `on_manual_interaction_required` (`SC-005`), edge-triggered health alerts (`Q5`), RBAC + Custom Script boot-opt-in (`Q2`), disabled-domain isolation (`SC-007`), and SQLite/optional PostgreSQL `0006_notifications` migration in `tests/integration/test_notifications_e2e.py`
- [X] T021 [P] [US3] Write Vitest + React Testing Library tests for `<NotificationsPanel />` (dynamic plugin form rendering, per-domain filtering, Test Draft/Saved feedback, Delivery History & Retry action) in `frontend/src/__tests__/NotificationsPanel.test.tsx`
- [X] T022 [US3] Add enabled-media-domain filter selector inside `<NotificationsPanel />` in `frontend/src/components/NotificationsPanel.tsx` AND mount domain-scoped `<NotificationsPanel mediaType={...} isAdmin={isAdmin} />` sections inside per-domain Settings views (`MoviesSettingsView` / `AudiobooksSettingsView` / `TvSettingsView` / `MusicSettingsView` / `BooksSettingsView`) so every enabled domain exposes isolated Notifications Settings (`FR-010`)

**Checkpoint**: All 3 User Stories are verified end-to-end across backend, plugins, migrations, and frontend.

---

## Phase 6: Polish, Helm Config Parity & Quality Gates

**Purpose**: Keep Kubernetes Helm chart configuration in sync with new `InstanceConfig` options and pass all project-wide static analysis, test, and build gates.

- [X] T023 [P] Expose `config.notifications.allowCustomScripts` (`HARVESTER_ALLOW_CUSTOM_SCRIPTS`, default `false`) and delivery retention/retry options in `charts/media-harvester/values.yaml` and `charts/media-harvester/templates/configmap.yaml`
- [X] T024 Run full backend verification gates (`uv run ruff check src tests examples`, `uv run mypy src tests examples`, `uv run pytest -q`) and fix any issues
- [X] T025 Run full frontend & Helm verification gates (`cd frontend && npx tsc --noEmit && npm test -- --run && npm run build` and `helm lint --strict charts/media-harvester`)

---

## Dependencies & Execution Order

### Phase Dependencies
- **Phase 1 (Setup, `T001`–`T003`)**: Starts immediately; `T002` and `T003` run in parallel with `T001`.
- **Phase 2 (Foundational, `T004`–`T009`)**: Depends on Phase 1; **BLOCKS** all user stories (`T006`, `T007`, `T009` parallelize cleanly after `T004`–`T005`).
- **Phase 3 (`US1`, `T010`–`T014`)**: Depends on Phase 2; `T010` and `T011` run in parallel before `T012` -> `T013` -> `T014`.
- **Phase 4 (`US2`, `T015`–`T019`)**: Depends on Phase 3 (`T012`–`T014`); `T015`, `T017`, `T018` parallelize cleanly.
- **Phase 5 (`US3`, `T020`–`T022`)**: Depends on Phase 4; `T020` and `T021` run in parallel.
- **Phase 6 (Polish, `T023`–`T025`)**: Depends on Phase 5; `T023` runs in parallel before `T024`–`T025`.

---

## Implementation Strategy

1. **MVP Slice (Phases 1–3)**: Delivers core schema (`0006_notifications`), lifecycle hooks across all 5 media domains + Health Checks, debouncer, 6 read-only media server plugins, persisted out-of-band retry engine, and `/api/v1/notifications/*` API.
2. **Messaging, Automation & Dynamic UI (Phase 4)**: Adds the 6 messaging/automation plugins (including boot-opt-in Custom Script), contract-tests all 12 built-ins, and ships `<NotificationsPanel />` powered by `<DynamicPluginForm />`.
3. **Extensibility, E2E Verification & Helm Parity (Phases 5–6)**: Verifies third-party plugins, burst coalescing, retry recovery, RBAC, disabled-domain isolation, Helm chart parity, and full CI/build gates.
