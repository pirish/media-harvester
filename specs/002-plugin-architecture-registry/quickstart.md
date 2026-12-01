# Quickstart & Validation Guide: Plugin Architecture & Registry

**Feature**: `002-plugin-architecture-registry`  
**Date**: 2026-11-30  
**Contracts**: [openapi-plugins-v1.yaml](contracts/openapi-plugins-v1.yaml), [plugin-sdk.md](contracts/plugin-sdk.md)  
**Data Model**: [data-model.md](data-model.md)

---

## Prerequisites

- Feature `001` dependencies installed (`uv sync --all-extras`, `npm --prefix frontend install`)
- Database migrated cleanly (`uv run media-harvester db migrate` applies `0001_initial_core` → `0002_plugin_registry`)

---

## 1. Automated Verification Gates

```bash
# Backend static typing & lint
uv run mypy src tests
uv run ruff check src tests

# Backend unit, plugin contract compliance, and integration suites
uv run pytest

# Frontend strict typing, DynamicPluginForm / PluginsPage tests, and build
npm --prefix frontend run typecheck
npm --prefix frontend run test
npm --prefix frontend run build
```

---

## 2. Runnable End-to-End Validation Scenarios

### Scenario A — Local Drop-In Plugin Discovery & Dynamic Form Configuration (US1, US2 / SC-001)

```bash
TMPDIR=$(mktemp -d)
mkdir -p "$TMPDIR/plugins"
cp examples/plugins/sample_indexer.py "$TMPDIR/plugins/"
cp examples/plugins/sample_download_client.py "$TMPDIR/plugins/"

HARVESTER_INSTANCE_ID=plugins-demo \
HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks \
HARVESTER_DATA_DIR="$TMPDIR" \
HARVESTER_SECRET_KEY="demo-master-key" \
HARVESTER_AUTH_MODE=none \
  uv run media-harvester serve --port 8990
```

**Expected outcomes**:
- `GET http://localhost:8990/api/v1/plugins` lists `sample-indexer` and `sample-download-client` with `source: "local"` and `load_status: "available"`.
- `GET http://localhost:8990/api/v1/plugins/sample-indexer/schema` returns standardized JSON Schema + ordered `ui_fields` including secret and conditional hints.
- Opening `http://localhost:8990/plugins` renders a complete dynamic configuration form with masked secret inputs, inline validation errors on invalid input, and a working **"Test Connection"** button on unsaved drafts and saved instances with zero per-plugin frontend code.
- Updating non-secret fields on a saved instance preserves the encrypted secret, and secret values never appear in API responses or `/api/v1/system/logs`.

### Scenario B — Fault Isolation, Rate Limiting & Persisted Circuit Breakers (US3 / SC-002)

1. Trigger consecutive failing/hanging calls against a test plugin instance until `consecutive_failures == 5`.
2. Confirm `GET /api/v1/plugins/instances` reports `health.circuit_state == "open"` with `cooldown_until`, `GET /api/v1/system/health` emits a warning, and parallel healthy plugin invocations remain unaffected (`< 10%` latency overhead).
3. Restart the instance pointing at the same `data_dir` and confirm `circuit_state == "open"` persists across restarts.
4. Call `POST /api/v1/plugins/instances/{instance_id}/reset-circuit` and confirm immediate transition back to `closed`.

### Scenario C — Scoped Multi-Instance Priority & RBAC Boundaries (US4 / FR-009, FR-011)

1. Create two instances of `sample-indexer`: `"High Priority Movies"` (`priority=10`, `media_types=["movies"]`) and `"Shared Global"` (`priority=25`, `media_types=[]`).
2. Verify resolution for `movies` returns `["High Priority Movies", "Shared Global"]`, while resolution for `audiobooks` returns `["Shared Global"]` only.
3. Under RBAC (`HARVESTER_AUTH_RBAC_ENABLED=true`), verify a `movies`-only `curator` can view `"Shared Global"` (read-only, secrets masked) and edit `"High Priority Movies"`, but receives `403 Forbidden` when attempting to edit or delete `"Shared Global"`.

### Scenario D — Startup Resilience Against Broken & Removed Plugins (SC-005)

1. Place a syntactically invalid `.py` file, an incompatible `api_version=2` plugin, and a duplicate `plugin_id` plugin in `<data_dir>/plugins/`, and remove a previously installed plugin whose configured instance exists in storage.
2. Start the server and confirm clean boot (`0` crashes) with actionable diagnostics for all four conditions in `GET /api/v1/system/health` and `status: "missing_plugin"` on the orphaned instance.
