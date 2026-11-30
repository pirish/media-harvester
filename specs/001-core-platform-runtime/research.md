# Phase 0 Research & Technical Decisions: Core Platform & Composable Instance Runtime

**Feature**: `001-core-platform-runtime`  
**Date**: 2026-11-29  
**Inputs**: `specs/001-core-platform-runtime/spec.md`, `.specify/memory/constitution.md`, `docs/speckit/specs/001-core-platform-and-instance-runtime.md`

---

## R1. Configuration Precedence & Multi-Source Loading (`FR-001`, `FR-002`)

- **Decision**: Use `pydantic-settings` v2 with a custom `settings_customise_sources` chain enforcing exact precedence: `CLI arguments (Typer) > Environment variables (HARVESTER_*) > Config file (YAML via PyYAML or TOML via stdlib tomllib) > Defaults`. Validate `enabled_media_types` against `frozenset({"movies", "audiobooks", "tv", "music", "books"})` with non-empty enforcement and fail-fast startup error reporting.
- **Rationale**: `pydantic-settings` v2 natively handles typed coercion (CSV or JSON lists for `HARVESTER_ENABLED_MEDIA_TYPES`), nested settings groups (auth, OIDC, database, task queue, logging), and strict validation errors before Uvicorn binds any network port.
- **Alternatives considered**:
  - `dynaconf`: Heavier magic/implicit behavior and weaker static type checking with `mypy` compared to Pydantic v2.
  - Custom `argparse` + manual dict merging: Error-prone nested override semantics and boilerplate validation.

## R2. Dual Relational Storage & Per-Instance Schema Isolation (`FR-004`, `FR-006`)

- **Decision**: Use SQLAlchemy 2.x async (`create_async_engine`, `async_sessionmaker`) with `aiosqlite` (default zero-config local storage) and `asyncpg` (PostgreSQL 16+ shared/fleet storage), managed by Alembic async migrations.
  - **SQLite concurrency**: Register a SQLAlchemy `connect` listener executing `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA busy_timeout=15000`, and `PRAGMA foreign_keys=ON`.
  - **PostgreSQL schema isolation**: When `db_schema` is configured (default `public`), ensure the schema exists at startup (`CREATE SCHEMA IF NOT EXISTS`), configure engine-level `execution_options(schema_translate_map={None: db_schema})`, and set Alembic `version_table_schema=db_schema`.
  - **Conditional media migrations**: Keep core migrations under `src/media_harvester/core/db/migrations/`; future media domains (`006`–`010`) register optional version locations mounted in Alembic strictly when enabled, so disabled media domains never execute migrations and previously enabled domain tables remain dormant and untouched (`FR-004`).
- **Rationale**: Satisfies Constitution Technical Standards and `SC-002`/`SC-005` with zero external dependencies for homelab users while scaling cleanly to five concurrent PostgreSQL-backed instances.
- **Alternatives considered**:
  - Separate databases per instance only (no schema isolation): Harder to manage in managed Postgres/homelab setups where operators prefer one DB with per-instance schemas.
  - Raw SQL / `databases` library: Loses typed ORM mappings, dialect portability, and clean Alembic autogenerate support.

## R3. Secret Protection, Encryption-at-Rest & Log Redaction (`FR-005`, `FR-013`)

- **Decision**:
  - **Log pipeline**: Use `structlog` configured with `contextvars` for `request_id` and `task_run_id` correlation IDs, supporting both JSON and console renderers, plus a rotating file handler (`RotatingFileHandler`) powering the System log viewer/download endpoints.
  - **Secret redaction**: Implement a dedicated `RedactingProcessor` for `structlog` AND a sanitizer helper for status/error payloads that redacts (a) known sensitive key names (`password`, `secret`, `token`, `api_key`, `authorization`, `cookie`, `dsn`, `database_url`), (b) embedded credentials in URLs (`scheme://user:pass@host`), and (c) an in-memory registry of active runtime secret values (API keys, OIDC client secret, secret `ScopedSetting` values).
  - **Encryption at rest**: Use `cryptography.fernet.Fernet` with a 32-byte key derived via HKDF-SHA256 from optional `HARVESTER_SECRET_KEY`. Store secret values with an explicit prefix (`enc:v1:<ciphertext>` when encrypted, `plain:<value>` when encryption key is unconfigured). If encrypted settings exist at startup without a matching key, fail fast with a clear remediation message.
- **Rationale**: Authenticated symmetric encryption (`Fernet`) is battle-tested, FIPS/standard-compliant, and version-prefixed for future key rotation without silent corruption.
- **Alternatives considered**:
  - Unauthenticated AES-CBC or custom crypto: Insecure and error-prone.
  - Mandatory external KMS/Vault: Violates zero-config homelab usability.

## R4. Pragmatic Auth, First-Run Setup, RBAC & OIDC Break-Glass (`FR-010`, Clarifications Q1, Q2, Q4)

- **Decision**: Implement a pluggable `AuthProvider` protocol plus a centralized `AuthorizationService` and FastAPI dependency layer:
  - **Password hashing**: `argon2-cffi` (Argon2id with OWASP-recommended parameters).
  - **Default mode & first-run bootstrap (Q1)**: Default `auth_mode="forms"`. On startup in `forms`/`basic` mode, if zero `admin` users exist and `HARVESTER_ADMIN_USERNAME` + `HARVESTER_ADMIN_PASSWORD` are supplied, atomically seed the admin user. Otherwise expose `setup_required: true` in `/api/v1/system/bootstrap` and allow one-time `POST /api/v1/auth/setup` guarded by an atomic DB transaction; once any admin exists, `/api/v1/auth/setup` permanently returns `403 Forbidden`. Auto-generate an initial rotatable API key on first boot (stored hashed via SHA-256 + visible 8-char prefix).
  - **Session management**: Server-verified opaque session tokens stored in `auth_sessions` (or HMAC-signed cookies backed by session records) in `HttpOnly`, `SameSite=Lax`, configurable `Secure` cookies, enabling instant logout/revocation.
  - **Modes**: `none`, `basic`, `forms`, `external` (trusted reverse-proxy header, e.g., `Remote-User` + optional group header), and optional `oidc` (`authlib` AsyncOAuth2Client with PKCE + OIDC discovery, group/claim-to-role mapping).
  - **OIDC break-glass (Q4)**: Rotatable `X-Api-Key` headers always remain valid; local break-glass `admin` password login remains enabled by default (`auth_oidc_allow_local_admin_fallback=True`, disableable by policy) so operators can recover from identity provider outages.
  - **RBAC matrix (Q2)**:
    - `admin`: Full access to all enabled domains, `core` settings, user/role/API-key management, health, tasks, and logs.
    - `curator` (scoped to `allowed_media_types`): Read/write on allowed `media:{media_type}` endpoints and `media:{media_type}` settings; `403 Forbidden` on disallowed media types, `core` settings, users/roles/API keys, and system logs.
    - `readonly` (scoped to `allowed_media_types`): Read-only on allowed `media:{media_type}` endpoints and `media:{media_type}` settings; `403 Forbidden` on all writes and `core` admin resources.
- **Rationale**: Satisfies frictionless single-admin defaults, enterprise SSO/RBAC scaling, and zero-lockout resilience without forcing third-party auth dependencies on homelab users.
- **Alternatives considered**:
  - Stateless JWT-only sessions: Harder to revoke immediately on password reset, role change, or logout.
  - `passlib`: Unmaintained on Python 3.13+ (`crypt` stdlib removal); `argon2-cffi` directly is cleaner and Python 3.12/3.13 native.

## R5. Pluggable `TaskQueueBackend`, Lease Heartbeats & Crash Recovery (`FR-007`, `FR-008`, Clarification Q3)

- **Decision**: Define an async `TaskQueueBackend` Protocol (`enqueue`, `schedule`, `claim`, `heartbeat`, `ack`, `nack`, `cancel`, `reap_stale_leases`, `get_status`, `list_runs`, `health_check`) with a built-in `DatabaseTaskQueue` default and a named backend registry allowing external brokers (e.g., Redis/RabbitMQ in `012`) to plug in via configuration.
  - **Claim semantics**:
    - On PostgreSQL: `SELECT ... FROM task_runs WHERE status = 'queued' AND available_at <= now() ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 1` (enables split `web`/`worker` processes cleanly).
    - On SQLite: Transactional claim within a single-process asyncio worker pool (serialized through SQLite's WAL write lock with short claim transactions).
  - **Singleton locking**: Enforced transactionally when enqueuing (`queued`/`running` check per `task_key` when `singleton=True`; returns conflict/already-running signal without duplicating execution).
  - **Heartbeat leases & bounded crash recovery (Q3)**:
    - Active workers renew `lease_expires_at` periodically (default `lease_seconds=60`, heartbeat every `15s`).
    - On startup (for orphaned runs from dead workers) and on a periodic reaper tick, any `running` run with `lease_expires_at < utcnow()` is marked `interrupted`, releasing its singleton lock.
    - If `attempt < max_attempts` (default `max_attempts=3`), the reaper automatically enqueues a replacement run with `attempt = previous.attempt + 1`; if `attempt >= max_attempts`, the task transitions to terminal `failed` with a clear retry-exhaustion message.
  - **External broker startup check**: `backend.health_check()` runs during startup lifespan; if an explicitly configured external broker is unreachable, startup surfaces a clear readiness/health error (`503`/error health entry) rather than silently dropping jobs.
- **Rationale**: Works with zero infrastructure on SQLite, scales horizontally with PostgreSQL `SKIP LOCKED`, prevents wedged singleton locks after crashes, and avoids infinite crash loops via bounded retries.
- **Alternatives considered**:
  - APScheduler alone (in-memory): No persistence across restarts, no split `web`/`worker` claim semantics, no lease recovery.
  - Mandatory Celery/Redis in v1: Breaks zero-dependency homelab deployment (violates Constitution Data Persistence & Queueing standard).

## R6. Real-Time Status Stream & Modular React/TypeScript Web Shell (`FR-003`, `FR-004`, `FR-011`, `FR-012`)

- **Decision**:
  - **Live Event Stream**: Server-Sent Events (SSE) at `GET /api/v1/system/events` backed by an in-process async pub/sub `EventBus` (JSON event frames with `id`, `event`, `media_type`, `payload`). Every subscriber filters events through the authenticated principal's RBAC `allowed_media_types` before emission.
  - **Frontend Stack**: React 19 + TypeScript (strict mode) + Vite 6 + React Router v7 + TanStack Query v5 + CSS custom properties (theme tokens per media type).
  - **Dynamic Lazy Workspaces**: On boot, the SPA fetches `GET /api/v1/system/bootstrap` (returning `instance_id`, `instance_name`, `instance_mode`, `setup_required`, `auth_mode`, `user`, and RBAC-filtered `enabled_media_types` with theme accent metadata). Only enabled, permitted media workspaces are resolved through `React.lazy()` dynamic imports (`frontend/src/workspaces/<media_type>/`).
    - Visual theme accents (from Technical Plan Hints): `movies` = amber/gold (`#f59e0b`), `audiobooks` = violet/indigo (`#8b5cf6`), `tv` = cyan/blue (`#06b6d4`), `music` = emerald (`#10b981`), `books` = terracotta/warm-orange (`#ea580c`).
    - In `single` mode, the workspace switcher is omitted and the user lands directly in that single domain's workspace.
    - In `multi` mode, a compact workspace switcher lets users switch between permitted workspaces in `< 500ms` while dynamically updating `--accent-primary` CSS tokens.
  - **Static Serving**: FastAPI serves the built SPA from `frontend/dist` at `/` with SPA fallback for client-side routes (never intercepting `/api/*`), while Vite proxies `/api` during local development.
- **Rationale**: SSE is HTTP-native, automatically reconnects through reverse proxies (Nginx/Traefik/Caddy) without WebSocket upgrade headaches, and `React.lazy` guarantees disabled media code is never fetched or executed by the browser.
- **Alternatives considered**:
  - WebSockets: Unnecessary bidirectional complexity for server-to-client status pushes and more fragile behind misconfigured reverse proxies.
  - Single monolithic bundle with `if (enabled)` UI hiding: Violates Principle IV lazy-loaded workspace isolation.

## R7. Placeholder Media Module Harness for Feature 001 Verification (`FR-003`, `FR-004`, `SC-001`–`SC-003`)

- **Decision**: Ship five lightweight foundational `MediaModule` registrations (`movies`, `audiobooks`, `tv`, `music`, `books`) under `src/media_harvester/media/<domain>/module.py` and matching lazy frontend workspace shells under `frontend/src/workspaces/<domain>/index.tsx`. Each foundational module registers:
  - Its descriptor (label, icon, visual accent token, route prefix `/api/v1/<domain>`, settings scope `media:<domain>`).
  - Minimal domain status/ping and domain-scoped settings endpoints (e.g., `GET /api/v1/<domain>/status`, `GET/PUT /api/v1/<domain>/settings`) plus one lightweight sample/maintenance scheduled task (e.g., `<domain>.health_ping`) so `001` integration tests can prove strict route mounting (`404` when disabled), RBAC scoping (`curator` vs `readonly`), settings isolation, lazy UI loading, and 5-instance concurrent operation end-to-end before full media features `006`–`010` are built.
- **Rationale**: Allows `001` to satisfy every acceptance scenario and success criterion (`SC-001`–`SC-006`) independently while establishing the exact module packages that `006`–`010` will expand without breaking changes.
- **Alternatives considered**:
  - Test-only fake modules inside `tests/`: Would leave the real bootable server unable to start with `HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks` in development or Docker before `006`/`007` land.
