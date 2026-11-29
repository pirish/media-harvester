# Feature Specification: Plugin Architecture & Registry

**Feature Branch**: `002-plugin-architecture-and-registry`  
**Milestone**: M1 — Platform Foundation & MVP Vertical Slice  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001-core-platform-and-instance-runtime`

---

## Overview

Define and implement Media Harvester's extensible plugin system so that **Indexers (torrent & usenet websites)**, **Download Clients**, **Metadata Providers**, **Notification Targets**, and **Media Type Modules** are first-class plugins adhering to strict, versioned Python contracts. Both built-in integrations and third-party community plugins use the same discovery mechanism, declarative configuration UI schema, connection-testing workflow, and fault-isolated runtime execution layer.

---

## User Scenarios & Testing

### User Story 1 — Discover & Load Plugins Without Modifying Core Code (Priority: P1)
As a Plugin Developer or Operator, I want to install a third-party Python plugin package (or drop a plugin module into the configured plugins directory) and have Media Harvester automatically discover, validate, and expose it in the UI/API on startup.

**Independent Test**: Install a sample test plugin package exposing a mock download client via Python entry points (and another via local plugin directory), boot the server, and verify both appear in `/api/v1/plugins` with valid metadata and capabilities.

**Acceptance Scenarios**:
1. **Given** an installed Python package declaring an entry point in `media_harvester.plugins.download_clients`, **When** the server starts, **Then** the plugin registry discovers it, validates its API version and contract conformance, and marks it `available`.
2. **Given** a plugin file placed in `<data_dir>/plugins/`, **When** the server starts with local plugin loading enabled, **Then** the plugin is discovered and registered identically to packaged plugins.
3. **Given** a plugin targeting an incompatible plugin API version (e.g., `api_version=2` when host supports `1`), **When** discovery runs, **Then** the host skips loading that plugin, logs a clear compatibility error, creates a System Health warning, and continues booting normally.

---

### User Story 2 — Dynamic Settings Forms & Connection Testing in the UI (Priority: P1)
As a Homelab Curator, I want to configure any built-in or third-party plugin through the web UI—with field labels, help text, secret masking, validation, and a "Test" button—without needing custom frontend code for each plugin.

**Independent Test**: Register a mock indexer plugin declaring string, integer, boolean, enum, and secret fields; fetch its schema from `/api/v1/plugins/{plugin_id}/schema`; submit invalid and valid configs; and invoke `/test`.

**Acceptance Scenarios**:
1. **Given** any registered plugin, **When** the UI requests its configuration schema, **Then** the API returns a standardized JSON Schema plus UI display hints (field order, secret/password masking, placeholder, help text, conditional visibility).
2. **Given** a user submits a plugin configuration containing invalid values (e.g., negative timeout or malformed URL), **When** saved or tested, **Then** the server returns structured per-field validation errors without persisting invalid state.
3. **Given** a user configures a plugin with secret fields (e.g., API key, password) and saves it, **When** the config is later read back via API, **Then** secret fields are masked (`********`) and updating non-secret fields preserves the existing stored secret unless explicitly replaced.
4. **Given** a configured plugin instance, **When** the user clicks "Test", **Then** the plugin runs its `test_connection()` method within a strict timeout and returns pass/fail status with actionable diagnostic details.

---

### User Story 3 — Fault Isolation, Rate Limiting & Circuit Breaking (Priority: P1)
As a Scale-Out Operator, I want a failing, slow, or rate-limited third-party plugin to be automatically throttled or tripped by a circuit breaker so it never stalls searches, exhausts worker threads, or crashes the server.

**Independent Test**: Configure a mock indexer plugin that raises unhandled exceptions or hangs beyond timeout; execute consecutive searches; verify timeouts are enforced, the circuit opens after threshold failures, other plugins still return results normally, and a health warning appears.

**Acceptance Scenarios**:
1. **Given** a plugin hangs beyond its configured execution timeout, **When** invoked by the core runtime, **Then** the runtime cancels the call, logs a structured timeout warning, records a failure against the plugin instance, and returns partial results from healthy plugins.
2. **Given** a plugin instance fails `N` consecutive times (configurable threshold, e.g., 5), **When** the threshold is reached, **Then** its circuit breaker transitions to `open` with exponential backoff, suppresses calls during cooldown, and publishes a System Health warning.
3. **Given** a plugin raises an unhandled exception (e.g., `KeyError` or malformed HTML parse error), **When** invoked, **Then** the host catches and isolates the exception without terminating the request or background worker.

---

### User Story 4 — Scoped Plugin Instances per Media Type (Priority: P2)
As an Operator running multiple media types (or a dedicated single-media instance), I want to bind configured plugin instances globally or to specific media types (with per-media-type overrides where appropriate) and disable unused plugins cleanly.

**Independent Test**: Configure two instances of the same plugin type (e.g., two qBittorrent servers or two indexers), bind one to `movies` and another to `tv`, and verify each media domain only queries its bound instances.

**Acceptance Scenarios**:
1. **Given** a registered plugin definition (e.g., `torznab`), **When** an admin creates multiple configured instances (e.g., "Tracker A", "Tracker B"), **Then** each instance has its own ID, credentials, enabled flag, priority, and media-type scope.
2. **Given** an instance of a plugin is disabled by the admin, **When** searches or background polls run, **Then** the disabled instance is skipped immediately without error.

---

## Edge Cases

- **Duplicate plugin IDs**: Two installed packages declare the same `plugin_id`; host detects the collision at startup, keeps the higher-precedence/built-in or flags conflict cleanly in Health Checks without silent overwrite.
- **HTTP 429 / Retry-After from external site**: Plugin runtime recognizes rate-limit responses and honors `Retry-After` headers automatically per plugin instance.
- **Corrupt or syntactically invalid local plugin file**: Syntax error in `<data_dir>/plugins/bad_plugin.py` is caught during discovery, logged with traceback, surfaced in System Health, and does not prevent startup.
- **Plugin removal while configured instances exist**: If a user uninstalls a third-party plugin whose config rows remain in the DB, the server marks those instances `missing_plugin` in the UI/Health instead of crashing during boot.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST define versioned, strictly typed plugin base contracts for core extension points:
  1. `IndexerPlugin` (`media_harvester.plugins.indexers`)
  2. `DownloadClientPlugin` (`media_harvester.plugins.download_clients`)
  3. `MetadataProviderPlugin` (`media_harvester.plugins.metadata`)
  4. `NotificationPlugin` (`media_harvester.plugins.notifications`)
  5. `MediaModulePlugin` (`media_harvester.plugins.media_types`)
  6. `TaskQueueBackendPlugin` (`media_harvester.plugins.task_queues`) & `ApiCompatPlugin` (`media_harvester.plugins.api_compat`, enabling optional post-MVP shims such as `*arr v3` without polluting core `/api/v1/`).
- **FR-002**: Every plugin MUST declare immutable metadata: `plugin_id`, `name`, `version`, `api_version`, `category`, `author`, `description`, `capabilities` (structured capability flags), and a typed `ConfigSchema`.
- **FR-003**: System MUST discover plugins via Python `importlib.metadata.entry_points` AND an optional configurable local plugin directory (`HARVESTER_PLUGINS_DIR`).
- **FR-004**: System MUST provide a Plugin Registry API (`/api/v1/plugins`, `/api/v1/plugins/{plugin_id}/schema`) and Plugin Instance CRUD API supporting multiple configured instances per plugin type.
- **FR-005**: System MUST encrypt or securely mask secret configuration fields in all API reads, exports, and logs, preserving stored secrets on partial updates.
- **FR-006**: System MUST wrap every plugin invocation in an execution guard providing: configurable timeout, per-instance rate limiter (token bucket + `Retry-After`), circuit breaker (`closed` -> `open` -> `half_open`), structured error normalization, and per-instance metrics/health reporting.
- **FR-007**: System MUST provide a shared, pre-configured async HTTP client helper to plugins that enforces outbound proxy settings, TLS verification preferences, custom User-Agent, and request timeouts.
- **FR-008**: System MUST expose a UI Dynamic Form Renderer capable of rendering configuration forms for any plugin strictly from its JSON Schema + UI hints, including "Test Connection" feedback.
- **FR-009**: System MUST include a documented Plugin Developer SDK contract and minimal reference example for both a custom Indexer and a custom Download Client.

### Key Entities
- **PluginDescriptor**: Discovered plugin class metadata, API version, category, capabilities, and JSON Schema.
- **PluginInstanceConfig**: Persisted configured instance of a plugin (`id`, `plugin_id`, `display_name`, `enabled`, `media_types`, `priority`, `settings_json`, `tags`).
- **PluginHealthState**: Runtime execution state (`instance_id`, `circuit_state`, `consecutive_failures`, `cooldown_until`, `last_success_at`, `last_error`).

---

## Success Criteria

- **SC-001**: A developer can author a working mock Indexer or Download Client plugin in under 100 lines of Python, install it via entry points, and configure/test it in the web UI with **zero frontend code changes**.
- **SC-002**: A deliberately crashing or hanging plugin never fails a health check on unrelated plugins or causes a >10% latency degradation on parallel healthy plugin executions.
- **SC-003**: 100% of built-in plugins in subsequent features (`003`, `004`, `006`–`011`) pass a shared Plugin Contract Compliance test suite.

---

## Out of Scope
- Online plugin marketplace / automatic `pip install` from the web UI (can be added post-v1; v1 supports standard Python package install / container layering + local plugin directory).
- Sandboxed multi-tenant untrusted code execution (plugins are admin-installed trusted Python modules with runtime fault isolation).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Contracts**: Define abstract base classes / `typing.Protocol` + Pydantic v2 `BaseModel` for `ConfigSchema` (using `SecretStr` and `Field(json_schema_extra={...})` for UI hints).
- **Discovery**: `importlib.metadata.entry_points(group=...)` + optional `importlib.util` loader for `HARVESTER_PLUGINS_DIR`.
- **HTTP Client**: Shared `httpx.AsyncClient` factory injected into plugin context (`PluginContext`) with retry/rate-limit middleware and optional `curl_cffi` or custom transport hook for plugins needing it.
- **Credential Protection**: Fernet symmetric encryption (from `cryptography`) when `HARVESTER_SECRET_KEY` is configured, with safe fallback warning if unencrypted in dev mode.
