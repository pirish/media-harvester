# Quickstart & Validation Guide: Core Platform & Composable Instance Runtime

**Feature**: `001-core-platform-runtime`  
**Date**: 2026-11-29  
**Contracts**: [openapi-core-v1.yaml](contracts/openapi-core-v1.yaml), [protocols.md](contracts/protocols.md)  
**Data Model**: [data-model.md](data-model.md)

---

## Prerequisites

- **Python**: 3.12+ with `uv` installed (`uv --version`)
- **Node.js**: 20+ with `npm` (`node --version && npm --version`)
- **Optional**: PostgreSQL 16+ (local service or container) for multi-instance PostgreSQL schema isolation & `SKIP LOCKED` verification

---

## 1. Environment Setup

```bash
# Install backend + dev dependencies
uv sync --all-extras

# Install and build modular React/TypeScript SPA shell
npm --prefix frontend install
npm --prefix frontend run build
```

---

## 2. Automated Verification Gates

Run the full quality gate suite (typing, linting, unit, contract, and integration tests):

```bash
# Backend static checks
uv run mypy src tests
uv run ruff check src tests

# Backend unit, contract, and integration tests (SQLite WAL + mock broker)
uv run pytest

# Optional: PostgreSQL 16+ migration, schema isolation, and SKIP LOCKED integration tests
HARVESTER_TEST_POSTGRES_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/harvester_test" \
  uv run pytest -m postgres

# Frontend strict typecheck and tests
npm --prefix frontend run typecheck
npm --prefix frontend run test
```

---

## 3. Runnable End-to-End Validation Scenarios

### Scenario A — Single Dedicated Media-Type Instance (US1 / SC-001)

```bash
HARVESTER_INSTANCE_ID=audiobooks-solo \
HARVESTER_ENABLED_MEDIA_TYPES=audiobooks \
HARVESTER_DATA_DIR=/tmp/mh-audiobooks \
HARVESTER_ADMIN_USERNAME=admin \
HARVESTER_ADMIN_PASSWORD=changeme123 \
  uv run media-harvester serve --port 8002
```

**Expected outcomes**:
- Cold start reaches healthy status in `< 3 seconds`.
- `GET http://localhost:8002/api/v1/system/bootstrap` returns `instance_mode: "single"`, `enabled_media_types: ["audiobooks"]`, `setup_required: false`.
- `GET http://localhost:8002/api/v1/movies/status` returns `404 Not Found`.
- Opening `http://localhost:8002/` signs in and loads directly into the violet-accented Audiobooks workspace with zero workspace switcher or disabled media navigation.

### Scenario B — Concurrent Dedicated Instances per Media Type (US2 / SC-002)

Start a second instance concurrently on another port and isolated data directory (or distinct `HARVESTER_DB_SCHEMA` on PostgreSQL):

```bash
HARVESTER_INSTANCE_ID=movies-solo \
HARVESTER_ENABLED_MEDIA_TYPES=movies \
HARVESTER_DATA_DIR=/tmp/mh-movies \
HARVESTER_ADMIN_USERNAME=admin \
HARVESTER_ADMIN_PASSWORD=changeme123 \
  uv run media-harvester serve --port 8001
```

**Expected outcomes**:
- Both `movies-solo` (8001) and `audiobooks-solo` (8002) run simultaneously with distinct `instance_id` values and zero lock contention.
- Updating `PUT /api/v1/settings/media:movies` on port 8001 has zero effect on port 8002.

### Scenario C — Combined Multi-Media Instance with Isolated Workspaces (US3 / SC-003)

```bash
HARVESTER_INSTANCE_ID=homelab-combined \
HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks \
HARVESTER_DATA_DIR=/tmp/mh-combined \
  uv run media-harvester serve --port 8989
```

**Expected outcomes**:
- First visit to `http://localhost:8989/` redirects to `/setup` (one-time admin creation because no bootstrap credentials were provided). Submitting creates the admin and permanently locks `POST /api/v1/auth/setup` (`403 Forbidden` afterward).
- Top-level workspace switcher transitions between Movies (amber accent) and Audiobooks (violet accent) in `< 500ms`; disabled domains (`tv`, `music`, `books`) are absent from UI, endpoints (`404`), and tasks.
- Saving a setting under `media:movies` leaves `media:audiobooks` untouched.
- Restarting with `HARVESTER_ENABLED_MEDIA_TYPES=audiobooks` hides `movies` completely while preserving `media:movies` settings dormant until re-enabled.

### Scenario D — RBAC, API Keys, Task Recovery, Health & Redacted Logs (US4, US5 / SC-004–SC-006)

1. **API Key Rotation**: Create/rotate an API key via `/api/v1/auth/api-keys`; confirm the old key returns `401 Unauthorized` and the new key returns `200 OK` on `/api/v1/system/status`.
2. **Scoped RBAC**: Enable `HARVESTER_AUTH_RBAC_ENABLED=true`, create a `curator` scoped to `movies` and a `readonly` user scoped to `movies`; verify `curator` can write `media:movies` settings (`200`) but receives `403 Forbidden` on `media:audiobooks`, `core` settings, and `/api/v1/auth/users`; verify `readonly` receives `403 Forbidden` on all writes.
3. **Tasks & Live SSE**: Trigger a task via `POST /api/v1/tasks/{task_key}/trigger`, verify live status events arrive over `GET /api/v1/system/events`, verify concurrent singleton trigger returns `409 Conflict`, and verify automated crash-recovery tests mark expired leases `interrupted` and retry up to `max_attempts` before `failed`.
4. **Health & Redaction**: Make a configured directory unwritable and invoke `POST /api/v1/system/health` to confirm an actionable warning/error entry; inspect `GET /api/v1/system/logs` and `/api/v1/system/logs/download` to confirm zero plaintext API keys, passwords, or OIDC secrets appear.
