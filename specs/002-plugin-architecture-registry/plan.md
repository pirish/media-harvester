# Implementation Plan: Plugin Architecture & Registry

**Branch**: `002-plugin-architecture-registry` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/002-plugin-architecture-registry/spec.md`

## Summary

Implement Media Harvester's unified, versioned plugin architecture (`PLUGIN_API_VERSION = 1`) so all seven integration categories (Indexers, Download Clients, Metadata Providers, Notifications/Scan Hooks, Media Type Modules, Task Queue Backends, and API Compatibility Shims) share identical typed contracts, startup-only discovery (`builtin > package entry points > local drop-in directory`, local enabled by default), declarative Pydantic v2 JSON Schema + UI hint generation, per-field Fernet secret protection & log redaction, draft and saved connection testing (merging existing secrets for unchanged masked fields), persisted fault-isolation guards (timeouts, token-bucket + `429 Retry-After` rate limiting, and DB-backed circuit breakers shared across restarts and split `web`/`worker` processes), priority-ordered (`1..100` ascending, default `25`) media-scoped multi-instance resolution with RBAC enforcement, a generic React `DynamicPluginForm` + `PluginsPage`, developer SDK docs, reference example plugins (`< 100` lines each), and a reusable Plugin Contract Compliance test suite.

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict`) and TypeScript 5.x strict / React 19 (frontend SPA)

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2 (`SecretStr`, `model_json_schema`), SQLAlchemy 2.x async, Alembic, `httpx` (shared outbound client factory + `429 Retry-After` response hook), `cryptography` (Fernet via `001` `SecretCipher`), `structlog` (redaction via `001` `SecretRegistry`), stdlib `importlib.metadata` & `importlib.util`
- Frontend: React 19, TypeScript, Vite 6, React Router v7, TanStack Query v5 (no new npm dependencies required)

**Storage**: Extends Feature `001`'s dual SQLite WAL / PostgreSQL `db_schema` database via Alembic revision `0002_plugin_registry` adding `plugin_instances` and `plugin_health_states` tables

**Testing**: `pytest`, `pytest-asyncio`, `httpx` (`ASGITransport` + `MockTransport`), `mypy --strict`, `ruff` (backend); `vitest`, `@testing-library/react`, `tsc --noEmit` (frontend); plus reusable `assert_plugin_contract_compliance` suite

**Target Platform**: Linux servers/containers and local development hosts running Feature `001` runtime in `single`, `multi`, or split `web`/`worker` topology

**Project Type**: Extension to the existing modular full-stack web service (`src/media_harvester/` + `frontend/` + `docs/` + `examples/`)

**Performance Goals**:
- Crashing or hanging plugin causes `< 10%` latency overhead on parallel healthy plugin invocations (`SC-002`)
- Timeout cancellation aborts hung calls deterministically within configured deadline without leaking worker tasks

**Constraints**:
- Strictly delegation-only `DownloadClientPlugin` contract (zero BitTorrent/NNTP payload transfer per Constitution Principle I)
- Startup-only discovery (no hot-reload hazards); corrupt/incompatible/colliding plugins never block startup (`SC-005`)
- Zero plaintext secrets in API readbacks, logs, connection-test failures, or health reports (`SC-004`)
- Zero per-plugin frontend code required (`SC-001`, Constitution Principle V)

**Scale/Scope**:
- 7 plugin categories, 2 new relational tables (`plugin_instances`, `plugin_health_states`), 9 REST endpoints under `/api/v1/plugins/*`, 2 new frontend views (`DynamicPluginForm`, `PluginsPage`), 2 `< 100`-line reference plugins, SDK documentation, and shared compliance suite

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle / Standard | Pre-Research Gate | Post-Design Re-Check | Evidence / Verification |
|----------------------|-------------------|----------------------|-------------------------|
| **I. Strict Download Delegation** | PASS | PASS | `DownloadClientPlugin` contract strictly models descriptor submission (`submit_grab`), queue polling, and removal—explicitly prohibiting BitTorrent/NNTP payload transfers. |
| **II. Strict File-Organization Boundary** | PASS | PASS | `NotificationPlugin` supports read-only scan triggers; zero media library file/sidecar/tag/DB mutation. |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | `PluginHealthState` persisted in DB (with `db_schema` isolation on Postgres) for split `web`/`worker` fleets; disabled media types ignored cleanly on plugin instance bindings. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Plugin instances support per-media-type `media_types` binding, independent credentials, priority (`1..100`), and tags without forcing shared global configs across domains. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | Unified versioned contracts (`PLUGIN_API_VERSION=1`), `importlib.metadata` + `<data_dir>/plugins/` discovery, JSON Schema + UI hints driving `DynamicPluginForm`, plus timeouts, rate limiting, and circuit breakers. |
| **VI. Non-Destructive, Deterministic Library File Ops** | PASS | PASS | Uninstalled plugins mark persisted instances `missing_plugin` non-destructively instead of deleting config or crashing startup. |
| **VII. Async-First Python, Strong Typing & Contract-First Testing** | PASS | PASS | Async protocols, `mypy --strict`, Pydantic v2 validation, OpenAPI 3.1 `/api/v1/plugins/*`, plus reusable `assert_plugin_contract_compliance` suite for `002` and all subsequent built-in plugins (`003`, `004`, `006`–`011`). |
| **Security, Persistence & Observability Standards** | PASS | PASS | Reuses `001` `SecretCipher` (Fernet), `SecretRegistry` (`structlog` redaction), `AuthorizationService` RBAC matrix, `HealthService`, and `EventBus` SSE updates. |

**Gate Result**: **PASSED** (0 violations pre-research and post-design).

## Project Structure

### Documentation (this feature)

```text
specs/002-plugin-architecture-registry/
├── plan.md                         # This implementation plan
├── research.md                     # Phase 0 architecture & design decisions
├── data-model.md                   # Phase 1 config additions, 2 new tables, circuit state machine
├── quickstart.md                   # Phase 1 runnable end-to-end validation scenarios
├── contracts/
│   ├── openapi-plugins-v1.yaml     # OpenAPI 3.1 contract for /api/v1/plugins/*
│   └── plugin-sdk.md               # Python plugin contracts, entry-point groups & compliance suite
├── checklists/
│   └── requirements.md             # Specification quality checklist (16/16 passing)
└── tasks.md                        # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root additions & updates)

```text
docs/
└── plugin-sdk.md                   # Concise Plugin Developer SDK documentation (FR-012)

examples/
└── plugins/
    ├── sample_indexer.py           # < 100-line reference IndexerPlugin (FR-012, SC-001)
    └── sample_download_client.py   # < 100-line reference DownloadClientPlugin (FR-012, SC-001)

src/media_harvester/core/
├── config.py                       # Extend InstanceConfig with plugins_dir, local toggle, guard & HTTP defaults
├── app.py                          # Startup plugin discovery, encrypted plugin secret check, TaskQueue/ApiCompat wiring, health checks
├── db/
│   ├── models.py                   # Add PluginInstance & PluginHealthState ORM models
│   └── migrations/versions/
│       └── 0002_plugin_registry.py # Alembic migration creating plugin_instances & plugin_health_states
├── api/
│   ├── router.py                   # Mount /api/v1/plugins router
│   ├── schemas.py                  # Add plugin descriptor, schema, instance, test & validation DTOs
│   └── plugins.py                  # /plugins, /plugins/{id}/schema, /plugins/{id}/test, /plugins/instances*
└── plugins/
    ├── __init__.py
    ├── contracts.py                # PLUGIN_API_VERSION=1, PluginMetadata, PluginConfigSchema, 7 category base classes, PluginContext
    ├── schema.py                   # extract_plugin_schema() -> JSON Schema + ordered UiFieldHints + secret field detection
    ├── http.py                     # Shared PluginHttpClient factory (proxy, TLS, User-Agent, timeout, 429 Retry-After hook)
    ├── discovery.py                # Startup-only discovery (builtin > importlib.metadata entry points > local drop-in dir)
    ├── registry.py                 # PluginRegistry (descriptors, lookup, collision/error/incompatible diagnostics; catalogs MediaModulePlugin for canonical MediaTypes and wires TaskQueue/ApiCompat)
    ├── guard.py                    # PluginExecutionGuard (timeout, token bucket + Retry-After, DB-backed circuit breaker, SSE)
    ├── service.py                  # PluginInstanceService (CRUD, secret encryption/masking/hydration, draft & saved test, priority resolution, RBAC)
    ├── health.py                   # PluginDiscoveryHealthCheck & PluginInstancesHealthCheck for HealthService
    └── testing.py                  # Reusable assert_plugin_contract_compliance() suite for 002-011 plugins

frontend/src/
├── api/client.ts                   # Add plugin catalog, schema, instance CRUD, draft/saved test & reset-circuit calls
├── components/
│   ├── ShellLayout.tsx             # Add Plugins navigation link
│   └── DynamicPluginForm.tsx       # Generic JSON Schema + UiFieldHint renderer (text, int, bool, enum, secret, conditional, Test Connection)
├── pages/
│   └── PluginsPage.tsx             # Plugin catalog + multi-instance manager (scope pills, priority, circuit health badge, reset, edit/create)
├── App.tsx                         # Wire /plugins route
└── Plugins.test.tsx                # Vitest tests for DynamicPluginForm (conditional fields, secrets, per-field errors, draft Test) & PluginsPage

tests/
├── unit/
│   ├── test_plugin_discovery.py    # Entry points, local drop-in, disabled local flag, incompatible api_version, syntax errors, ID collision precedence
│   ├── test_plugin_http.py         # Shared HTTP client proxy & credential redaction, TLS, User-Agent, custom transport, numeric & HTTP-date 429 Retry-After
│   ├── test_plugin_schema.py       # JSON Schema + UiFieldHint extraction, secret detection, per-field validation errors
│   └── test_plugin_rbac.py         # Admin vs scoped curator (read-only global, write own media) vs readonly matrix
├── contract/
│   └── test_plugin_compliance.py   # Runs shared assert_plugin_contract_compliance() against sample_indexer, sample_download_client & mock plugins
└── integration/
    ├── test_plugin_instances_api.py # Full CRUD, secret encryption/masking/partial update, draft test secret hydration, priority resolution, missing_plugin
    └── test_plugin_fault_isolation.py # Timeout cancellation, <10% parallel healthy overhead, 429 Retry-After, persisted circuit breaker across restart, manual reset, startup resilience (SC-005)
```

**Structure Decision**: Place all plugin platform primitives in a cohesive `src/media_harvester/core/plugins/` subpackage wired into Feature `001`'s existing FastAPI app factory, Alembic migration chain (`0002_plugin_registry`), `HealthService`, `EventBus`, and `SecretCipher`, keeping `frontend/src/components/DynamicPluginForm.tsx` reusable for future `003`–`011` settings views.

## Complexity Tracking

> No Constitution violations exist; zero exceptions required.
