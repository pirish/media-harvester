# Implementation Plan: Core Platform & Composable Instance Runtime

**Branch**: `001-core-platform-runtime` | **Date**: 2026-11-29 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-core-platform-runtime/spec.md`

## Summary

Establish the foundational Media Harvester platform runtime supporting composable deployment topologies (single dedicated media-type instance, concurrent multi-instance fleet, or combined multi-media homelab instance) from a single Python 3.12+ / FastAPI backend and modular React + TypeScript + Vite SPA shell. Core architecture centers on a strict `MediaModule` registration contract (zero routes, migrations, UI bundles, or jobs for disabled domains, with dormant preservation when toggled off), dual SQLAlchemy 2.x async + Alembic persistence (SQLite WAL default and PostgreSQL 16+ with per-instance `db_schema`), a pluggable `TaskQueueBackend` (DB-backed default with heartbeat leases, `SKIP LOCKED` Postgres claiming, and bounded crash-recovery retries), pragmatic + RBAC/OIDC-ready authentication (defaulting to `forms` with headless/one-time web setup, rotatable API keys, and break-glass local admin fallback), System Health checks, redacted structured logging, and RBAC-filtered SSE live status updates.

## Technical Context

**Language/Version**: Python 3.12+ (tested on 3.12 & 3.13) for backend; TypeScript 5.x (strict) + Node.js 20+ for frontend SPA

**Primary Dependencies**:
- Backend: FastAPI, Uvicorn, Pydantic v2, `pydantic-settings`, SQLAlchemy 2.x (async), Alembic, `aiosqlite`, `asyncpg`, `structlog`, `argon2-cffi`, `authlib`, `cryptography` (Fernet), `PyYAML`, `typer`
- Frontend: React 19, TypeScript, Vite 6, React Router v7, TanStack Query v5

**Storage**: Dual relational persistence via SQLAlchemy 2.x async + Alembic — SQLite (WAL mode, `busy_timeout=15000`) as zero-config default; PostgreSQL 16+ with optional per-instance schema isolation (`db_schema` via `schema_translate_map`) for multi-instance fleets

**Testing**: `pytest`, `pytest-asyncio`, `httpx` (ASGI `AsyncClient`), `mypy --strict`, `ruff` (backend); `vitest`, `@testing-library/react`, `tsc --noEmit` (frontend)

**Target Platform**: Linux servers and containers (multi-arch Docker / OCI), macOS/WSL2 local development, modern evergreen browsers for SPA

**Project Type**: Modular full-stack web service (Python backend + embedded React/TypeScript SPA + CLI entry point `media-harvester`)

**Performance Goals**:
- Single-media cold boot to healthy `/api/v1/system/status` in `< 3 seconds` (`SC-001`)
- Combined multi-media workspace switching in `< 500ms` after shell load (`SC-003`)
- Zero SQLite lock errors under normal concurrent homelab UI + background task writes (`SC-002`)

**Constraints**:
- Zero external infrastructure required for default single/combined homelab deployment (SQLite WAL + `DatabaseTaskQueue`)
- Zero plaintext secrets in logs, `/api/v1/system/status`, settings readbacks, or error responses (`FR-013`, `SC-004`)
- Strict zero-footprint isolation for disabled media types with dormant data preservation when disabled (`FR-004`)
- No direct BitTorrent/NNTP transfers or sidecar metadata writes (Constitution Principles I & II)

**Scale/Scope**:
- Supports 1–5 enabled media domains (`movies`, `audiobooks`, `tv`, `music`, `books`) in single, 5-instance concurrent fleet, or combined mode
- Foundational feature (`001`) establishing core tables (8 tables), `/api/v1/` core + dynamic media-module endpoints, SPA shell + 5 foundational lazy workspace modules, and packaging (`pyproject.toml` + multi-arch `Dockerfile`)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle / Standard | Pre-Research Gate | Post-Design Re-Check | Evidence / Verification |
|----------------------|-------------------|----------------------|-------------------------|
| **I. Strict Download Delegation** | PASS | PASS | Zero BitTorrent, NNTP, or media-payload download logic in `001`. |
| **II. Strict File-Organization Boundary** | PASS | PASS | Zero media file writes, sidecar files, or tag/external DB mutation; storage health checks are read/writability checks on `data_dir`/configured paths only. |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | `MediaModuleRegistry` mounts routes, tasks, checks, and migrations strictly for `enabled_media_types`; supports single, concurrent fleet (SQLite + Postgres `db_schema`), and combined modes via config only; disabled media data preserved dormant. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | `scoped_settings` partitioned by `core` vs `media:{media_type}`; SPA lazy-loads distinct per-media workspaces (`React.lazy`) with distinct visual accent tokens (`amber`, `violet`, `cyan`, `emerald`, `terracotta`). |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | Defines versioned typed protocols (`MediaModule`, `TaskQueueBackend`, `AuthProvider`, `HealthCheck`) and reserves `mount_compat_router` hook; third-party plugin discovery cleanly bounded to `002`. |
| **VI. Non-Destructive, Deterministic Library File Ops** | PASS | PASS | No library mutations in `001`; toggling a media type off preserves persisted settings/data non-destructively. |
| **VII. Async-First Python, Strong Typing & Contract-First Testing** | PASS | PASS | Python 3.12+, `mypy --strict`, Pydantic v2, async SQLAlchemy 2.x, OpenAPI 3.1 `/api/v1/`, unit + `TaskQueueBackend` contract tests + SQLite/Postgres integration tests. |
| **Security, Persistence & Observability Standards** | PASS | PASS | `structlog` secret redaction + correlation IDs, optional Fernet encryption-at-rest, Argon2id passwords, default `forms` auth + headless/one-time setup + RBAC + OIDC w/ local admin fallback, dual SQLite WAL / PostgreSQL, pluggable `TaskQueueBackend`. |

**Gate Result**: **PASSED** (0 violations pre-research and post-design).

## Project Structure

### Documentation (this feature)

```text
specs/001-core-platform-runtime/
├── plan.md                        # This implementation plan
├── research.md                    # Phase 0 architecture & technology decisions
├── data-model.md                  # Phase 1 relational schema, runtime config & state machines
├── quickstart.md                  # Phase 1 runnable end-to-end validation guide
├── contracts/
│   ├── openapi-core-v1.yaml       # Core REST + SSE OpenAPI 3.1 specification
│   └── protocols.md               # Typed Python & TypeScript module/backend contracts
├── checklists/
│   └── requirements.md            # Specification quality checklist (16/16 passing)
└── tasks.md                       # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
pyproject.toml
Dockerfile
.dockerignore
src/
└── media_harvester/
    ├── __init__.py
    ├── cli.py                     # Typer CLI entry point (serve, db migrate, config check)
    ├── core/
    │   ├── __init__.py
    │   ├── app.py                 # FastAPI app factory, lifespan, compat-router hook, SPA mount
    │   ├── config.py              # InstanceConfig (pydantic-settings: CLI > Env > YAML/TOML > Defaults)
    │   ├── logging.py             # structlog config, correlation IDs, secret redactor, rotating log file
    │   ├── crypto.py              # Optional Fernet encryption-at-rest & SHA-256 token hashing
    │   ├── events.py              # Async EventBus & RBAC-filtered SSE stream manager
    │   ├── modules/
    │   │   ├── __init__.py
    │   │   ├── contracts.py       # MediaModule Protocol & MediaModuleDescriptor
    │   │   └── registry.py        # Conditional discovery & mounting strictly for enabled_media_types
    │   ├── db/
    │   │   ├── __init__.py
    │   │   ├── engine.py          # Async SQLAlchemy engine (SQLite WAL / PostgreSQL schema_translate_map)
    │   │   ├── base.py            # DeclarativeBase & UTC timestamp mixins
    │   │   ├── models.py          # ScopedSetting, ScheduledTask, TaskRun, HealthCheckResult, User, RoleBinding, ApiKey, AuthSession
    │   │   ├── migrations/        # Alembic env.py & core schema revisions
    │   │   └── migrate.py         # Startup auto-migration & version check helper
    │   ├── settings/
    │   │   ├── __init__.py
    │   │   └── service.py         # ScopedSetting CRUD, secret masking, encryption/decryption
    │   ├── auth/
    │   │   ├── __init__.py
    │   │   ├── contracts.py       # AuthProvider Protocol, Principal, Role, AuthMode
    │   │   ├── providers.py       # None, Basic, Forms, ExternalHeader, OIDC (authlib) providers
    │   │   ├── service.py         # User/Role/ApiKey/Session management, atomic first-run setup
    │   │   └── dependencies.py    # FastAPI auth & RBAC dependencies (require_admin, require_media_access, etc.)
    │   ├── tasks/
    │   │   ├── __init__.py
    │   │   ├── contracts.py       # TaskQueueBackend Protocol, ScheduledTaskDefinition, TaskRunDTO
    │   │   ├── database_queue.py  # Built-in DatabaseTaskQueue (SQLite async pool + Postgres SKIP LOCKED)
    │   │   ├── registry.py        # TaskQueueBackend factory & task handler registry
    │   │   └── runner.py          # Async scheduler loop, worker loop, heartbeat & stale-lease reaper
    │   ├── health/
    │   │   ├── __init__.py
    │   │   ├── contracts.py       # HealthCheck Protocol & HealthCheckOutcome
    │   │   └── service.py         # Built-in core checks & periodic/on-demand runner
    │   └── api/
    │       ├── __init__.py
    │       ├── router.py          # Aggregates /api/v1 core sub-routers
    │       ├── schemas.py         # Pydantic v2 request/response DTOs matching OpenAPI 3.1
    │       ├── system.py          # /system/bootstrap, /system/status, /system/health, /system/events, /system/logs*
    │       ├── settings.py        # /settings/{scope}
    │       ├── tasks.py           # /tasks, /tasks/{key}/trigger, /tasks/runs, /tasks/runs/{id}/cancel
    │       └── auth.py            # /auth/setup, /login, /logout, /me, /oidc/*, /users, /api-keys*
    └── media/
        ├── __init__.py
        ├── _scaffold.py           # Shared helper for foundational domain status/settings router
        ├── movies/
        │   └── module.py          # Movies MediaModule descriptor + foundational status/settings/task
        ├── audiobooks/
        │   └── module.py          # Audiobooks MediaModule descriptor + foundational status/settings/task
        ├── tv/
        │   └── module.py          # TV Series MediaModule descriptor + foundational status/settings/task
        ├── music/
        │   └── module.py          # Music MediaModule descriptor + foundational status/settings/task
        └── books/
            └── module.py          # Books MediaModule descriptor + foundational status/settings/task

frontend/
├── package.json
├── tsconfig.json
├── vite.config.ts
├── index.html
└── src/
    ├── main.tsx
    ├── App.tsx                    # Bootstrap loader, auth/setup routing, lazy workspace router
    ├── api/
    │   ├── client.ts              # Typed fetch client + TanStack Query hooks
    │   └── events.ts              # EventSource SSE hook with auto-reconnect
    ├── components/
    │   ├── ShellLayout.tsx        # App chrome, conditional workspace switcher, theme accent injector
    │   ├── ProtectedRoute.tsx     # Setup redirect, login gate, zero-permitted-media empty state
    │   └── SecretField.tsx        # Write-only masked secret input component
    ├── pages/
    │   ├── SetupPage.tsx          # One-time first-run admin bootstrap screen
    │   ├── LoginPage.tsx          # Forms login + OIDC redirect + break-glass local admin toggle
    │   ├── SystemStatusPage.tsx   # Instance identity, health checks, live tasks, log viewer/download
    │   ├── SettingsPage.tsx       # Core settings (admin) & Users/RBAC/API Keys management
    │   └── NoAccessPage.tsx       # Clean state for authenticated users with zero permitted enabled domains
    └── workspaces/
        ├── registry.ts            # Lazy React.lazy loaders mapped strictly by MediaType
        ├── WorkspaceShell.tsx     # Shared domain shell framing isolated per-media settings & status
        ├── movies/index.tsx       # Amber-accented Movies workspace shell
        ├── audiobooks/index.tsx   # Violet-accented Audiobooks workspace shell
        ├── tv/index.tsx           # Cyan-accented TV Series workspace shell
        ├── music/index.tsx        # Emerald-accented Music workspace shell
        └── books/index.tsx        # Terracotta-accented Books workspace shell

tests/
├── conftest.py                    # Shared async fixtures (temp SQLite instances, optional Postgres URL)
├── unit/
│   ├── test_config.py             # Precedence (CLI > Env > File > Defaults), invalid media fail-fast
│   ├── test_crypto_redaction.py   # Fernet encryption-at-rest, missing key fail-fast, structlog redaction
│   ├── test_rbac_policy.py        # admin / curator / readonly scope matrix
│   └── test_module_registry.py    # Conditional mounting & zero-footprint disabled domain checks
├── contract/
│   ├── test_task_queue_contract.py # Shared compliance suite run against DatabaseTaskQueue & MockExternalBroker
│   └── test_openapi_contract.py   # Validates FastAPI OpenAPI 3.1 schema & secret-redaction guarantees
└── integration/
    ├── test_single_instance.py    # US1: Cold boot <3s, 404 on disabled routes, zero disabled jobs
    ├── test_multi_instance_fleet.py # US2: 5 concurrent dedicated instances (SQLite + Postgres schemas)
    ├── test_combined_workspaces.py # US3: Multi-media settings isolation & dormant disable/re-enable
    ├── test_auth_rbac_oidc.py     # US4: Setup lock, API key rotation, RBAC 403s, mocked OIDC + break-glass
    └── test_tasks_health_logs.py  # US5: SSE live events, singleton 409, lease expiry/retry, health & logs
```

**Structure Decision**: Use a clean `src/media_harvester/` Python package layout (separating `core/` platform runtime from `media/<domain>/` self-contained modules so `002`–`012` plug in cleanly without refactoring) alongside a dedicated `frontend/` React + TypeScript + Vite workspace built into `frontend/dist` and served by FastAPI.

## Complexity Tracking

> No Constitution violations exist; zero exceptions required.
