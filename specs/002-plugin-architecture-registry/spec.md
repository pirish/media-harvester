# Feature Specification: Plugin Architecture & Registry

**Feature Branch**: `002-plugin-architecture-registry`

**Created**: 2026-11-29

**Status**: Draft

**Input**: User description: "002: Plugin Architecture & Registry (from docs/speckit/specs/002-plugin-architecture-and-registry.md)"

## Clarifications

### Session 2026-11-30

- Q: Should "Test Connection" support testing unsaved draft configurations (such as before saving a new or edited plugin instance), or only already-saved plugin instances? → A: Support testing both unsaved draft configurations (merging stored secrets for unchanged masked fields when editing an existing instance) and saved instances directly.
- Q: Should a plugin instance's circuit-breaker and rate-limit cooldown state be persisted in storage (shared across restarts and split web/worker processes) or kept in memory only? → A: Persist circuit-breaker state (`closed`/`open`/`half_open`), failure counts, and cooldown/rate-limit timestamps in storage so state is shared across split `web`/`worker` processes and survives restarts (with manual operator reset).
- Q: Should local drop-in plugin loading from the configured plugins directory be enabled by default or opt-in, and should plugin discovery happen only at startup or also support runtime reload? → A: Enabled by default (disableable via configuration) with startup-only discovery (restart required after adding or updating plugin packages/files).
- Q: How should numeric `priority` values order multiple configured plugin instances when resolving indexers, download clients, or providers? → A: Lower number = higher priority (`1` highest to `100` lowest, default `25`), with ties broken deterministically by `display_name` ascending.
- Q: Under multi-user RBAC, how should a media-scoped `curator` (for example, permitted for `movies` only) interact with globally bound plugin instances shared across multiple media types? → A: Scoped curators have read-only visibility (secrets masked) into global instances that apply to their permitted media types, can create/edit/delete instances bound exclusively to their permitted media types, and cannot modify or delete global or multi-domain instances (`admin`-only).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Discover & Load Plugins Without Modifying Core Code (Priority: P1)

As a Plugin Developer or Operator, I want to install a third-party plugin package (or place a local plugin module into the configured drop-in plugins directory) and have Media Harvester automatically discover, validate, and expose it in the web interface and service catalog on startup without editing core code.

**Why this priority**: Unified discovery and contract validation are the foundation for every built-in and community integration (indexers, download clients, metadata providers, notifications, task queues, and compatibility shims).

**Independent Test**: Register two sample plugins—one packaged via standard package discovery metadata and one placed in the local drop-in plugins directory—plus a third plugin declaring an incompatible contract version, boot the server, and verify the two compatible plugins appear as `available` with complete metadata and capabilities while the incompatible plugin is skipped cleanly with a System Health warning.

**Acceptance Scenarios**:

1. **Given** an installed package declaring a download client plugin via standard package discovery metadata, **When** the server starts, **Then** the plugin registry discovers it, validates its contract API version and conformance, and marks it `available`.
2. **Given** a valid plugin module placed inside the configured local drop-in plugins directory, **When** the server starts with local plugin loading enabled, **Then** the plugin is discovered, validated, and registered identically to packaged plugins.
3. **Given** a plugin declaring an incompatible contract API version (for example, version `2` when the host supports version `1`), **When** discovery runs, **Then** the host skips loading that plugin, logs a clear compatibility error, records a System Health warning, and continues booting normally.
4. **Given** built-in integrations and third-party plugins in the same category, **When** an operator inspects the plugin catalog, **Then** both appear through the identical descriptor, capability, and configuration contract with clear source provenance (built-in, installed package, or local drop-in).

---

### User Story 2 - Dynamic Settings Forms & Connection Testing in the Web Interface (Priority: P1)

As a Homelab Curator, I want to configure any built-in or third-party plugin directly through the web interface—with clear field labels, help text, masked secret fields, per-field validation, and a "Test Connection" button—without needing custom frontend screens built for each plugin.

**Why this priority**: Declarative form generation and live connection verification fulfill Constitution Principle V and allow community plugins to deliver a polished configuration experience immediately upon installation.

**Independent Test**: Register a sample indexer plugin declaring text, integer, boolean, single-choice list, and secret fields with display hints; fetch its configuration schema, submit invalid values to verify structured per-field errors, save valid settings to verify secret masking and preservation across partial edits, and trigger connection testing to verify timeout-bounded diagnostics.

**Acceptance Scenarios**:

1. **Given** any registered plugin, **When** the web interface requests its configuration schema, **Then** the system returns a standardized declarative field schema enriched with display hints (field ordering, secret masking, placeholders, help text, and conditional visibility rules) and renders a complete settings form automatically.
2. **Given** a user submits a plugin configuration containing invalid field values (such as a negative timeout or malformed URL), **When** the configuration is saved or tested, **Then** the system rejects it with structured per-field validation errors without persisting invalid state.
3. **Given** a user saves a plugin configuration containing secret fields (such as an API key or password), **When** the configuration is read back later, **Then** secret fields are masked and never returned in plain text, and updating non-secret fields preserves existing stored secrets unless explicitly replaced.
4. **Given** an unsaved draft configuration (new or editing an existing instance with unchanged masked secret fields) or a saved plugin instance, **When** the user triggers "Test Connection", **Then** the system merges any existing stored secrets for unchanged masked fields without persisting the draft, executes connectivity verification within a strict timeout, and returns a pass/fail outcome with actionable diagnostic details.

---

### User Story 3 - Fault Isolation, Rate Limiting & Circuit Breaking (Priority: P1)

As a Scale-Out Operator, I want any slow, rate-limited, or crashing plugin to be automatically timed out, throttled, or isolated behind a circuit breaker so it can never stall searches, exhaust background workers, or crash Media Harvester.

**Why this priority**: External trackers, scrapers, and third-party plugins fail unpredictably; strict runtime fault isolation is non-negotiable for reliable unattended automation.

**Independent Test**: Configure a deliberately hanging plugin, an exception-throwing plugin, a rate-limited plugin returning retry-delay signals, and a healthy plugin; execute parallel invocations and verify timeouts cancel hanging calls, unhandled errors are isolated, rate-limit cooldowns are honored, consecutive failures open the circuit breaker with exponential backoff and a System Health warning, and healthy plugins continue operating normally.

**Acceptance Scenarios**:

1. **Given** a plugin execution exceeds its configured timeout, **When** invoked by the host runtime, **Then** the runtime cancels the operation, logs a structured timeout warning, records a failure against that plugin instance, and returns results from healthy sibling plugins uninterrupted.
2. **Given** a plugin instance fails a configurable number of consecutive times (default `5`), **When** that failure threshold is reached, **Then** its circuit breaker transitions from `closed` to `open` with exponential backoff cooldown, suppresses subsequent calls during cooldown, transitions to `half_open` after cooldown to probe recovery, and publishes a System Health warning while open.
3. **Given** a plugin raises an unhandled runtime error (such as malformed external data parsing or unexpected exceptions), **When** invoked, **Then** the host catches, normalizes, and isolates the error without crashing the active request or background worker.
4. **Given** an external service signals rate-limiting (including an explicit retry-after delay), **When** a plugin instance encounters that response, **Then** the per-instance rate limiter pauses outbound calls to that instance until the retry window elapses without penalizing unrelated plugin instances.

---

### User Story 4 - Scoped Multi-Instance Plugin Configuration per Media Type (Priority: P2)

As an Operator running multiple media types (or a dedicated single-media instance), I want to create multiple configured instances of the same plugin type, bind each instance globally or to specific enabled media types, assign priority and tags, and enable or disable instances cleanly.

**Why this priority**: Operators frequently run separate download client instances, multiple indexers sharing the same protocol, or media-specific notification channels, requiring isolated per-media bindings aligned with Constitution Principle IV.

**Independent Test**: Create two configured instances of the same plugin definition (for example, two download client instances or two indexers), bind one strictly to `movies` and the other to `audiobooks`, disable one instance, and verify each media domain resolves only its active bound instances ordered by priority.

**Acceptance Scenarios**:

1. **Given** a registered plugin definition (such as a generic torrent indexer or download client), **When** an administrator creates multiple configured instances ("Tracker A" and "Tracker B"), **Then** each instance persists its own unique identifier, display name, credentials, enabled state, priority, tags, and media-type scope independently.
2. **Given** Instance 1 is bound to `movies` and Instance 2 is bound to `audiobooks`, **When** the `movies` domain queries active instances in that category, **Then** only Instance 1 (plus any globally bound active instances) is returned, ordered by configured priority.
3. **Given** an operator disables a configured plugin instance, **When** searches, polls, or dispatches run, **Then** the disabled instance is skipped immediately without error while retaining its saved settings and secrets for future re-enablement.
4. **Given** a single-media instance where `tv` is disabled, **When** a globally configured or previously configured plugin instance lists `tv` in its media-type bindings, **Then** disabled media types are ignored cleanly and never cause startup or validation errors.

---

### Edge Cases

- **Duplicate plugin identifiers**: When two discovered plugins declare the same `plugin_id`, the host detects the collision during startup, retains the higher-precedence source (built-in over installed package over local drop-in) rather than silently overwriting, logs an explicit conflict error, and surfaces a System Health warning identifying both sources.
- **External rate-limit responses with retry delay**: When an external service returns a rate-limit response with a retry-after interval, the runtime enforces a per-instance backoff window automatically without tripping unrelated plugin instances.
- **Corrupt or syntactically invalid local drop-in plugin**: A syntax error, broken import, or invalid manifest in a local drop-in plugin file is caught during discovery, logged with redacted error details, surfaced as a System Health warning, and never blocks server startup.
- **Uninstalled plugin with existing configured instances**: If an operator uninstalls a third-party plugin whose configured instances remain persisted in storage, the server boots cleanly, marks those instances with status `missing_plugin` in the interface and System Health, skips them during runtime execution, and allows administrators to delete or retain them until the plugin is reinstalled.
- **Disabled local plugin loading**: When local drop-in plugin loading is explicitly disabled by configuration, files placed in the local plugins directory are ignored completely during discovery.
- **Invalid or missing encryption key with secret plugin settings**: If encrypted secret fields exist inside persisted plugin instance settings and the master encryption key is missing or mismatched at startup, the system fails fast with an actionable startup error (consistent with core secret settings).

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST define versioned, strictly typed plugin base contracts covering all core extension categories:
  1. **Indexers** (torrent and usenet release discovery sites)
  2. **Download Clients** (external transfer delegation clients—strictly forbidden from embedding direct BitTorrent or NNTP transfer engines)
  3. **Metadata Providers** (catalog and identifier lookup sources)
  4. **Notifications & Scan Hooks** (messaging webhooks and read-only downstream library scan pings)
  5. **Media Type Modules** (domain modules integrating with the core composable runtime)
  6. **Task Queue Backends** (pluggable background job brokers)
  7. **API Compatibility Shims** (optional post-MVP third-party API compatibility layers mounted outside core routes)
- **FR-002**: Every plugin MUST declare immutable metadata comprising `plugin_id`, display `name`, semantic `version`, contract `api_version`, `category`, `author`, `description`, structured `capabilities` flags, and a declarative configuration schema with optional UI display hints (field ordering, secret masking, placeholders, help text, and conditional visibility).
- **FR-003**: System MUST discover and validate plugins automatically at startup only (requiring a restart after adding or updating plugins) from built-in registrations, installed extension packages (via standard package discovery metadata), and a configurable local drop-in plugins directory (enabled by default and disableable by policy), skipping incompatible or corrupt plugins safely with System Health warnings.
- **FR-004**: System MUST expose a Plugin Registry catalog (listing all discovered plugins, source provenance, contract version, load status, capabilities, and configuration schema) and full Plugin Instance management (create, read, update, delete, enable/disable, and test connection) supporting multiple independent configured instances per plugin definition. Connection testing MUST support both unsaved draft configurations (merging stored secrets for unchanged masked fields when testing edits to an existing instance without persisting changes) and saved instances directly.
- **FR-005**: System MUST validate all plugin instance configurations against the plugin's declared schema on both save and connection-test operations, returning structured per-field error messages and never persisting invalid state.
- **FR-006**: System MUST protect all fields marked as secret in a plugin's configuration schema using the platform's secret encryption-at-rest (when configured) and write-only masked readback, preserving stored secrets when non-secret fields are updated and scrubbing secret values from all logs, health reports, and error responses.
- **FR-007**: System MUST wrap every plugin invocation in a fault-isolation execution guard providing: configurable per-call timeout, per-instance rate limiting (token bucket plus automatic external retry-after handling), per-instance circuit breaker (`closed` → `open` → `half_open`) with configurable failure threshold and exponential backoff cooldown, structured error normalization, and persisted health state tracking (shared across restarts and split `web`/`worker` processes, surfaced in System Health when degraded or open, and supporting manual operator circuit reset).
- **FR-008**: System MUST provide every plugin with a shared, pre-configured outbound network client helper that consistently enforces operator-configured outbound proxy settings, TLS verification preferences, custom user-agent string, and default request timeouts.
- **FR-009**: System MUST allow each configured plugin instance to specify `enabled` state, numeric `priority` (`1` highest to `100` lowest, default `25`), optional `tags`, and `media_types` bindings (empty/all for global binding or an explicit subset of media types), resolving only enabled, healthy (non-open-circuit), scope-matching instances ordered by `priority` ascending with ties broken by `display_name` ascending.
- **FR-010**: System MUST provide a Dynamic Form Renderer in the web interface that renders configuration forms, validation feedback, write-only secret inputs, conditional fields, and a live "Test Connection" action for any registered plugin strictly from its declarative configuration schema and UI hints—requiring zero per-plugin frontend code.
- **FR-011**: System MUST respect platform RBAC permissions from Feature `001`: administrators hold full control over plugin discovery diagnostics and all plugin instances (including global and multi-domain instances); media-scoped `curator` users hold read-only visibility (secrets masked) into global instances serving their permitted media types, MAY create, edit, test, and delete plugin instances bound exclusively to their permitted media types, and MUST be denied (`Forbidden`) from mutating or deleting global or multi-domain instances; and `readonly` users hold read-only visibility (secrets masked) into global and permitted-media instances without mutation rights.
- **FR-012**: System MUST include concise Plugin Developer SDK documentation, a shared Plugin Contract Compliance verification suite, and minimal reference example plugins for both a custom Indexer and a custom Download Client demonstrating discovery, schema rendering, connection testing, and fault isolation.

### Key Entities *(include if feature involves data)*

- **Plugin Descriptor**: Immutable metadata and schema manifest for a discovered plugin (`plugin_id`, `name`, `version`, `api_version`, `category`, `source` in `{builtin, package, local}`, `load_status` in `{available, incompatible, error, collision}`, `author`, `description`, `capabilities`, `config_schema`, `ui_hints`, `load_error`).
- **Plugin Instance Configuration**: Persisted configured instance of a plugin (`instance_id`, `plugin_id`, `category`, `display_name`, `enabled`, `media_types`, `priority` in `1..100` defaulting to `25`, `tags`, `settings` with secret fields protected at rest, `status` in `{active, disabled, missing_plugin}`, timestamps).
- **Plugin Health State**: Persisted fault-isolation, rate-limit cooldown, and circuit-breaker state per configured instance shared across restarts and split `web`/`worker` processes (`instance_id`, `circuit_state` in `{closed, open, half_open}`, `consecutive_failures`, `total_invocations`, `total_failures`, `cooldown_until`, `rate_limited_until`, `last_success_at`, `last_failure_at`, `last_error`, `last_latency_ms`).
- **Plugin Execution Policy**: Configurable guard parameters applied at global default or per-instance level (`timeout_seconds`, `rate_limit_requests`, `rate_limit_period_seconds`, `circuit_failure_threshold`, `circuit_base_cooldown_seconds`, `circuit_max_cooldown_seconds`).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A plugin developer can author a working custom Indexer or Download Client plugin in under 100 lines of code, install it via package discovery or the local drop-in directory, and configure, validate, and connection-test it in the web interface with **zero frontend code changes** in under 5 minutes.
- **SC-002**: A deliberately crashing or hanging plugin instance triggers timeout cancellation and circuit-breaker isolation without failing unrelated plugin calls and causes less than 10% latency degradation on parallel healthy plugin executions.
- **SC-003**: 100% of built-in and reference plugins pass a shared Plugin Contract Compliance verification suite covering metadata validation, schema generation, secret masking/preservation, connection testing, timeout cancellation, and circuit-breaker transitions.
- **SC-004**: 100% of plugin secret fields remain redacted across configuration readbacks, connection-test failures, health warnings, and structured logs (zero plaintext secret leaks).
- **SC-005**: Booting an instance with an incompatible plugin, a syntactically corrupt local drop-in file, a duplicate plugin ID, and an orphaned instance referencing an uninstalled plugin completes startup cleanly with 0 crashes and surfaces actionable diagnostics for all four conditions in System Health.

## Assumptions

- **Trust Model**: Plugins are administrator-installed trusted code modules (installed into the host environment or placed in the admin-controlled local drop-in directory). Runtime fault isolation protects availability against bugs, hangs, and remote outages rather than attempting OS-level sandboxing against malicious code.
- **Default Execution Guard Parameters**: Unless overridden by operator configuration, sensible defaults apply across plugin instances (e.g., 30-second execution timeout, 5 consecutive failures to open a circuit, 30-second base exponential backoff capped at 15 minutes).
- **Precedence on Duplicate Plugin IDs**: When a `plugin_id` collision occurs, built-in plugins take highest precedence, followed by installed packages, followed by local drop-in files, while always recording a visible System Health warning.
- **Manual Circuit Reset**: Operators can manually test or reset an `open` circuit breaker from the plugin management view (e.g., after fixing credentials or remote service outages) rather than waiting for the full exponential backoff window to expire.
- **Dependencies**: Builds directly on Feature `001: Core Platform & Composable Instance Runtime` (configuration, dual relational storage and schema upgrades, secret encryption-at-rest, redacted structured logging, RBAC authorization, System Health engine, real-time status event stream, and modular web shell).
- **Scope Boundaries (Out of Scope for This Feature)**:
  - Online plugin marketplace or automated package installation directly from the web UI (deferred post-v1).
  - Multi-tenant OS/container sandboxing for untrusted third-party code execution.
  - Production implementations of specific built-in indexers (`003`: Torznab/Newznab), download clients (`004`: qBittorrent/SABnzbd), metadata providers (`006`–`010`), notifications/scan hooks (`011`), external task brokers (`012`), or `*arr v3` compatibility shim (post-MVP). This feature establishes the unified contracts, registry, execution guard, dynamic UI renderer, compliance suite, and minimal reference examples.
