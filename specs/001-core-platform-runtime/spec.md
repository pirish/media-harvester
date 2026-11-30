# Feature Specification: Core Platform & Composable Instance Runtime

**Feature Branch**: `001-core-platform-runtime`

**Created**: 2026-11-28

**Status**: Draft

**Input**: User description: "001: Core Platform & Instance Runtime (from docs/speckit/specs/001-core-platform-and-instance-runtime.md)"

## Clarifications

### Session 2026-11-28

- Q: What should the default authentication mode and first-run administrator setup flow be on a brand-new installation when no authentication settings are configured? → A: Default to `forms` authentication; support headless admin bootstrap via config/env, and show a one-time first-run web setup screen only when no admin account exists yet.
- Q: When multi-user role-based access control is enabled, what should a `curator` user scoped to specific media types (such as `movies`) be allowed to modify? → A: Curators can manage library items, searches, queues, and settings within their allowed `media:{media_type}` scopes, while `core` system settings, users, and API keys remain `admin`-only.
- Q: How should the system handle background tasks that were still running when a server or worker process crashes or restarts unexpectedly? → A: Track active runs with a lease timeout/heartbeat; on startup or lease expiry, mark orphaned runs as `interrupted`, release their singleton locks automatically, and re-enqueue them up to a configurable retry limit (default 3 attempts) before marking them permanently `failed`.
- Q: When external OIDC/OAuth2 single sign-on is enabled, how should local administrator login and API keys behave? → A: Keep rotatable API keys always active and allow a configurable local break-glass `admin` login fallback (enabled by default, disableable by policy) so operators are never locked out if the OIDC provider is unreachable.
- Q: If an operator later disables a previously enabled media type on an existing instance (for example, changing `movies,audiobooks` to `audiobooks`), what should happen to the disabled media type's stored data and settings? → A: Preserve all stored data and `media:{media_type}` settings dormant and inaccessible (no endpoints, UI, jobs, or migrations run), seamlessly restoring access if the media type is re-enabled later.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Boot as a Single Dedicated Media-Type Instance (Priority: P1)

As a Homelab Curator or Scale-Out Operator, I want to start Media Harvester configured for a single media type (such as Movies or Audiobooks) so that the instance runs with minimal overhead, exposes only that media type's interface, service endpoints, settings, and scheduled tasks, and cannot interfere with other media domains.

**Why this priority**: Single-media dedicated execution is the foundational unit of the composable architecture. Proving strict isolation for one enabled media type validates the module boundary before layering multi-instance fleets or combined homelab workspaces.

**Independent Test**: Start a fresh instance configured with only `audiobooks` enabled against an empty data store, inspect active system status, exposed service endpoints, web interface navigation, settings scopes, and scheduled tasks, and verify that only `audiobooks` and core system capabilities are active.

**Acceptance Scenarios**:

1. **Given** an instance configured with only `audiobooks` enabled, **When** the server starts, **Then** the system status endpoint reports `enabled_media_types` containing only `audiobooks` and `instance_mode` as `single`.
2. **Given** an instance running with only `audiobooks` enabled, **When** a client requests a service endpoint belonging to a disabled media type (such as `movies` or `tv`), **Then** the system responds with a Not Found error because disabled media domains are never mounted.
3. **Given** an instance running with only `audiobooks` enabled, **When** a user opens the web interface, **Then** the interface loads directly into the dedicated Audiobooks workspace with Audiobooks branding and visual accent color, showing zero navigation entries or settings panels for disabled media types.
4. **Given** an instance running with only `audiobooks` enabled, **When** an administrator inspects registered background tasks, **Then** only core system tasks and `audiobooks` tasks appear; zero tasks from disabled media types are registered or executed.

---

### User Story 2 - Run Concurrent Dedicated Instances per Media Type (Priority: P1)

As a Scale-Out Operator, I want to run separate Media Harvester instances simultaneously—one dedicated to each media type—so that each media domain can scale, restart, persist data, and maintain settings independently without interfering with other domains.

**Why this priority**: Dedicated per-media-type fleet execution is a primary architectural pillar for operators managing large libraries and independent service lifecycles.

**Independent Test**: Launch two dedicated instances concurrently—Instance A configured for `movies` and Instance B configured for `audiobooks`—using isolated local data directories and also using isolated schemas in a shared external database; modify configuration on Instance A and confirm zero cross-contamination or locking failures on Instance B.

**Acceptance Scenarios**:

1. **Given** Instance A (`movies`, unique instance identifier `movies-prod`) and Instance B (`audiobooks`, unique instance identifier `audiobooks-prod`) with separate listening addresses and isolated storage locations, **When** both boot simultaneously, **Then** both start cleanly with distinct runtime identities, independent persistent state, and zero storage lock contention.
2. **Given** both dedicated instances are running concurrently, **When** an operator updates root folder and download category settings on Instance A, **Then** Instance B's settings remain completely unchanged.
3. **Given** Instance A and Instance B share a single multi-tenant database server with distinct per-instance schema isolation configured, **When** both instances initialize and execute writes concurrently, **Then** each instance reads and writes strictly within its own isolated schema without affecting the other.

---

### User Story 3 - Run a Combined Multi-Media Instance with Isolated Workspaces (Priority: P2)

As a Homelab Curator running on a single modest server, I want to enable multiple (or all five) media types inside one Media Harvester instance while still receiving dedicated, visually distinct workspaces and isolated settings for each media type.

**Why this priority**: Many homelab users prefer managing one lightweight server process rather than five containers, but still expect domain-tailored workspaces and non-colliding settings across media types.

**Independent Test**: Start a single instance configured with `movies` and `audiobooks` enabled, open the web interface to confirm a workspace switcher moves between two visually distinct workspaces loaded on demand, and modify a setting in one workspace to confirm the other workspace's corresponding setting is untouched.

**Acceptance Scenarios**:

1. **Given** an instance configured with both `movies` and `audiobooks` enabled, **When** the server starts, **Then** system status reports `instance_mode` as `multi` and lists both `movies` and `audiobooks` as enabled media types.
2. **Given** an instance running with both `movies` and `audiobooks` enabled, **When** a user opens the web interface, **Then** a top-level media workspace switcher allows switching between the dedicated Movies workspace and the dedicated Audiobooks workspace, each presenting its own domain navigation, settings panel, and distinct visual accent.
3. **Given** both `movies` and `audiobooks` are enabled in one instance, **When** a user updates a scoped setting (such as a root folder or naming preference) under `movies`, **Then** the equivalent setting under `audiobooks` remains independently stored and unchanged.
4. **Given** an instance running with `movies` and `audiobooks` enabled while `tv`, `music`, and `books` are disabled, **When** a user browses the interface or queries service endpoints, **Then** the three disabled media types are completely absent from navigation, loaded workspace views, service endpoints, and scheduled tasks.

---

### User Story 4 - Pragmatic Authentication, Optional Multi-User Access Control & External Sign-In (Priority: P2)

As an Administrator, I want frictionless single-admin authentication modes by default (including rotatable API keys for automation tools) alongside optional multi-user role-based access control and external identity provider sign-on so I can secure anything from a trusted home network to a shared multi-user deployment without re-architecting the platform.

**Why this priority**: Secure access and automation key management are required before exposing any media management endpoints, while keeping default homelab setup effortless.

**Independent Test**: Verify (a) sign-in form authentication and rotatable API key access in default single-admin mode, (b) optional multi-user role-based access where a user scoped to `movies` can manage Movies but is denied access to `audiobooks` and system settings, and (c) external identity provider login mapping group claims to local roles.

**Acceptance Scenarios**:

1. **Given** authentication mode is set to sign-in forms (single-admin default), **When** an unauthenticated request calls a protected system endpoint without a valid API key or session, **Then** the system rejects it as Unauthorized; when the same request includes a valid API key, the system allows it.
2. **Given** an administrator rotates the active API key, **When** a client retries with the previous API key, **Then** the request is rejected as Unauthorized and requests using the newly issued key succeed.
3. **Given** authentication mode is configured for trusted reverse-proxy headers (`external`) or disabled for a trusted local network (`none`), **When** requests arrive matching the configured mode, **Then** access behaves strictly according to the selected mode while still honoring rotatable API keys for automation clients.
4. **Given** multi-user role-based access control is enabled with a `curator` user granted access to `movies` only, **When** that user opens the web interface, **Then** only the `movies` workspace is visible; when that user performs write actions on `movies` or updates `media:movies` settings it succeeds, and when attempting access to `audiobooks`, `core` system settings, user accounts, or API key management it is denied as Forbidden.
5. **Given** a `readonly` user scoped to `movies`, **When** that user reads `movies` resources it succeeds, and when attempting any create, update, or delete operation it is denied as Forbidden.
6. **Given** an external OIDC/OAuth2 identity provider is configured with group-to-role mappings, **When** a user signs in via the external provider, **Then** the system creates or updates the user's session with the mapped local role and media-type permissions; if the OIDC provider is unreachable, rotatable API keys remain operational and (unless explicitly disabled by policy) a local break-glass `admin` account can still authenticate.

---

### User Story 5 - Background Task Scheduling, Pluggable Queueing, System Health & Structured Logs (Priority: P2)

As an Administrator, I want reliable recurring and on-demand background task execution through a pluggable queue system, proactive system health checks with actionable remediation guidance, real-time status updates in the interface, and searchable redacted system logs so I can operate and troubleshoot Media Harvester confidently.

**Why this priority**: Reliable background execution, observability, and diagnostics are essential operational foundations for every downstream media automation workflow (indexers, download clients, and file imports).

**Independent Test**: Trigger a registered background task manually and observe live execution status updates, verify duplicate concurrent triggers of a singleton task are prevented, induce an unwritable data directory condition to verify a health warning/error with remediation advice, and inspect exported logs to confirm all secrets are redacted.

**Acceptance Scenarios**:

1. **Given** a registered background task, **When** an administrator triggers it manually from the System Tasks interface or service endpoint, **Then** the task is queued and executed via the configured task queue backend, records start time, completion time, duration, and outcome, and streams live status updates to connected web sessions.
2. **Given** a singleton background task is already running, **When** a second execution of the same task is triggered before completion, **Then** the system prevents duplicate concurrent execution and informs the caller that the task is already in progress.
3. **Given** a configured data directory or media root folder becomes missing or unwritable, **When** periodic or on-demand health checks run, **Then** the System Health view reports a `warning` or `error` diagnostic entry containing the affected component, error code, and clear remediation guidance.
4. **Given** the system is configured with API keys, database credentials, and external identity provider secrets, **When** an administrator views or downloads system logs or queries system status, **Then** structured log entries include request/task correlation identifiers and all secret values are completely redacted.

---

### Edge Cases

- **Invalid or empty enabled media types**: Starting an instance with an empty list or unrecognized media type name fails fast at startup with a clear validation error listing the five valid media types (`movies`, `audiobooks`, `tv`, `music`, `books`).
- **Schema version mismatch on startup**: When starting against an existing database whose schema version is behind or ahead of the current runtime, the system either applies pending migrations automatically (when auto-migration is enabled) or exits cleanly with actionable upgrade instructions rather than corrupting data.
- **Concurrent write bursts on embedded local storage**: Under concurrent background task execution and web UI activity on a single homelab instance, the local storage backend handles concurrent reads and writes gracefully without surfacing spurious database-locked errors.
- **Unreachable external task broker at startup**: When an operator explicitly configures an external task queue backend that cannot be reached at boot or runtime, the system surfaces a clear readiness and health error rather than silently discarding scheduled jobs.
- **Secret leakage across all surfaces**: Configured API keys, database connection strings containing passwords, external identity provider secrets, and secret-flagged scoped settings never appear in plain text in system status responses, API responses, UI settings readbacks, structured logs, or error traces.
- **Authenticated user with zero permitted enabled media types**: When multi-user RBAC is enabled and a non-admin user has no role binding covering any currently enabled media type on that instance, the web interface displays a clear access-denied/empty-permissions state rather than crashing or exposing unauthorized workspaces.
- **Configuration source conflicts**: When the same configuration key is defined in multiple places (config file, environment variable, and CLI flag), the system deterministically resolves the effective value using `CLI > Environment > Config File > Defaults` and reports configuration errors clearly before binding network ports.
- **Repeated access to first-run setup**: Once an initial administrator account exists (via headless config/environment bootstrap or first-run web setup), any subsequent attempt to invoke the first-run setup flow or endpoint MUST be rejected and never allow overwriting or creating additional admin accounts.
- **Unclean shutdown or crashed worker during a running task**: If a server or worker terminates mid-execution, its task lease expires (or is detected as orphaned at startup); the system marks that attempt `interrupted`, releases any singleton lock, and automatically re-enqueues the task until the configured maximum retry count is exhausted, after which the task transitions to terminal `failed` to prevent infinite crash loops.
- **External OIDC provider outage**: If the configured OIDC/OAuth2 identity provider is unreachable or misconfigured, OIDC sign-in fails with a clear diagnostic message and surfaces a health warning, while rotatable API keys remain active and the configurable local break-glass `admin` login fallback (enabled by default, disableable by policy) remains accessible for recovery.
- **Disabling a previously enabled media type**: Removing a media type from `enabled_media_types` on an existing instance leaves its stored records and `media:{media_type}` settings dormant and inaccessible without deleting or modifying them; re-enabling that media type later seamlessly restores access.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: System MUST accept runtime configuration from command-line flags, environment variables, and a structured configuration file (YAML or TOML) with deterministic precedence (`CLI > Environment > Config File > Defaults`), failing fast at startup on invalid values.
- **FR-002**: System MUST accept `enabled_media_types` as any non-empty subset of `{movies, audiobooks, tv, music, books}`, automatically derive `instance_mode` (`single` when one media type is enabled; `multi` when two or more are enabled), and reject empty or unrecognized values with an actionable startup error.
- **FR-003**: System MUST provide a Media Module registration contract allowing each media domain to register its own service endpoints, domain data schemas, scheduled background tasks, isolated settings namespace, and web workspace metadata (display label, icon, visual accent, and on-demand workspace views)—registering and activating a module strictly if and only if that media type is enabled.
- **FR-004**: System MUST ensure disabled media types mount zero service endpoints, render zero navigation entries or workspace views, apply zero domain data schemas, and register zero background tasks or domain-specific runtime resources. When a previously enabled media type is later disabled on an existing instance, the system MUST preserve its stored records and `media:{media_type}` settings dormant and inaccessible (never deleting or mutating them) so that re-enabling the media type later seamlessly restores access.
- **FR-005**: System MUST persist configuration settings partitioned by explicit `scope` (`core` vs. `media:{media_type}`) so settings belonging to different media types can never collide or overwrite one another, and MUST support marking individual settings as secret (write-only masked readback and optional encryption at rest via a configurable key).
- **FR-006**: System MUST support dual relational persistence modes via versioned schema migrations: a zero-configuration embedded local database mode optimized for concurrent homelab use as the default, and a shared external database server mode supporting per-instance schema isolation for concurrent multi-instance fleets.
- **FR-007**: System MUST provide a built-in background task scheduler and a pluggable task queue backend contract supporting enqueuing, scheduling, claiming, acknowledging, rejecting, canceling, and inspecting tasks—shipping with a zero-dependency database-backed queue by default (capable of both single-process execution and split web/worker execution on shared databases) while allowing operators to configure external broker backends via the same contract.
- **FR-008**: System MUST prevent duplicate concurrent execution of singleton background tasks, track active runs with a lease timeout/heartbeat, and record execution history (task identifier, media type, trigger source, attempt count, status, start time, finish time, duration, and error summary) for every task run. On startup or lease expiry, orphaned running tasks MUST be marked `interrupted`, have their singleton locks released automatically, and be re-enqueued up to a configurable retry limit (default 3 attempts) before being marked permanently `failed`.
- **FR-009**: System MUST provide a System Health Check framework supporting both periodic and on-demand diagnostics (including storage writability, database connectivity, task queue readiness, and configuration validity) that surfaces `ok`, `warning`, and `error` results with component identifiers, diagnostic codes, and actionable remediation guidance.
- **FR-010**: System MUST support pragmatic authentication modes (`none`, `basic`, `forms`, and `external` reverse-proxy header)—defaulting to `forms` on fresh installations—alongside an always-available rotatable API key mechanism for automation clients, built on a pluggable authentication provider contract that also supports optional multi-user RBAC (`admin`, `curator`, `readonly` roles with optional per-media-type scoping) and external OIDC/OAuth2 identity provider login with claim/group-to-role mapping. When OIDC/OAuth2 is enabled, rotatable API keys MUST remain active and a configurable local break-glass `admin` sign-in fallback MUST be supported (enabled by default, disableable by policy). Under RBAC, `admin` holds full access to all enabled domains, `core` settings, user accounts, and API keys; `curator` MAY manage library operations and `media:{media_type}` settings strictly within their allowed media types while `core` settings, user accounts, and API keys remain `admin`-only; and `readonly` holds read-only visibility strictly within their allowed media types. On first boot in `forms` or `basic` mode when no administrator account exists, the system MUST support headless administrator bootstrapping via configuration/environment variables and otherwise present a one-time first-run web setup flow that permanently locks itself immediately upon admin creation.
- **FR-011**: System MUST expose a clean, versioned, machine-readable service interface for all core system operations and enabled media domains, reserve an extension mount hook for optional post-MVP third-party API compatibility shims, and provide a real-time event stream for live status updates (such as task progress and health state changes) to connected web sessions.
- **FR-012**: System MUST serve a modular web application shell that queries runtime bootstrap metadata on load and dynamically mounts only the on-demand workspaces, navigation items, visual theme accents, and settings panels corresponding to enabled media types—further filtered by the authenticated user's permitted media types and role when RBAC is enabled.
- **FR-013**: System MUST emit structured logs (supporting both machine-parseable JSON and human-readable console output) containing request and background-task correlation identifiers, redact all sensitive credentials and secret settings across logs, status outputs, and error responses, and provide an administrator log viewer and log download capability within System settings.
- **FR-014**: System MUST assign and expose a unique instance identity (`instance_id` and human-friendly `instance_name`) on every running instance so multi-instance operators can unambiguously distinguish instances in system status, web headers, logs, and diagnostics.

### Key Entities *(include if feature involves data)*

- **Instance Configuration**: Runtime identity and boot parameters of a Media Harvester server (`instance_id`, `instance_name`, `enabled_media_types`, `instance_mode`, base URL/listening address, storage connection target, optional schema isolation namespace, task queue backend selection, authentication mode, and data directory).
- **Media Module Descriptor**: Declarative registration manifest for a media domain (`media_type`, display label, icon identifier, visual theme accent, route namespace, settings scope, task definitions, and workspace metadata).
- **Scoped Setting**: A namespaced configuration entry (`scope`, `key`, `value`, `is_secret`, `updated_at`) isolated cleanly between `core` and each `media:{media_type}` scope.
- **Scheduled Task**: Definition of a recurring or manually triggerable background job (`task_key`, display name, `media_type` or `core`, recurrence interval, singleton flag, enabled state, next scheduled run).
- **Task Run**: Immutable execution audit record of a single task invocation (`run_id`, `task_key`, `media_type`, trigger source, `attempt`, `max_attempts`, `status`, `lease_expires_at`, `started_at`, `finished_at`, duration, correlation identifier, `error` details).
- **Health Check Result**: Diagnostic observation produced by a health check (`source`, `media_type` or `core`, `severity` in `{ok, warning, error}`, `code`, `message`, remediation guidance, `checked_at`).
- **User Account**: Local or external-identity-linked user profile (`user_id`, username, authentication source, active status, password hash when local, external subject identifier when OIDC-linked, timestamps).
- **Role Binding**: Authorization grant associating a User Account or API Key with a role (`admin`, `curator`, `readonly`) and an optional set of permitted `allowed_media_types`.
- **API Key**: Rotatable automation credential (`key_id`, label, securely hashed/stored secret value, optional role/media-type scope binding, created/last-used/revoked timestamps).

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: A single-media instance configured for one media type boots from cold start to a healthy system status response in under 3 seconds and exposes zero active endpoints, navigation entries, or background tasks from disabled media types.
- **SC-002**: Five concurrent dedicated instances (one per media type) run simultaneously against both isolated local storage and a shared external database with per-instance schema isolation with 0 shared-state interference events and 0 storage lock failures across concurrent read/write operations.
- **SC-003**: A combined multi-media instance enables switching between isolated media workspaces in under 500 milliseconds after initial shell load, displaying distinct visual accents and 100% independent settings per media type.
- **SC-004**: 100% of core service endpoints enforce configured authentication and RBAC authorization rules (zero unauthorized bypasses across `none`, `basic`, `forms`, `external`, API key, and scoped RBAC test cases) and 100% of secret-redaction checks pass with zero plaintext secret occurrences in status responses, API readbacks, logs, or error traces.
- **SC-005**: Schema migrations apply cleanly from empty state and incremental versions on both embedded local storage and shared external database storage, and the pluggable task queue contract passes 100% of compliance checks on both the built-in database-backed backend and a simulated external broker backend.
- **SC-006**: Operators can trigger a background task, observe its live completion state in the web interface, inspect a triggered storage health warning with remediation steps, and download correlated redacted logs end-to-end in under 2 minutes without consulting server files manually.

## Assumptions

- **Initial API Key Generation**: On first boot, the system automatically generates an initial cryptographically secure, rotatable API key so automation clients can be configured immediately after administrator bootstrap.
- **Default Media Type Selection**: Because invalid or empty `enabled_media_types` must fail fast at startup, operators explicitly specify desired media types via configuration, environment variable, or CLI flag (packaging defaults or deployment templates may provide starter values such as all enabled domains or a dedicated single-domain preset).
- **Default Workspace Landing**: In combined multi-media mode (`instance_mode: multi`), opening the root web URL opens the user's last-visited permitted media workspace (falling back to the first enabled permitted media type in configured order) with the workspace switcher visibly accessible.
- **Log & Task History Retention**: Rotating log files and historical `TaskRun` records use bounded, operator-configurable retention limits by default (e.g., capped file size/rotation count and 30-day or count-bounded task history) to prevent unbounded disk growth on homelab hosts.
- **External Reverse Proxy Trust**: When authentication mode is set to `external` or `none`, operators are responsible for restricting direct network access to the Media Harvester port behind a trusted reverse proxy or private LAN; the application documents this clearly in health/security notices.
- **Dependencies**: This is the foundational specification (`001`) with no prior feature dependencies. All subsequent features (`002`–`012`) build upon the contracts established here.
- **Scope Boundaries (Out of Scope for This Feature)**:
  - Third-party plugin discovery, package entry points, drop-in plugin loading, and plugin circuit-breakers (deferred to `002: Plugin Architecture & Registry`).
  - Indexer integrations and release searching (deferred to `003: Indexer Framework`).
  - External download client orchestration (deferred to `004: Download Client Orchestration`).
  - Decision engine, quality profiles, and library file import pipeline (deferred to `005: Decision Engine & Import Pipeline`).
  - Concrete media domain models, metadata lookup, and full domain views for Movies, Audiobooks, TV Series, Music, and Books (deferred to `006`–`010`; this feature provides the registration contract and stub/harness validation for media modules).
  - Notifications and downstream media server scan hooks (deferred to `011: Notifications & Scan Hooks`).
  - Cross-instance declarative shared config synchronization, cross-instance peer switcher, Prometheus metrics export, and concrete production external broker adapters (deferred to `012: Multi-Instance Fleet & Scaling`).
  - Optional `*arr v3` API compatibility shim (post-MVP extension mounted via the reserved hook).
