# Implementation Plan: Notifications & Media Server Refresh Hooks (`011-notifications-media-hooks`)

**Branch**: `011-notifications-media-hooks` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/011-notifications-media-hooks/spec.md`

## Summary

Deliver a unified, out-of-band, pluggable **Notifications & Media Server Refresh** subsystem (`src/media_harvester/core/notifications/`) extending the existing `NotificationPlugin` contract and `PluginInstanceService` / `PluginExecutionGuard` infrastructure. The system ships **12 built-in plugins**—6 strictly read-only media server refresh hooks (**Plex**, **Jellyfin / Emby**, **Navidrome**, **Audiobookshelf**, **Kavita**, **Komga**) and 6 messaging/automation integrations (**Generic HTTP Webhook**, **Discord**, **Ntfy**, **Gotify**, **SMTP Email**, and admin-only boot-opt-in **Custom Script**)—backed by a non-blocking lifecycle event bridge across all enabled media domains (`on_grab`, `on_import`, `on_upgrade`, `on_rename`, `on_delete`, `on_download_failed`, `on_manual_interaction_required`) and edge-triggered health checks (`on_health_issue`, `on_health_restored`), keyed burst coalescing/debouncing (`5s` default for media servers & human messaging, `0s` default for Webhooks & Scripts), remote path translation, a persisted exponential-backoff delivery & audit queue (`0006_notifications`), and a reusable dynamically rendered React/TypeScript `<NotificationsPanel />`.

## Technical Context

**Language/Version**: Python 3.12+ (`mypy --strict`, `ruff`), TypeScript 5.x + React 18 + Vite (`tsc --noEmit`)
**Primary Dependencies**: Zero new runtime Python or npm dependencies — reuses FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic, `httpx`, stdlib `smtplib` (inside `asyncio.to_thread()`), `hmac`/`hashlib`, `asyncio.create_subprocess_exec` (`shell=False`), and existing frontend `DynamicPluginForm`
**Storage**: SQLite (WAL mode) & PostgreSQL 16+ via Alembic migration `0006_notifications` adding `notification_target_configs` and `notification_deliveries` linked to `plugin_instances`
**Testing**: `pytest` + `pytest-asyncio` (unit routing/debouncer/edge tests, mocked-HTTP/SMTP/sandboxed contract tests for all 12 built-in plugins, async ASGI E2E + retry + third-party plugin + RBAC + disabled-domain isolation tests); Vitest + React Testing Library (`NotificationsPanel.test.tsx`)
**Target Platform**: Linux server / Docker / Kubernetes (Helm chart compatible) + modern browsers
**Project Type**: Core platform subsystem spanning Python backend + reusable React Settings UI
**Performance Goals**: `< 10 ms` enqueue overhead on originating grab/import operations (`SC-003`); `<= 1` coalesced scan per 20-track album or 24-episode season pack within debounce window (`SC-002`)
**Constraints**: Strictly read-only media server scan triggers only (zero metadata/DB mutations, Principle II); 100% secret masking/encryption-at-rest; `Custom Script` disabled by default (`HARVESTER_ALLOW_CUSTOM_SCRIPTS=false`), admin-only, zero shell interpolation; zero hardcoded per-plugin frontend forms (Principle V)
**Scale/Scope**: Core `notifications` package (~10 backend modules including 12 built-in plugins), Alembic migration `0006_notifications`, lifecycle hooks in `ImportPipelineService` & `HealthService`, reusable `<NotificationsPanel />` wired into `SettingsPage.tsx`, and 4 test suites

## Constitution Check

*GATE: Evaluated pre-research and re-verified post-design.*

| Principle | Pre-Research | Post-Design | Verification Mechanism |
|---|---|---|---|
| **I. Strict Download Delegation** | PASS | PASS | Notifications never initiate media payload transfers; purely outbound status alerts and lightweight scan pings. |
| **II. Strict File-Organization Boundary** | PASS | PASS | All 6 media server plugins ONLY call read-only library/path refresh endpoints; zero metadata, artwork, watched-state, or external database mutations (Calibre/Plex/Jellyfin/Komga/Kavita/Audiobookshelf). |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | Notification routing validates bindings strictly against `config.enabled_media_types`; disabled media domains never emit events, never appear in UI binding lists, and fail binding with `422`. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Per-media-type bindings, per-trigger toggles, optional tag filters, and per-domain Settings view filtering keep Movies, Audiobooks, TV, Music, and Books alerts strictly isolated. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | All 12 built-ins implement the public `NotificationPlugin` contract with Pydantic v2 JSON Schemas, rendered dynamically by `<DynamicPluginForm />` with zero hardcoded per-plugin frontend code, executed under `PluginExecutionGuard` timeouts and circuit breakers. |
| **VI. Non-Destructive, Deterministic Library File Operations** | PASS | PASS | Failing/slow notification targets never block, delay (`< 10 ms`), or roll back completed imports; remote path prefix translation maps paths cleanly without touching files. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | PASS | PASS | Strict `mypy` & `ruff`, blocking SMTP executed via `asyncio.to_thread()`, non-blocking subprocess via `asyncio.create_subprocess_exec`, OpenAPI 3.1 schemas, contract tests for all 12 built-ins, and E2E + retry + isolation integration tests. |

**Gate Result**: **ALL 7 PRINCIPLES PASS** — zero violations, zero complexity exceptions required.

## Project Structure

### Documentation (this feature)

```text
specs/011-notifications-media-hooks/
├── spec.md                     # Feature specification (clarified 5/5)
├── checklists/
│   └── requirements.md         # 16/16 Spec Quality Checklist
├── plan.md                     # This implementation plan
├── research.md                 # Phase 0 architectural & debouncer decisions
├── data-model.md               # Phase 1 schema (`0006_notifications`)
├── quickstart.md               # Phase 1 end-to-end validation guide
└── contracts/
    └── notifications-api.md    # Phase 1 REST, RBAC, plugin & UI contracts
```

### Source Code (repository root)

```text
src/media_harvester/core/
├── config.py                                           # Add allow_custom_scripts (default False), notification retry/retention settings
├── events.py                                           # Add lightweight async listener hook on EventBus
├── db/
│   ├── models.py                                       # Add NotificationTargetConfig & NotificationDelivery ORM rows
│   └── migrations/
│       └── 0006_notifications.py                       # Alembic migration adding notification_target_configs & notification_deliveries
├── plugins/
│   ├── contracts.py                                    # Extend NotificationPlugin with supported_triggers, default_triggers, default_debounce_seconds, send_event()
│   └── builtins.py                                     # Register 12 built-in notification plugins
├── health/
│   └── service.py                                      # Emit edge-triggered on_health_issue & on_health_restored transitions (Q5)
├── importing/
│   └── service.py                                      # Emit non-blocking lifecycle NotificationEvents on history events (Q4) & blocked downloads
├── notifications/
│   ├── __init__.py
│   ├── models.py                                       # NotificationTrigger, NotificationEvent, PathMapping, Target/Delivery Pydantic DTOs
│   ├── debouncer.py                                    # Keyed async burst coalescer (Q3, SC-002) & path prefix translator
│   ├── service.py                                      # NotificationService (CRUD, RBAC, routing, tag filter, out-of-band dispatch, retries, test, history)
│   ├── router.py                                       # FastAPI `/api/v1/notifications/*` router
│   └── plugins/
│       ├── __init__.py
│       ├── media_servers.py                            # Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita, Komga (6 read-only scan hooks)
│       └── messaging.py                                # Generic Webhook, Discord, Ntfy, Gotify, SMTP Email, boot-opt-in Custom Script (6 targets)
└── app.py                                              # Wire NotificationService, event listeners, `/api/v1/notifications` router & retry/prune scheduled job

frontend/src/
├── api/notifications.ts                                # Typed `/api/v1/notifications/*` API client
├── components/NotificationsPanel.tsx                   # Reusable dynamic-form Notifications & Delivery History panel (zero hardcoded plugin forms)
├── pages/SettingsPage.tsx                              # Mount `<NotificationsPanel />` tab/section in Settings
└── __tests__/NotificationsPanel.test.tsx               # Vitest + RTL tests for dynamic forms, triggers, test button & delivery retry

charts/media-harvester/
├── values.yaml                                         # Expose notifications.allowCustomScripts (default false) & delivery retry/retention config
└── templates/_helpers.tpl                              # Map HARVESTER_ALLOW_CUSTOM_SCRIPTS & notification config keys cleanly

tests/
├── unit/test_notifications_engine.py                   # Path mapping, tag/domain routing, Q4 import/upgrade exclusivity, Q3/SC-002 debouncer, Q5 health edges
├── contract/test_notification_plugins.py               # Mocked-HTTP / SMTP / sandboxed script contracts + secret redaction for all 12 built-ins (SC-001)
└── integration/test_notifications_e2e.py               # Full E2E, <10ms failure isolation (SC-003), retry recovery (SC-006), 3rd-party plugin (SC-005), RBAC & disabled isolation (SC-007)
```

**Structure Decision**: Lives cleanly inside `src/media_harvester/core/notifications/` as a core platform subsystem (parallel to `core/indexers/`, `core/downloads/`, `core/decisions/`, `core/importing/`) because lifecycle notifications serve all five enabled media domains plus core health monitoring without introducing cross-domain coupling.

## Complexity Tracking

No Constitution violations or complexity exceptions are required.
