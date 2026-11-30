# Data Model: Core Platform & Composable Instance Runtime

**Feature**: `001-core-platform-runtime`  
**Date**: 2026-11-29  
**Persistence**: SQLAlchemy 2.x Async ORM + Alembic (SQLite WAL default; PostgreSQL 16+ with optional per-instance `db_schema` via `schema_translate_map`)

---

## 1. Non-Persisted Runtime Models (Pydantic v2)

### 1.1 `InstanceConfig` (Runtime Configuration)

Loaded via precedence `CLI > Environment (HARVESTER_*) > Config File (YAML/TOML) > Defaults`.

| Field | Type | Constraints / Validation | Default |
|-------|------|--------------------------|---------|
| `instance_id` | `str` | Non-empty slug (`^[a-z0-9][a-z0-9_-]{0,63}$`) | Auto-derived or `default` |
| `instance_name` | `str` | 1–100 chars display label | `"Media Harvester"` |
| `enabled_media_types` | `tuple[MediaType, ...]` | Non-empty deduplicated subset of `{movies, audiobooks, tv, music, books}`; fails fast if empty or invalid | Required (no implicit fallback) |
| `instance_mode` | `Literal["single", "multi"]` | Computed: `"single"` if `len(enabled_media_types) == 1` else `"multi"` | Derived |
| `process_role` | `Literal["all", "web", "worker"]` | Controls whether HTTP server, task worker, or both run | `"all"` |
| `host` | `str` | Valid bind address | `"0.0.0.0"` |
| `port` | `int` | `1 <= port <= 65535` | `8989` |
| `base_url` | `str` | Optional URL prefix (normalized without trailing slash) | `""` |
| `data_dir` | `Path` | Directory for SQLite DB, logs, runtime files | `./data` |
| `database_url` | `SecretStr` | `sqlite+aiosqlite://...` or `postgresql+asyncpg://...` | `sqlite+aiosqlite:///<data_dir>/harvester.db` |
| `db_schema` | `str \| None` | Optional PostgreSQL schema (`^[a-zA-Z_][a-zA-Z0-9_]{0,62}$`); ignored on SQLite | `None` |
| `db_auto_migrate` | `bool` | Whether Alembic upgrades run automatically at startup | `True` |
| `secret_key` | `SecretStr \| None` | Optional key for Fernet encryption-at-rest of secret settings & session signing | `None` |
| `task_queue_backend` | `str` | Registered backend key (`"database"` built-in) | `"database"` |
| `task_lease_seconds` | `int` | `>= 10` | `60` |
| `task_heartbeat_seconds` | `int` | `>= 5` and `< task_lease_seconds` | `15` |
| `task_default_max_attempts` | `int` | `>= 1` | `3` |
| `auth_mode` | `Literal["forms", "basic", "external", "none", "oidc"]` | Active authentication mode | `"forms"` |
| `auth_rbac_enabled` | `bool` | Enables multi-user RBAC & per-media scoping | `False` |
| `auth_external_header` | `str` | Trusted reverse-proxy username header for `external` mode | `"Remote-User"` |
| `auth_external_groups_header` | `str \| None` | Optional reverse-proxy groups header for RBAC mapping | `None` |
| `auth_oidc_issuer_url` | `str \| None` | Required when `auth_mode == "oidc"` | `None` |
| `auth_oidc_client_id` | `str \| None` | Required when `auth_mode == "oidc"` | `None` |
| `auth_oidc_client_secret` | `SecretStr \| None` | Redacted; used for confidential OIDC clients | `None` |
| `auth_oidc_group_claim` | `str` | OIDC claim carrying group names | `"groups"` |
| `auth_oidc_role_mappings` | `dict[str, RoleMappingRule]` | Maps OIDC groups to `(role, allowed_media_types)` | `{}` |
| `auth_oidc_allow_local_admin_fallback` | `bool` | Keeps break-glass local admin login active when OIDC is enabled | `True` |
| `admin_username` | `str \| None` | Optional headless first-run admin bootstrap username | `None` |
| `admin_password` | `SecretStr \| None` | Optional headless first-run admin bootstrap password | `None` |
| `log_format` | `Literal["json", "console"]` | Structured log renderer | `"console"` |
| `log_level` | `Literal["DEBUG", "INFO", "WARNING", "ERROR"]` | Root log level | `"INFO"` |
| `log_max_bytes` | `int` | Rotating log file size cap | `10_485_760` (10 MiB) |
| `log_backup_count` | `int` | Number of rotated log files retained | `5` |
| `task_run_retention_days` | `int` | Retention window for completed `TaskRun` audit rows | `30` |

### 1.2 `MediaModuleDescriptor` (In-Memory Registration Manifest)

| Field | Type | Description |
|-------|------|-------------|
| `media_type` | `Literal["movies", "audiobooks", "tv", "music", "books"]` | Canonical domain key |
| `display_name` | `str` | Human-friendly workspace title (e.g., `"Movies"`, `"Audiobooks"`) |
| `icon` | `str` | Frontend icon token |
| `accent_color` | `str` | Primary hex accent (`#f59e0b`, `#8b5cf6`, `#06b6d4`, `#10b981`, `#ea580c`) |
| `accent_name` | `str` | Semantic theme token (`amber`, `violet`, `cyan`, `emerald`, `terracotta`) |
| `route_prefix` | `str` | Always `/api/v1/{media_type}` |
| `settings_scope` | `str` | Always `media:{media_type}` |
| `workspace_path` | `str` | SPA route prefix (e.g., `/movies`, `/audiobooks`) |

---

## 2. Persistent Relational Schema (SQLAlchemy 2.x Async)

All tables use UTC timezone-aware timestamps (`DateTime(timezone=True)`) and UUIDv4 string primary keys (or natural unique keys where appropriate) for dialect parity between SQLite and PostgreSQL.

### Entity Relationship Overview

```mermaid
erDiagram
    SCOPED_SETTINGS {
        string scope PK
        string key PK
        text value_json
        boolean is_secret
        datetime created_at
        datetime updated_at
    }

    SCHEDULED_TASKS {
        string task_key PK
        string display_name
        string media_type
        integer interval_seconds
        boolean singleton
        boolean enabled
        integer max_attempts
        datetime next_run_at
        datetime last_run_at
        datetime updated_at
    }

    TASK_RUNS {
        string run_id PK
        string task_key FK
        string media_type
        string trigger_source
        integer attempt
        integer max_attempts
        string status
        string worker_id
        datetime available_at
        datetime lease_expires_at
        datetime started_at
        datetime finished_at
        integer duration_ms
        string correlation_id
        text error_message
        datetime created_at
    }

    HEALTH_CHECK_RESULTS {
        string check_key PK
        string source
        string media_type
        string severity
        string code
        text message
        text remediation
        datetime checked_at
    }

    USER_ACCOUNTS {
        string user_id PK
        string username UK
        string auth_source
        string external_subject UK
        string password_hash
        boolean is_active
        datetime created_at
        datetime updated_at
    }

    ROLE_BINDINGS {
        string binding_id PK
        string user_id FK
        string api_key_id FK
        string role
        text allowed_media_types_json
        datetime created_at
    }

    API_KEYS {
        string key_id PK
        string label
        string key_prefix
        string key_hash UK
        boolean is_revoked
        datetime created_at
        datetime last_used_at
        datetime revoked_at
    }

    AUTH_SESSIONS {
        string session_id PK
        string user_id FK
        string token_hash UK
        datetime expires_at
        datetime created_at
        datetime last_seen_at
    }

    SCHEDULED_TASKS ||--o{ TASK_RUNS : "executes as"
    USER_ACCOUNTS ||--o{ ROLE_BINDINGS : "has"
    API_KEYS ||--o{ ROLE_BINDINGS : "scoped by"
    USER_ACCOUNTS ||--o{ AUTH_SESSIONS : "holds"
```

### 2.1 `scoped_settings`

- **Primary Key**: Composite `(scope, key)`
- **Validation Rules**:
  - `scope` MUST equal `"core"` or `"media:{media_type}"` where `media_type` is one of the 5 canonical types.
  - When `is_secret = True`:
    - Stored value is prefixed `enc:v1:<fernet-token>` if `HARVESTER_SECRET_KEY` is configured, else `plain:<json-string>`.
    - API readbacks MUST replace `value` with `null` and set `has_value: true` (never returning the plaintext secret).
    - Sending the masked placeholder or `null` on update preserves the existing secret; sending a non-empty string overwrites it.
  - Rows for disabled media types (`scope = "media:<disabled>"`) are preserved untouched (dormant) and inaccessible via API while that media type is disabled.

### 2.2 `scheduled_tasks`

- **Primary Key**: `task_key` (e.g., `core.health_check`, `core.task_retention_cleanup`, `movies.health_ping`)
- **Fields**:
  - `media_type`: `"core"` or canonical media type.
  - `interval_seconds`: nullable integer (`None` for manual-only tasks, `>= 10` for recurring).
  - `singleton`: boolean (default `True`).
  - `enabled`: boolean (default `True`).
  - `max_attempts`: integer `>= 1` (default `3`).
  - `next_run_at`, `last_run_at`: UTC timestamps.
- **Indexes**: `ix_scheduled_tasks_media_type`, `ix_scheduled_tasks_next_run_at`.

### 2.3 `task_runs`

- **Primary Key**: `run_id` (UUID string)
- **Foreign Key**: `task_key -> scheduled_tasks.task_key` (`ON DELETE CASCADE`)
- **Fields**:
  - `trigger_source`: `Enum("scheduled", "manual", "retry")`
  - `attempt`: integer `>= 1`
  - `max_attempts`: integer `>= 1`
  - `status`: `Enum("queued", "running", "succeeded", "interrupted", "failed", "canceled")`
  - `worker_id`: nullable string identifying claiming process/worker instance
  - `available_at`: UTC timestamp when eligible for claiming
  - `lease_expires_at`: nullable UTC timestamp maintained by worker heartbeat while `status == "running"`
  - `started_at`, `finished_at`: nullable UTC timestamps
  - `duration_ms`: nullable integer `>= 0`
  - `correlation_id`: UUID string propagated into `structlog` contextvars
  - `error_message`: nullable redacted error summary
- **Indexes**:
  - `ix_task_runs_claim` on `(status, available_at, created_at)` — supports fast queue claiming (`FOR UPDATE SKIP LOCKED` on PostgreSQL)
  - `ix_task_runs_task_key_status` on `(task_key, status)` — supports singleton conflict checks
  - `ix_task_runs_lease` on `(status, lease_expires_at)` — supports stale lease reaper scans
  - `ix_task_runs_media_type_created` on `(media_type, created_at DESC)` — supports RBAC-filtered history views

#### State Transitions for `TaskRun`

```mermaid
stateDiagram-v2
    [*] --> queued: enqueue (scheduled / manual / retry)
    queued --> running: worker claims & sets lease_expires_at
    queued --> canceled: operator cancels before claim
    running --> running: heartbeat extends lease_expires_at
    running --> succeeded: task completes without error
    running --> failed: unhandled error OR attempt >= max_attempts on lease expiry
    running --> canceled: cooperative cancellation requested
    running --> interrupted: worker crash / startup orphan / lease expired
    interrupted --> queued: reaper enqueues retry (attempt + 1 <= max_attempts)
    interrupted --> failed: retry limit exhausted (attempt >= max_attempts)
```

### 2.4 `health_check_results`

- **Primary Key**: `check_key` (e.g., `core.data_dir_writable`, `core.database_connectivity`, `core.task_queue_readiness`, `core.auth_security_notice`, `core.oidc_connectivity`)
- **Fields**:
  - `source`: component/module identifier
  - `media_type`: `"core"` or canonical media type
  - `severity`: `Enum("ok", "warning", "error")`
  - `code`: machine-readable diagnostic code (e.g., `STORAGE_UNWRITABLE`, `BROKER_UNREACHABLE`, `AUTH_NONE_WARNING`)
  - `message`: concise operator-facing description (secret-redacted)
  - `remediation`: actionable remediation guidance
  - `checked_at`: UTC timestamp

### 2.5 `user_accounts`

- **Primary Key**: `user_id` (UUID string)
- **Constraints**:
  - `username`: unique, case-insensitive normalized (`^[a-zA-Z0-9._@-]{2,64}$`)
  - `auth_source`: `Enum("local", "oidc", "external")`
  - `external_subject`: nullable unique string (`<issuer>|<sub_claim>` for OIDC users)
  - `password_hash`: nullable Argon2id hash (required when `auth_source == "local"`, `NULL` for OIDC/external)
  - `is_active`: boolean (default `True`)
- **First-Run Setup Invariant**:
  - `setup_required` is `True` if and only if `auth_mode in {"forms", "basic"}` AND zero active `admin` users exist in `user_accounts` joined with `role_bindings`.
  - Creating the initial admin runs inside an exclusive transaction checking that count == 0; once committed, `setup_required` is permanently `False`.

### 2.6 `role_bindings`

- **Primary Key**: `binding_id` (UUID string)
- **Foreign Keys**: `user_id -> user_accounts.user_id` (nullable, `ON DELETE CASCADE`), `api_key_id -> api_keys.key_id` (nullable, `ON DELETE CASCADE`)
- **Check Constraint**: Exactly one of `user_id` or `api_key_id` MUST be non-null.
- **Fields**:
  - `role`: `Enum("admin", "curator", "readonly")`
  - `allowed_media_types_json`: JSON array of canonical media types (nullable; `NULL` for `admin` implies all enabled domains; non-null list required for `curator` and `readonly` scoping).

### 2.7 `api_keys`

- **Primary Key**: `key_id` (UUID string)
- **Fields**:
  - `label`: display label (e.g., `"Default System Key"`, `"Prowlarr Integration"`)
  - `key_prefix`: first 8 characters of raw key for UI identification (e.g., `mh_live_a1b2`)
  - `key_hash`: unique SHA-256 hex digest of raw key (raw secret is returned ONCE on creation/rotation and never stored in plain text)
  - `is_revoked`: boolean (default `False`)
  - `created_at`, `last_used_at`, `revoked_at`: UTC timestamps

### 2.8 `auth_sessions`

- **Primary Key**: `session_id` (UUID string)
- **Foreign Key**: `user_id -> user_accounts.user_id` (`ON DELETE CASCADE`)
- **Fields**:
  - `token_hash`: unique SHA-256 digest of the opaque session cookie token
  - `expires_at`, `created_at`, `last_seen_at`: UTC timestamps

---

## 3. PostgreSQL Schema Isolation & Dormant Media Preservation

- **PostgreSQL `db_schema`**: When configured (e.g., `db_schema = "movies_prod"`), startup executes `CREATE SCHEMA IF NOT EXISTS "movies_prod"` (validated against strict identifier regex) and attaches `schema_translate_map={None: "movies_prod"}` to the async engine and Alembic context (`version_table_schema="movies_prod"`). Two instances sharing the same PostgreSQL database with different `db_schema` values have completely isolated tables and `alembic_version` rows.
- **Dormant Media Data Preservation (FR-004 / Clarification Q5)**: Disabling a media type removes it from `enabled_media_types` without running `DROP TABLE` or deleting `scoped_settings` rows for `scope = "media:<disabled>"`. Existing data remains untouched and unreachable until the operator re-enables that media type.
