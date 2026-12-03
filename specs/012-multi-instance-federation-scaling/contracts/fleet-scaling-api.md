# API & Interface Contracts: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling (`012`)

**Feature**: `012-multi-instance-federation-scaling`
**Base REST Prefix**: `/api/v1/fleet/*` (authenticated), plus root probes `/healthz`, `/readyz`, and optional `/metrics`

---

## 1. Root Production Probes & Operational Metrics

### `GET /healthz` (Unauthenticated Liveness Probe)
- **Auth**: None (always accessible for container/Kubernetes liveness probes; never intercepted by SPA fallback).
- **Response `200 OK`**:
```json
{
  "status": "ok",
  "instance_id": "movies-4k",
  "process_role": "web",
  "version": "0.1.0"
}
```

### `GET /readyz` (Unauthenticated Dependency-Aware Readiness Probe)
- **Auth**: None (always accessible for container/Kubernetes readiness probes).
- **Behavior**: Verifies database connectivity (`db.ping()`) and configured `TaskQueueBackend.health_check()` (including Redis `PING` when `task_queue_backend=redis`). Returns within 2 seconds.
- **Response `200 OK`** (all critical dependencies ready) or **`503 Service Unavailable`** (any dependency degraded/unreachable):
```json
{
  "status": "ready",
  "instance_id": "movies-4k",
  "process_role": "web",
  "checks": {
    "database": { "ok": true, "detail": "Database (postgresql) reachable." },
    "task_queue": { "ok": true, "detail": "Redis task queue backend ready." }
  }
}
```

### `GET /metrics` (Opt-In Prometheus Exposition Endpoint — `Q1`)
- **Enablement**: Returns `404 Not Found` when `metrics_enabled = false` (default).
- **Auth (`Q1`)**:
  - When `metrics_enabled = true` and `metrics_public = false` (default): requires authenticated `admin` session or valid `X-Api-Key` (`401`/`403` otherwise).
  - When `metrics_enabled = true` and `metrics_public = true`: allows unauthenticated scraping for trusted internal networks.
- **Content-Type**: `text/plain; version=0.0.4; charset=utf-8`
- **Exported Metric Families** (all labeled with `instance_id` and, where applicable, `media_type`):
  - `harvester_http_requests_total{instance_id,method,path_template,status_code}`
  - `harvester_http_request_duration_seconds{instance_id,method,path_template}`
  - `harvester_indexer_queries_total{instance_id,media_type,indexer,protocol,outcome}`
  - `harvester_indexer_query_duration_seconds{instance_id,media_type,indexer,protocol}`
  - `harvester_download_queue_depth{instance_id,media_type,status}`
  - `harvester_imports_total{instance_id,media_type,event_type}`
  - `harvester_task_queue_depth{instance_id,media_type,status}`
  - `harvester_task_runs_total{instance_id,media_type,task_key,status}`
  - `harvester_plugin_circuit_state{instance_id,plugin_id,display_name,state}`
  - `harvester_shared_sync_status{instance_id,status}`
  - `harvester_peer_health{instance_id,peer_instance_id,status}`

---

## 2. Fleet Management & Peer Discovery API (`/api/v1/fleet/*`)

### `GET /api/v1/fleet/peers`
- **Auth**: Any authenticated user (`get_current_principal`).
- **Behavior**: Returns strictly cached, non-blocking peer health snapshots (`PeerHealthSnapshotDTO[]`), excluding the local `instance_id`. Returns `[]` when no peers are configured.
- **Response `200 OK`**:
```json
[
  {
    "instance_id": "audiobooks-prod",
    "display_name": "Audiobooks Harvester",
    "media_types": ["audiobooks"],
    "public_url": "https://audiobooks.home.lan",
    "accent_color": "#7c3aed",
    "status": "healthy",
    "latency_ms": 12,
    "last_checked_at": "2026-12-02T22:50:00Z",
    "detail": "Ready"
  }
]
```

### `GET /api/v1/fleet/sync/status`
- **Auth**: Admin only (`require_admin`).
- **Response `200 OK`**:
```json
{
  "enabled": true,
  "source": "/etc/media-harvester/shared-infra.yaml",
  "interval_seconds": 300,
  "bindings_count": 5,
  "last_run": {
    "run_id": "...",
    "source": "/etc/media-harvester/shared-infra.yaml",
    "trigger": "startup",
    "status": "succeeded",
    "created_count": 5,
    "updated_count": 0,
    "unchanged_count": 0,
    "disabled_count": 0,
    "detached_count": 0,
    "deleted_count": 0,
    "skipped_count": 1,
    "error_message": null,
    "started_at": "2026-12-02T22:50:00Z",
    "finished_at": "2026-12-02T22:50:01Z"
  },
  "bindings": [
    {
      "binding_id": "...",
      "sync_id": "qbit-primary",
      "resource_type": "download_client",
      "target_id": "...",
      "managed_by": "shared_sync",
      "locked_fields": ["settings.base_url", "settings.username", "settings.password"],
      "status": "active",
      "last_synced_at": "2026-12-02T22:50:01Z"
    }
  ]
}
```

### `POST /api/v1/fleet/sync`
- **Auth**: Admin only (`require_admin`).
- **Behavior**: Executes an immediate atomic Shared Infrastructure Config Sync run and returns the resulting `SharedSyncRunDTO`. Returns `400 Bad Request` if `shared_config_source` is not configured, or `200 OK` with `status="failed"` and redacted `error_message` if the manifest source failed validation/fetch (preserving all existing live configs).

### `GET /api/v1/fleet/sync/history`
- **Auth**: Admin only (`require_admin`).
- **Query Params**: `limit: int = 50` (1..200).
- **Response `200 OK`**: `list[SharedSyncRunDTO]` ordered by `started_at DESC`.

---

## 3. Extensions to Existing DTOs & Guards

- **`PluginInstanceDTO` & `NotificationTargetDTO` & `RemotePathMappingDTO`**:
  - Add optional read-only metadata fields:
    - `managed_by: str | None = None` (`"shared_sync"` when managed)
    - `sync_id: str | None = None`
    - `locked_fields: list[str] = []`
- **Managed-Sync Write Protection (`FR-006`)**:
  - `PUT /api/v1/plugins/instances/{id}`, `PUT /api/v1/notifications/targets/{id}`, and `DELETE/PUT` on synced `RemotePathMapping`:
    - When `managed_by == "shared_sync"` and the request attempts to mutate centrally managed `settings` (or `remote_path`/`local_path`/`host` on a synced mapping), returns **`409 Conflict`** with detail `"Resource is managed by Shared Sync; modify connection settings in the shared manifest instead. Local overrides (enabled, priority, tags, media_types, category) remain editable."`
    - Local overrides (`enabled`, `priority`, `tags`, `media_types`, local categories) succeed cleanly (`200 OK`) and are preserved on future sync runs.
- **`GET /api/v1/system/bootstrap`**:
  - Adds `has_peers: bool` (lightweight flag telling `ShellLayout` whether to mount `<PeerSwitcher />` and query `/api/v1/fleet/peers`, ensuring zero extra API calls on standalone instances).

---

## 4. Pluggable Task Queue Contract (`TaskQueueBackendPlugin`)

- Built-in `RedisTaskQueuePlugin` (`plugin_id = "task_queues.redis"`, `backend_name = "redis"`):
  - Registered in `BUILTIN_PLUGINS` and auto-wired into `TaskQueueRegistry` during `create_app()` when `task_queue_backend == "redis"`.
  - Reads `config.task_queue_redis_url` (redacted in all logs and health reports).
  - Supports `startup()`, `shutdown()`, `health_check()`, `register_task()`, `list_tasks()`, `enqueue()`, `schedule_due_tasks()`, `claim()`, `heartbeat()`, `ack()`, `nack()`, `cancel()`, `reap_stale_leases()`, `get_status()`, `list_runs()`, `prune_old_runs()`.
