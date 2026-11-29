# Feature Specification: Core Platform & Composable Instance Runtime

**Feature Branch**: `001-core-platform-and-instance-runtime`  
**Milestone**: M1 — Foundation & Dual-Media MVP (Movies + Audiobooks)  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: None (Foundational)

---

## Overview

Establish the bootable Media Harvester server runtime, configuration system, dual SQLite/PostgreSQL persistence layer, pragmatic + RBAC/OIDC-ready authentication framework, pluggable background task queue & scheduler, system health diagnostics, and modular React/TypeScript web shell. Crucially, this feature implements **composable instance topology** so an operator can launch Media Harvester configured for a **single dedicated media type** (e.g., Movies only or Audiobooks only), **dedicated separate instances per media type**, or a **combined multi-media instance**, with strict isolation of routes, settings, scheduled tasks, visual accents, and UI navigation for enabled media types only.

---

## User Scenarios & Testing

### User Story 1 — Boot as a Single Dedicated Media-Type Instance (Priority: P1)
As a Homelab Curator or Scale-Out Operator, I want to start Media Harvester configured for a single media type (e.g., `movies` or `audiobooks`) so that the instance runs with minimal footprint, exposes only that media type's UI, API routes, settings, and background jobs, and cannot interfere with other media domains.

**Independent Test**: Start the server with `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks` against an empty database, inspect active API routes, web navigation, settings scopes, and scheduler jobs, and verify only `audiobooks` and core system endpoints exist.

**Acceptance Scenarios**:
1. **Given** an instance configured with `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks`, **When** the server starts, **Then** `/api/v1/system/status` reports `enabled_media_types: ["audiobooks"]` and `instance_mode: "single"`.
2. **Given** an instance running with only `audiobooks` enabled, **When** a client requests `/api/v1/movies/...` or `/api/v1/tv/...`, **Then** the server returns `404 Not Found` (routes for disabled media types are never mounted).
3. **Given** an instance running with only `audiobooks` enabled, **When** a user opens the web UI, **Then** the SPA boots directly into the dedicated Audiobooks workspace with Audiobooks branding/accent color and zero navigation clutter from disabled media types.

---

### User Story 2 — Run Concurrent Dedicated Instances per Media Type (Priority: P1)
As a Scale-Out Operator, I want to run separate Media Harvester instances simultaneously—one dedicated to each media type—so each media domain scales, restarts, and persists independently.

**Independent Test**: Launch two instances concurrently (Instance A with `movies` on port 8001, Instance B with `audiobooks` on port 8002) using separate SQLite data directories (and also test against separate PostgreSQL schemas), modify settings on Instance A, and confirm zero cross-contamination with Instance B.

**Acceptance Scenarios**:
1. **Given** Instance A (`movies`, port 8001, `instance_id=movies-prod`) and Instance B (`audiobooks`, port 8002, `instance_id=audiobooks-prod`), **When** both boot simultaneously, **Then** both start cleanly with distinct instance identifiers, independent database state, and zero lock contention.
2. **Given** Instance A updates its root folder and download client category settings, **When** Instance B queries its own settings, **Then** Instance B's settings remain completely unaffected.

---

### User Story 3 — Run a Combined Multi-Media Instance with Isolated Workspaces (Priority: P2)
As a Homelab Curator on a single small server, I want to enable multiple (or all five) media types in one Media Harvester instance while still getting dedicated, visually distinct interfaces and isolated settings for each media type.

**Independent Test**: Start the server with `HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks`, verify both lazy-loaded workspaces appear in the top-level switcher with distinct accent colors and domain navigation, and verify each workspace stores and retrieves independent settings.

**Acceptance Scenarios**:
1. **Given** an instance configured with `HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks`, **When** the user opens the web UI, **Then** a media-type workspace switcher lets the user move seamlessly between the dedicated Movies workspace and the dedicated Audiobooks workspace, each with its own domain sidebar, settings panel, and visual theme accent.
2. **Given** both `movies` and `audiobooks` are enabled in one instance, **When** the user saves a setting under `movies`, **Then** `audiobooks`'s corresponding setting remains independently configured and unchanged.

---

### User Story 4 — Pragmatic Auth + Optional Multi-User RBAC/OIDC, Pluggable Task Queue & System Health (Priority: P2)
As an Administrator, I want zero-friction `*arr`-style authentication by default (plus optional multi-user RBAC & OIDC for larger deployments), reliable background task execution via a pluggable queue backend, and actionable system health diagnostics.

**Independent Test**: Verify (a) `forms` + `X-Api-Key` auth, (b) optional multi-user RBAC where a `readonly` user scoped to `movies` can view Movies but gets `403 Forbidden` on write mutations or `audiobooks`, (c) manual task trigger on the default DB-backed queue, and (d) health check detecting an unwritable data directory.

**Acceptance Scenarios**:
1. **Given** authentication is set to `forms` (single-admin default), **When** an unauthenticated request hits `/api/v1/system/status` without `X-Api-Key`, **Then** the server returns `401 Unauthorized`; with a valid `X-Api-Key`, it returns `200 OK`.
2. **Given** multi-user RBAC mode is enabled with a `curator` user granted access to `movies` only (and not `audiobooks`), **When** that user calls `POST /api/v1/movies` it succeeds, and when calling `POST /api/v1/audiobooks` or `/api/v1/system/settings` it returns `403 Forbidden`.
3. **Given** OIDC/OAuth2 auth is configured, **When** a user authenticates via the OIDC provider, **Then** the session maps provider claims/groups to local roles cleanly.
4. **Given** a registered background job, **When** triggered via the System Tasks UI/API, **Then** the job is dispatched through the configured `TaskQueueBackend` (DB-backed default or external broker plugin), logs start/completion/duration, and prevents duplicate concurrent execution of singleton jobs.
5. **Given** a configured root folder becomes unwritable or missing, **When** the health check runs, **Then** `/api/v1/system/health` reports a warning/error entry with a clear remediation message.

---

## Edge Cases

- **Invalid or empty `HARVESTER_ENABLED_MEDIA_TYPES`**: Fails fast at startup with a clear validation error listing valid media types (`movies`, `audiobooks`, `tv`, `music`, `books`).
- **Database engine switch / migration mismatch**: Startup checks Alembic migration version and either auto-applies pending migrations (configurable) or exits cleanly with actionable instructions.
- **SQLite concurrent write burst**: SQLite connections enable WAL mode and busy timeouts so background tasks do not trigger `database is locked` errors on normal homelab loads.
- **Secret leakage**: Configured API keys, database URLs with passwords, OIDC client secrets, and auth secrets never appear in plain text in `/api/v1/system/status`, logs, or error traces.
- **Optional external broker unavailable at startup**: If operator explicitly configures an external `TaskQueueBackend` (e.g., Redis/RabbitMQ) that is unreachable, startup surfaces a clear readiness/health error rather than silently dropping jobs.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST accept configuration via environment variables, YAML/TOML config file, and CLI flags with clear precedence (`CLI > Env > Config File > Defaults`).
- **FR-002**: System MUST support configuring `enabled_media_types` as any non-empty subset of `{movies, audiobooks, tv, music, books}` and derive `instance_mode` (`single` vs `multi`).
- **FR-003**: System MUST provide a Media Module registration contract allowing each media type to register its own API router (`/api/v1/{media_type}/...`), database models/migrations, scheduled jobs, settings namespace, and frontend workspace metadata (label, icon, accent color, lazy route bundle)—only when enabled.
- **FR-004**: System MUST maintain strictly scoped settings storage partitioned by `scope` (`core` vs `media:{media_type}`) so per-media-type settings never collide.
- **FR-005**: System MUST support both **SQLite (WAL mode)** as zero-config default and **PostgreSQL** (with optional per-instance schema isolation) via versioned database migrations.
- **FR-006**: System MUST provide a built-in async scheduler and a **pluggable `TaskQueueBackend` contract**—shipping with a zero-dependency DB-backed queue default (single-process SQLite/Postgres + split `web`/`worker` Postgres `SKIP LOCKED`) while cleanly supporting external broker backends (Redis/RabbitMQ) via configuration/plugin.
- **FR-007**: System MUST provide a System Health Check framework capable of running periodic and on-demand checks and surfacing `ok`, `warning`, and `error` statuses with actionable messages.
- **FR-008**: System MUST support pragmatic authentication modes (`none`, `basic`, `forms`, `external` reverse-proxy header, plus always-on rotatable `X-Api-Key`) AND optional multi-user **RBAC** (`admin`, `curator`, `readonly` roles with optional per-media-type scoping) and **OIDC/OAuth2** login via a pluggable `AuthProvider` layer.
- **FR-009**: System MUST expose clean versioned REST APIs under `/api/v1/` (OpenAPI 3.1), reserve a router mount hook for optional post-MVP API compatibility shims (such as `*arr v3`), and provide an SSE/WebSocket stream for live UI status updates.
- **FR-010**: System MUST serve a modular **React + TypeScript + Vite SPA** shell that queries `/api/v1/system/bootstrap` on load and dynamically mounts only the lazy-loaded workspaces, navigation, visual accents, and settings pages for `enabled_media_types` (filtered by the current user's RBAC permissions when enabled).
- **FR-011**: System MUST produce structured logs (JSON or console) with secret redaction and request/job correlation IDs, plus a log viewer/download endpoint in System settings.

### Key Entities
- **InstanceConfig**: Runtime identity (`instance_id`, `instance_name`, `enabled_media_types`, `instance_mode`, `base_url`, `database_url`, `db_schema`, `task_queue_backend`, `data_dir`).
- **ScopedSetting**: Namespaced configuration record (`scope`, `key`, `value`, `is_secret`, `updated_at`).
- **ScheduledTask / TaskRun**: Definition and execution history of recurring and ad-hoc background jobs (`task_key`, `media_type`, `interval`, `status`, `started_at`, `finished_at`, `error`).
- **HealthCheckResult**: Diagnostic item (`source`, `media_type`, `severity`, `code`, `message`, `checked_at`).
- **UserAccount / RoleBinding / ApiKey**: Local or OIDC-linked users, RBAC role assignments (`role`, `allowed_media_types`), and rotatable API keys (with optional role/scope binding).

---

## Success Criteria

- **SC-001**: A single-media instance (`movies` or `audiobooks`) boots from cold start to healthy `/api/v1/system/status` in under 3 seconds and mounts zero routes/jobs/UI nav from disabled media types.
- **SC-002**: Five concurrent dedicated instances (one per media type) pass an automated integration test running simultaneously with zero shared-state interference or lock failures.
- **SC-003**: 100% of core endpoints pass OpenAPI schema validation, RBAC authorization enforcement tests, and secret-redaction checks.
- **SC-004**: Database migrations apply cleanly on both SQLite (WAL) and PostgreSQL 16+, and the `TaskQueueBackend` contract passes compliance tests on the DB-backed backend and a mock external broker backend.

---

## Out of Scope (Deferred to Later Specs)
- Plugin discovery and third-party plugin contracts (`002`).
- Indexers and download clients (`003`, `004`).
- Concrete media domain implementations (`006`–`010`).
- Cross-instance fleet config sync and concrete Redis/RabbitMQ production broker adapter (`012`).
- Optional `*arr v3` API compatibility shim (post-MVP plugin).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Backend**: Python 3.12+, FastAPI, Uvicorn, Pydantic v2 + `pydantic-settings`, SQLAlchemy 2.x (async) + Alembic (`aiosqlite`, `asyncpg`), `structlog`, `argon2-cffi` (password hashing), `authlib` (optional OIDC client).
- **Task Queue Abstraction**: Define `TaskQueueBackend` protocol (`enqueue`, `schedule`, `claim`, `ack`, `nack`, `cancel`, `get_status`) with built-in `DatabaseTaskQueue` (asyncio worker pool on SQLite / `FOR UPDATE SKIP LOCKED` on PostgreSQL) and entry-point hook for external broker backends (`taskiq-redis`, `taskiq-aio-pika`, etc. implemented in `012`).
- **Frontend Shell**: React 18/19 + TypeScript + Vite + React Router + TanStack Query; each media module exports a lazy-loaded route tree + theme accent tokens (e.g., Movies = amber/gold, Audiobooks = violet/indigo, TV = cyan/blue, Music = emerald, Books = terracotta/warm-orange) mounted strictly when present in `/api/v1/system/bootstrap`.
- **Packaging**: `pyproject.toml` with clean namespace packages (`media_harvester.core`, `media_harvester.media.*`) and multi-arch Dockerfile supporting `HARVESTER_ENABLED_MEDIA_TYPES`.
