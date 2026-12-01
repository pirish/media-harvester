# Phase 0 Research & Technical Decisions: Plugin Architecture & Registry

**Feature**: `002-plugin-architecture-registry`  
**Date**: 2026-11-30  
**Inputs**: `specs/002-plugin-architecture-registry/spec.md`, `.specify/memory/constitution.md`, `docs/speckit/specs/002-plugin-architecture-and-registry.md`, Feature `001` implementation

---

## R1. Versioned Plugin Contract Hierarchy (`FR-001`, `FR-002`)

- **Decision**: Define `PLUGIN_API_VERSION = 1` and seven strictly typed async base contracts (`BasePlugin` + category subclasses) using Python `ABC` / `typing.Protocol` and Pydantic v2 `BaseModel` under `src/media_harvester/core/plugins/contracts.py`:
  1. `IndexerPlugin` (`media_harvester.plugins.indexers`)
  2. `DownloadClientPlugin` (`media_harvester.plugins.download_clients` — delegation-only, never direct BitTorrent/NNTP transfer)
  3. `MetadataProviderPlugin` (`media_harvester.plugins.metadata`)
  4. `NotificationPlugin` (`media_harvester.plugins.notifications`)
  5. `MediaModulePlugin` (`media_harvester.plugins.media_types`)
  6. `TaskQueueBackendPlugin` (`media_harvester.plugins.task_queues`)
  7. `ApiCompatPlugin` (`media_harvester.plugins.api_compat`, mounted via `001`'s `mount_compat_router`)
- **Rationale**: Sharing one frozen `PluginMetadata` + Pydantic v2 `ConfigSchema` contract across all seven extension points lets built-in integrations (`003`, `004`, `006`–`012`) dogfood the exact public third-party API (Constitution Principle V) while staying `mypy --strict` clean (Principle VII).
- **Alternatives considered**:
  - Untyped dict-based hook registries (`pluggy`): Weak static typing, no automatic JSON Schema UI generation, harder to enforce per-category method signatures.
  - Separate plugin frameworks per category: Duplicates discovery, validation, secret storage, and fault isolation logic across features.

## R2. Startup-Only Unified Discovery & Precedence (`FR-003`, Clarification Q3)

- **Decision**: Discover plugins strictly at startup (restart required to pick up added/updated plugins) from three sources in descending precedence order:
  1. **Built-in** (`source="builtin"`) registered internally
  2. **Installed Python packages** (`source="package"`) discovered via `importlib.metadata.entry_points(group="media_harvester.plugins.<category>")`
  3. **Local drop-in directory** (`source="local"`), enabled by default (`plugins_local_enabled: bool = True`, configurable `plugins_dir` defaulting to `<data_dir>/plugins`), scanning `*.py` modules and package directories via `importlib.util.spec_from_file_location`.
  - Any syntax/import failure, invalid metadata, or mismatched `api_version != PLUGIN_API_VERSION` is isolated into a failed `PluginDescriptor` (`load_status="error" | "incompatible"`), logged with redacted tracebacks, and surfaced in `HealthService`.
  - Duplicate `plugin_id` collisions preserve the higher-precedence plugin, record a `load_status="collision"` diagnostic, and raise a `PLUGIN_ID_COLLISION` health warning identifying both sources.
- **Rationale**: Startup-only loading avoids Python `importlib.reload` memory leaks and stale class-identity bugs, while enabling local drop-in loading by default keeps homelab customization effortless and disableable via config for locked-down deployments.
- **Alternatives considered**:
  - Runtime hot-reload via `importlib.reload`: Unreliable with Pydantic model registries, active async tasks, and cross-module object references.
  - Entry points only (no drop-in directory): Forces homelab users to build and install wheels even for a 40-line personal tracker plugin.

## R3. Declarative JSON Schema, UI Hints, Secret Protection & Draft Connection Testing (`FR-004`–`FR-006`, Clarification Q1)

- **Decision**:
  - Extract a standardized `PluginSchemaResponse` from each plugin's `ConfigSchema` Pydantic v2 model via `model_json_schema()`, parsing `SecretStr` annotations and `Field(json_schema_extra={"x-ui": {...}})` into ordered `UiFieldHint` objects (`key`, `label`, `field_type`, `order`, `required`, `secret`, `placeholder`, `help_text`, `default`, `options`, `visible_when`).
  - Protect each secret field value individually inside persisted `plugin_instances.settings_json` using Feature `001`'s `SecretCipher` (`enc:v1:...` via Fernet when `HARVESTER_SECRET_KEY` is configured, `plain:...` otherwise with a dev-mode health warning) and register active plaintext secrets in `SecretRegistry` for redaction across logs/health/errors. Startup checks readability of encrypted plugin secrets (`EncryptionKeyError` fail-fast).
  - Readbacks always mask secret fields as `"********"` (with `secret_fields_set` list); updates preserve existing secrets when a secret field is omitted, `null`, `""`, or `"********"`.
  - **Draft & Saved Connection Testing (Q1)**: Support both `POST /api/v1/plugins/{plugin_id}/test` (accepting `{settings, instance_id?: str}`, merging stored secrets for unchanged masked fields from `instance_id` without persisting changes) and `POST /api/v1/plugins/instances/{instance_id}/test` (testing a persisted instance directly).
- **Rationale**: Zero per-plugin frontend code is required to render polished forms with conditional fields and masked secrets, while draft testing mirrors `*arr` usability without persisting unverified credentials.
- **Alternatives considered**:
  - Custom hand-written JSON Schema blobs separate from Pydantic models: Risks drift between validation rules and UI forms.
  - Encrypting the entire `settings_json` blob as one ciphertext: Makes non-secret field inspection/debugging and partial secret merging harder without decrypting everything.

## R4. Persisted Fault-Isolation Guard & Shared Outbound HTTP Client (`FR-007`, `FR-008`, Clarification Q2)

- **Decision**:
  - Persist per-instance fault-isolation state in a dedicated `plugin_health_states` relational table (Alembic revision `0002_plugin_registry`) shared across restarts and split `web`/`worker` processes.
  - Implement `PluginExecutionGuard` wrapping every plugin invocation with:
    1. Circuit breaker (`closed` → `open` → `half_open`): trips after `circuit_failure_threshold` (default `5`) consecutive failures with exponential backoff `min(base * 2^(failures - threshold), max_cooldown)` (default `30s` base, `900s` max), exposing `POST /api/v1/plugins/instances/{instance_id}/reset-circuit` for manual recovery.
    2. Rate limiter: token bucket per instance plus persisted `rate_limited_until` honoring external HTTP `429` / `Retry-After` headers (numeric seconds or HTTP-date) without affecting unrelated instances.
    3. Execution timeout: `asyncio.wait_for(..., timeout=policy.timeout_seconds)` (default `30s`), canceling hanging coroutines cleanly and normalizing exceptions into secret-redacted `PluginExecutionError` records.
    4. Observability: publishes `plugin.health.updated` via `EventBus` and feeds `PluginInstancesHealthCheck` into `HealthService` whenever any instance has an `open` circuit or `missing_plugin` status.
  - Provide `PluginContext` with a shared `httpx.AsyncClient` factory (`create_plugin_http_client`) enforcing `plugin_http_proxy_url`, `plugin_http_verify_tls`, `plugin_http_user_agent`, default timeout, custom `AsyncBaseTransport` hook, and an automatic response hook translating HTTP `429` + `Retry-After` into `PluginRateLimitError`.
- **Rationale**: Persisting circuit and rate-limit cooldown state guarantees split `web`/`worker` processes never hammer an already rate-limited or broken tracker and satisfies `SC-002` (<10% latency impact on healthy parallel plugins).
- **Alternatives considered**:
  - Process-local in-memory circuit breakers only: Loses cooldown state on container restart and causes divergence between `web` and `worker` replicas.

## R5. Priority Ordering, Scoped Instance Resolution & RBAC Matrix (`FR-009`, `FR-011`, Clarifications Q4 & Q5)

- **Decision**:
  - Store `priority` as an integer `1..100` (default `25`, `1` = highest priority), resolving active, non-open-circuit instances matching `media_types == []` (global) OR `media_type in media_types`, ordered by `(priority ASC, display_name ASC)`.
  - Enforce exact RBAC rules (Q5) via `PluginAuthorizationHelper` extending `001`'s `AuthorizationService`:
    - `admin`: full access to plugin catalog, discovery diagnostics, and CRUD/test/reset on all instances (global, multi-domain, or single-domain).
    - `curator`: read-only (`GET`, secrets masked) on global instances (`media_types == []`) and instances covering their permitted media types; full create/update/delete/test/reset-circuit ONLY on instances whose `media_types` is non-empty and a strict subset of `principal.allowed_media_types`; `403 Forbidden` on creating, modifying, testing edits for, or deleting global or multi-domain instances overlapping disallowed media types.
    - `readonly`: read-only (`GET`, secrets masked) on global and permitted-media instances; `403 Forbidden` on all writes, tests, and circuit resets.
- **Rationale**: Matches `*arr` priority expectations (`1..100`, lower = higher) and prevents a single-domain curator from breaking shared global download clients or indexers used by other media types.

## R6. Frontend Dynamic Form Renderer & Plugins Management Workspace (`FR-010`)

- **Decision**: Add a reusable `DynamicPluginForm` component and a `PluginsPage` (`/plugins`) integrated into `ShellLayout` navigation (visible to admins and curators/readonly per RBAC), built strictly with existing React 19 + TypeScript + TanStack Query primitives (zero new heavyweight third-party form-schema npm dependencies required).
- **Rationale**: Keeping the dynamic renderer lightweight, strictly typed, and native to our CSS/SecretField conventions keeps the SPA bundle small, testable in Vitest, and 100% aligned with `UiFieldHint` (`order`, `secret`, `placeholder`, `help_text`, `options`, `visible_when`, per-field backend error mapping, and draft "Test Connection").
- **Alternatives considered**:
  - `@rjsf/core` (react-jsonschema-form): Heavy dependency footprint, awkward custom secret-preservation UX, and boilerplate theme overrides.
