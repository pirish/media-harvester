# Data Model: Plugin Architecture & Registry

**Feature**: `002-plugin-architecture-registry`  
**Date**: 2026-11-30  
**Persistence**: SQLAlchemy 2.x Async ORM + Alembic revision `0002_plugin_registry` (revises `0001_initial_core`, honoring SQLite WAL & PostgreSQL `db_schema`)

---

## 1. Runtime Configuration Additions (`InstanceConfig`)

New fields appended to `src/media_harvester/core/config.py`:

| Field | Type | Constraints | Default |
|-------|------|-------------|---------|
| `plugins_dir` | `Path \| None` | Optional override; effective path is `<data_dir>/plugins` when `None` | `None` |
| `plugins_local_enabled` | `bool` | Controls loading drop-in plugins from `effective_plugins_dir` | `True` |
| `plugin_default_timeout_seconds` | `float` | `> 0.0` | `30.0` |
| `plugin_circuit_failure_threshold` | `int` | `>= 1` | `5` |
| `plugin_circuit_base_cooldown_seconds` | `int` | `>= 1` | `30` |
| `plugin_circuit_max_cooldown_seconds` | `int` | `>= plugin_circuit_base_cooldown_seconds` | `900` |
| `plugin_http_proxy_url` | `SecretStr \| None` | Optional outbound HTTP/HTTPS/SOCKS proxy URL (redacted) | `None` |
| `plugin_http_verify_tls` | `bool` | Outbound TLS certificate verification | `True` |
| `plugin_http_user_agent` | `str` | Non-empty outbound `User-Agent` header | `"MediaHarvester/0.1.0"` |

---

## 2. In-Memory Discovery Models (Pydantic v2)

### 2.1 `PluginDescriptor`

| Field | Type | Description |
|-------|------|-------------|
| `plugin_id` | `str` | Canonical slug (`^[a-z0-9][a-z0-9._-]{1,63}$`) |
| `name` | `str` | Human-friendly plugin title |
| `version` | `str` | Semantic version string |
| `api_version` | `int` | Target plugin host API version (host supports `1`) |
| `category` | `PluginCategory` | `indexers \| download_clients \| metadata \| notifications \| media_types \| task_queues \| api_compat` |
| `source` | `Literal["builtin", "package", "local"]` | Discovery provenance |
| `source_location` | `str` | Entry-point / module / file path |
| `load_status` | `Literal["available", "incompatible", "error", "collision"]` | Discovery validation outcome |
| `author` | `str` | Plugin author/maintainer |
| `description` | `str` | Summary of integration |
| `capabilities` | `dict[str, Any]` | Structured capability flags (e.g., `supports_rss`, `supports_search`, `supports_categories`) |
| `load_error` | `str \| None` | Redacted error/collision detail when `load_status != "available"` |

### 2.2 `UiFieldHint` & `PluginSchemaDTO`

| Field | Type | Description |
|-------|------|-------------|
| `key` | `str` | Schema property name |
| `label` | `str` | Human-readable label |
| `field_type` | `Literal["string", "integer", "number", "boolean", "enum", "secret", "string_list"]` | Normalized input control kind |
| `order` | `int` | Display sort order ascending |
| `required` | `bool` | Whether value is required on create |
| `secret` | `bool` | Write-only masked input; protected at rest |
| `placeholder` | `str \| None` | Input placeholder hint |
| `help_text` | `str \| None` | Inline operator help text |
| `default` | `Any` | Non-secret default value |
| `options` | `list[str] \| None` | Allowed values when `field_type == "enum"` |
| `visible_when` | `dict[str, Any] \| None` | Conditional visibility rule (`{"field": "<other_key>", "equals": <val>}`) |

### 2.3 `PluginExecutionPolicy`

| Field | Type | Constraints | Default |
|-------|------|-------------|---------|
| `timeout_seconds` | `float \| None` | `> 0.0` (falls back to `plugin_default_timeout_seconds`) | `None` |
| `rate_limit_requests` | `int \| None` | `>= 1` (optional token-bucket max requests per window) | `None` |
| `rate_limit_period_seconds` | `float \| None` | `> 0.0` (token-bucket window duration) | `None` |
| `circuit_failure_threshold` | `int \| None` | `>= 1` | `None` |
| `circuit_base_cooldown_seconds` | `int \| None` | `>= 1` | `None` |
| `circuit_max_cooldown_seconds` | `int \| None` | `>= 1` | `None` |

---

## 3. Persistent Relational Schema (Alembic `0002_plugin_registry`)

### Entity Relationship Diagram

```mermaid
erDiagram
    PLUGIN_INSTANCES {
        string instance_id PK
        string plugin_id
        string category
        string display_name
        boolean enabled
        integer priority
        text media_types_json
        text tags_json
        text settings_json
        text execution_policy_json
        datetime created_at
        datetime updated_at
    }

    PLUGIN_HEALTH_STATES {
        string instance_id PK, FK
        string circuit_state
        integer consecutive_failures
        integer total_invocations
        integer total_failures
        datetime cooldown_until
        datetime rate_limited_until
        datetime last_success_at
        datetime last_failure_at
        text last_error
        integer last_latency_ms
        datetime updated_at
    }

    PLUGIN_INSTANCES ||--o| PLUGIN_HEALTH_STATES : "tracks runtime health"
```

### 3.1 `plugin_instances`

- **Primary Key**: `instance_id` (UUID string)
- **Columns**:
  - `plugin_id`: `String(64)`, not null, indexed
  - `category`: `String(32)`, not null, indexed (`indexers`, `download_clients`, `metadata`, `notifications`, `media_types`, `task_queues`, `api_compat`)
  - `display_name`: `String(128)`, not null
  - `enabled`: `Boolean`, not null, default `True`
  - `priority`: `Integer`, not null, default `25`, `CheckConstraint("priority >= 1 AND priority <= 100")` (`1` highest to `100` lowest; ties broken by `display_name ASC`)
  - `media_types_json`: `Text`, not null, default `"[]"` (`[]` means globally bound across all enabled media types; non-empty JSON list restricts to those media types)
  - `tags_json`: `Text`, not null, default `"[]"`
  - `settings_json`: `Text`, not null, default `"{}"` — JSON mapping of field keys to values; any key marked secret in the plugin schema stores its value wrapped via `SecretCipher.protect(json.dumps(val))` (`enc:v1:...` or `plain:...`)
  - `execution_policy_json`: `Text`, nullable — JSON-encoded `PluginExecutionPolicy` overrides
  - `created_at`, `updated_at`: UTC timezone-aware timestamps
- **Indexes**:
  - `ix_plugin_instances_category_enabled_priority` on `(category, enabled, priority, display_name)`
  - `ix_plugin_instances_plugin_id` on `(plugin_id)`
- **Computed Status**:
  - `"missing_plugin"` when `plugin_id` is not currently `available` in `PluginRegistry`
  - `"disabled"` when `enabled` is `False`
  - `"active"` otherwise

### 3.2 `plugin_health_states`

- **Primary Key & Foreign Key**: `instance_id -> plugin_instances.instance_id` (`ON DELETE CASCADE`)
- **Columns**:
  - `circuit_state`: `String(16)`, not null, default `"closed"` (`closed | open | half_open`)
  - `consecutive_failures`: `Integer`, not null, default `0`
  - `total_invocations`: `Integer`, not null, default `0`
  - `total_failures`: `Integer`, not null, default `0`
  - `cooldown_until`: `DateTime(timezone=True)`, nullable
  - `rate_limited_until`: `DateTime(timezone=True)`, nullable
  - `last_success_at`: `DateTime(timezone=True)`, nullable
  - `last_failure_at`: `DateTime(timezone=True)`, nullable
  - `last_error`: `Text`, nullable (secret-redacted)
  - `last_latency_ms`: `Integer`, nullable
  - `updated_at`: `DateTime(timezone=True)`, not null
- **Indexes**:
  - `ix_plugin_health_states_circuit_state` on `(circuit_state)`

#### Circuit Breaker & Rate-Limit State Transitions

```mermaid
stateDiagram-v2
    [*] --> closed: instance created
    closed --> closed: success (reset failures=0) OR failure (< threshold)
    closed --> open: consecutive_failures >= threshold (set cooldown_until = now + base)
    open --> open: call blocked while now < cooldown_until
    open --> half_open: call arrives with now >= cooldown_until (probe allowed)
    half_open --> closed: probe succeeds (failures=0, clear cooldown_until)
    half_open --> open: probe fails (exponential backoff cooldown capped at max_cooldown)
    open --> closed: operator manual reset-circuit
    half_open --> closed: operator manual reset-circuit
```

- **Rate-Limit Backoff**: Receiving an external rate-limit response (`429` + `Retry-After`) updates `rate_limited_until = now + retry_after` independently of `circuit_state` so transient throttling pauses only that instance without falsely breaking healthy circuits.
