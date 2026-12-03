# Data Model: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling (`012`)

**Feature**: `012-multi-instance-federation-scaling`
**Core Migration**: `0007_fleet_federation_and_sync` (revises `0006_notifications`, compatible with SQLite WAL and PostgreSQL 16+ with `db_schema` isolation)

## 1. Relational Schema (`src/media_harvester/core/db/models.py`)

### `shared_sync_bindings`

Links locally materialized infrastructure resources (`plugin_instances` or `remote_path_mappings`) to their declarative `sync_id` in the shared fleet manifest.

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `binding_id` | `String(36)` | PK (UUID) | Unique binding row ID |
| `sync_id` | `String(128)` | NOT NULL | Stable manifest key |
| `resource_type` | `String(32)` | NOT NULL | `download_client`, `indexer`, `remote_path_mapping`, `notification` |
| `target_id` | `String(36)` | NOT NULL | Local `plugin_instances.instance_id` or `remote_path_mappings.mapping_id` |
| `managed_by` | `String(32)` | NOT NULL, default `"shared_sync"` | Ownership tag surfaced in UI/API |
| `content_hash` | `String(64)` | NOT NULL | SHA-256 of canonical synced spec (for idempotent no-op detection) |
| `locked_fields_json` | `Text` | NOT NULL, default `"[]"` | JSON list of centrally managed field paths locked against local mutation |
| `status` | `String(24)` | NOT NULL, default `"active"` | `active`, `disabled_missing`, `detached` |
| `last_synced_at` | `DateTime(tz)` | NOT NULL | Last successful reconciliation timestamp |
| `created_at` | `DateTime(tz)` | NOT NULL | Creation timestamp |
| `updated_at` | `DateTime(tz)` | NOT NULL | Update timestamp |

**Constraints & Indexes**:
- `UniqueConstraint("resource_type", "sync_id", name="uq_shared_sync_type_key")`
- `Index("ix_shared_sync_target", "resource_type", "target_id")`
- `Index("ix_shared_sync_status", "status")`

**State Transitions (`status`)**:
- `active` -> `active` (manifest unchanged or updated)
- `active` -> `disabled_missing` (entry removed from manifest under `on_missing="disable"`; local `PluginInstance.enabled` set to `False`)
- `active` -> `detached` (entry removed from manifest under `on_missing="detach"`; lock released)
- `disabled_missing` -> `active` (entry re-added to manifest; re-enabled and reconciled)
- `active` / `disabled_missing` -> deleted row (entry removed under `on_missing="delete"`)

---

### `shared_sync_runs`

Immutable audit log of every Shared Infrastructure Config Sync execution (startup, scheduled, or manual admin trigger).

| Column | Type | Constraints | Notes |
| --- | --- | --- | --- |
| `run_id` | `String(36)` | PK (UUID) | Sync run identifier |
| `source` | `String(512)` | NOT NULL | Redacted file path or HTTP URL |
| `trigger` | `String(24)` | NOT NULL | `startup`, `scheduled`, `manual` |
| `status` | `String(24)` | NOT NULL | `succeeded`, `failed`, `skipped` |
| `created_count` | `Integer` | NOT NULL, default `0` | Newly created local resources |
| `updated_count` | `Integer` | NOT NULL, default `0` | Reconciled existing resources |
| `unchanged_count` | `Integer` | NOT NULL, default `0` | Hash-matched no-op resources |
| `disabled_count` | `Integer` | NOT NULL, default `0` | Disabled due to `on_missing="disable"` |
| `detached_count` | `Integer` | NOT NULL, default `0` | Detached due to `on_missing="detach"` |
| `deleted_count` | `Integer` | NOT NULL, default `0` | Deleted due to `on_missing="delete"` |
| `skipped_count` | `Integer` | NOT NULL, default `0` | Skipped because media scope is disabled on this instance |
| `error_message` | `Text` | NULLABLE | Secret-redacted failure diagnostic |
| `started_at` | `DateTime(tz)` | NOT NULL | Start UTC timestamp |
| `finished_at` | `DateTime(tz)` | NULLABLE | Completion UTC timestamp |

**Indexes**:
- `Index("ix_shared_sync_runs_started_at", "started_at")`

---

## 2. Declarative Manifest & Runtime Config Models (`src/media_harvester/core/fleet/models.py`)

### `SharedInfraManifest` (YAML / JSON)
- `version: Literal[1] = 1`
- `on_missing: Literal["disable", "detach", "delete"] = "disable"`
- `download_clients: list[SharedPluginResourceSpec]` (`sync_id`, `plugin_id`, `display_name`, `media_types: list[str]`, `priority: int = 25`, `enabled: bool = True`, `settings: dict[str, Any]`)
- `indexers: list[SharedPluginResourceSpec]` (same structure + `tags: list[str]`)
- `remote_path_mappings: list[SharedRemotePathMappingSpec]` (`sync_id`, `host`, `remote_path`, `local_path`)
- `notifications: list[SharedNotificationResourceSpec]` (`sync_id`, `plugin_id`, `display_name`, `media_types`, `triggers`, `tags`, `path_mappings`, `debounce_seconds`, `enabled`, `settings`)

**Validation Rules**:
- Every `sync_id` must be unique within its resource list (regex `^[a-z0-9][a-z0-9._-]{1,127}$`).
- Secret substitution runs on all string values before Pydantic plugin config validation:
  - `${VAR_NAME}` -> `os.environ["VAR_NAME"]` (fails if missing/empty).
  - `file:///abs/path` -> canonicalized via `Path.resolve()`, must lie strictly inside `config.sync_secret_allowed_dirs` (`Q4`), fails if outside allowlist or unreadable.
- If a manifest resource specifies `media_types`, only domains present in `config.enabled_media_types_tuple` are bound; if none are enabled on this instance, the resource is skipped (`skipped_count += 1`).

### `PeerInstanceConfig` & `PeerHealthSnapshotDTO`
- `PeerInstanceConfig`: `instance_id: str`, `display_name: str`, `media_types: list[MediaType]`, `public_url: str`, `internal_health_url: str | None = None`, `accent_color: str | None = None`
- `PeerHealthStatus = Literal["healthy", "degraded", "unreachable", "unknown"]`
- `PeerHealthSnapshotDTO`: `instance_id`, `display_name`, `media_types`, `public_url`, `accent_color`, `status: PeerHealthStatus`, `latency_ms: int | None`, `last_checked_at: datetime | None`, `detail: str | None`

### `InstanceConfig` Additions (`src/media_harvester/core/config.py`)
- `shared_config_source: str | None = None` (`HARVESTER_SHARED_CONFIG_SOURCE` — local file path or `http(s)://` URL)
- `shared_config_sync_interval_seconds: int = 300`
- `sync_secret_allowed_dirs: list[str]` (default: `["/run/secrets"]`, plus `<data_dir>/secrets` automatically included at runtime)
- `peer_instances: list[PeerInstanceConfig] = []` (`HARVESTER_PEER_INSTANCES` — YAML list or JSON string)
- `peer_health_poll_interval_seconds: float = 30.0`
- `peer_health_timeout_seconds: float = 2.0`
- `task_queue_redis_url: str | None = None` (`HARVESTER_TASK_QUEUE_REDIS_URL`)
- `metrics_enabled: bool = False` (`HARVESTER_METRICS_ENABLED`)
- `metrics_public: bool = False` (`HARVESTER_METRICS_PUBLIC`, default `False` per `Q1`)

---

## 3. Redis Task Queue Key Layout (`src/media_harvester/core/tasks/redis_queue.py`)

All keys are namespaced by `instance_id` (and optional `db_schema`) to allow multiple dedicated instances to share a single Redis server with zero key collisions:

- `mh:{namespace}:ready` — Redis List storing queued `run_id` entries (`LPUSH` on enqueue, `RPOP` on claim)
- `mh:{namespace}:lease:{run_id}` — Redis String key storing `{worker_id}` with TTL = `lease_seconds` (`SET NX EX` on claim; `EXPIRE` on heartbeat; `DEL` on ack/nack/cancel)
- Durable `ScheduledTask` and `TaskRun` records continue living in the relational DB so System Tasks UI, singleton conflict enforcement, retry scheduling, and audit history remain 100% consistent across `database` and `redis` backends.
