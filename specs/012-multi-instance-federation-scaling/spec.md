# Feature Specification: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling

**Feature Branch**: `012-multi-instance-federation-scaling`
**Created**: 2026-12-02
**Status**: Draft
**Input**: User description: "012 — Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling (from docs/speckit/specs/012-multi-instance-federation-and-scaling.md)"

## Overview

Media Harvester supports running dedicated, isolated instances per media domain (such as separate deployments for Movies, Audiobooks, TV Series, Music, and Books, or multiple instances of the same domain such as standard-definition Movies and 4K Movies). This feature elevates that composable runtime into a full production-scale fleet architecture by delivering:

1. **Shared Declarative Infrastructure Sync** so operators define common download clients, indexers, remote path mappings, and notification targets once across a fleet while keeping per-domain categories, libraries, and local overrides strictly isolated.
2. **Optional Cross-Instance Peer Switcher** in the navigation header so operators can move seamlessly between dedicated instances with non-blocking health indicators and zero single point of failure.
3. **Split Web and Background Worker Horizontal Scaling** so heavy background scans, feed syncs, and media verification never degrade interactive responsiveness—supporting both a zero-broker shared-database worker pool and pluggable external message-broker backends.
4. **Production Health Probes, Operational Metrics & Reference Fleet Topologies** so operators can monitor fleet availability, queue depth, discovery latency, and import throughput in standard container and cluster environments.

## Clarifications

### Session 2026-12-02

- Q: When operational metrics export is enabled on an instance, how should access to the metrics endpoint be protected? → A: Authenticated by default (requiring admin session or API key), with an explicit opt-in configuration flag to allow unauthenticated scraping on trusted internal networks.
- Q: Which external message-broker queue backends should ship built-in alongside the zero-broker shared database queue? → A: Ship a built-in Redis queue backend alongside the zero-broker shared database queue; other brokers (such as RabbitMQ) remain pluggable via the public task-queue plugin contract.
- Q: When a previously synced resource is removed from the shared infrastructure manifest, what should happen by default on the next sync? → A: Disable removed resources by default (`on_missing = "disable"`), preserving history and local records, with explicit manifest options for `detach` or `delete`.
- Q: When a shared declarative manifest references a secret stored in a local file (`file://...`), how should the system restrict which filesystem paths may be read? → A: Restrict `file://` secret references to configurable allowlisted secret directories (defaulting to `/run/secrets` and `<data_dir>/secrets`) and reject path traversal or symlink escapes.
- Q: How should an instance check the health status of configured peer instances for the header switcher badges? → A: Perform server-side background probes against each peer's unauthenticated readiness and liveness endpoints (zero cross-instance credentials required), mapping results to `healthy` (ready), `degraded` (alive but unready), or `unreachable` (timeout/network failure).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Deploy a Dedicated Multi-Instance Fleet with Shared Declarative Config Sync (Priority: P1)

As a scale-out operator, I want to run dedicated Media Harvester instances (one per media domain or multiple specialized instances of the same domain, such as 1080p Movies and 4K Movies) that synchronize shared infrastructure definitions (download clients, indexers, remote path mappings, and notification targets) from a single declarative source while maintaining completely isolated libraries, quality rules, categories, and storage namespaces.

**Why this priority**: Operators running 3–5+ dedicated instances face severe configuration drift and repetitive manual maintenance when every download client credential rotation or new indexer must be re-entered across every instance. Declarative sync with strict per-instance isolation unlocks practical multi-instance fleet operation immediately.

**Independent Test**: Boot a fleet of 3 dedicated single-domain instances (Movies, Audiobooks, TV Series) backed by isolated storage namespaces and pointing to a shared declarative infrastructure manifest containing download clients, indexers, remote path mappings, and notifications. Verify each instance imports the shared resources with its own isolated categories and domain settings, preserves local overrides, and cleanly reconciles credential updates and additions on subsequent sync runs.

**Acceptance Scenarios**:

1. **Given** a shared declarative configuration file or central read-only configuration source defining Download Clients, Indexers, Remote Path Mappings, and Notification Targets marked as shared-managed, **When** each dedicated instance starts or executes a scheduled config sync, **Then** each instance creates or updates those shared definitions while preserving its own per-domain categories, local enable/disable toggles, and domain-specific settings.
2. **Given** an operator rotates a download client credential or adds a new indexer once in the shared configuration source, **When** config sync runs across the fleet, **Then** every participating instance adopts the updated credential or new resource without modifying local library items, quality profiles, naming rules, or per-domain category assignments.
3. **Given** two dedicated instances serving the same media domain with distinct instance identifiers (such as `movies-hd` and `movies-4k`) sharing a single database server using isolated storage namespaces and distinct download client categories, **When** both instances run concurrently, **Then** neither instance collides on database tables, queued downloads, tracked history, or scheduled tasks.
4. **Given** a shared-managed download client or indexer is displayed in an instance's administration UI, **When** an administrator inspects it, **Then** the interface clearly badges it as `"Managed by Shared Sync"`, protects centrally managed connection fields from silent drift, and permits only local per-instance overrides (such as category, enabled state, or priority).
5. **Given** a shared configuration source contains secret placeholders referencing environment variables or mounted secret files, **When** an instance evaluates the manifest, **Then** secrets are resolved strictly at runtime without requiring plaintext credentials in version-controlled configuration files and are never exposed in logs or user-facing responses.

---

### User Story 2 - Seamless Cross-Instance Peer Navigation Switcher (Priority: P2)

As an operator running dedicated per-domain instances across separate hostnames or subpaths, I want an optional peer switcher in the application header with live, non-blocking reachability badges so switching between dedicated instances feels as cohesive as a unified application without coupling their availability.

**Why this priority**: Dedicated per-domain deployments deliver superior isolation and scaling, but bookmarking and switching across 5 separate URLs creates daily friction. A non-blocking peer switcher restores unified-app ergonomics while preserving complete fault isolation.

**Independent Test**: Configure peer instance entries on Instance A (Movies) pointing to Instance B (Audiobooks) and Instance C (TV Series). Verify the header displays local workspaces alongside peer navigation links with domain accents and cached health indicators, and confirm that taking Instance B offline never slows down or interrupts Instance A while updating Instance B's badge to unreachable.

**Acceptance Scenarios**:

1. **Given** peer instances are configured on an instance, **When** an authenticated user views the web interface, **Then** the top workspace navigation shows both local enabled media domains and direct links to configured peer instances with their domain accent colors and current health status indicators (`healthy`, `degraded`, or `unreachable`).
2. **Given** a configured peer instance becomes unreachable or times out, **When** a user browses and triggers actions on the local instance, **Then** local page loads and actions experience zero noticeable delay or errors, and the offline peer displays an `unreachable` indicator based on cached background reachability checks.
3. **Given** no peer instances are configured (standalone single or combined instance), **When** a user views the web interface, **Then** no peer switcher chrome is shown and zero outbound peer probes occur.

---

### User Story 3 - Split Web and Background Worker Horizontal Scaling (Priority: P2)

As a scale-out operator managing large media libraries (tens of thousands of episodes or tracks), I want to run interactive web/API processes and background worker processes independently—using either a zero-broker shared database queue or a pluggable external message broker—so heavy library scans, feed polling, and file verification never slow down interactive responsiveness.

**Why this priority**: Large libraries create periodic bursts of scanning, indexing, and file probing work. Decoupling web serving from horizontally scaled workers eliminates interactive latency spikes while preserving zero-dependency simplicity for smaller installations.

**Independent Test**: Run two multi-process topologies: (a) one web process plus two concurrent worker processes backed by a shared database queue with distributed claim locking, and (b) one web process plus two concurrent worker processes backed by an external message broker queue backend. Enqueue 100 concurrent background tasks from the web process and verify every task executes exactly once with zero duplicate runs while web responsiveness remains fast.

**Acceptance Scenarios**:

1. **Given** an instance is deployed with dedicated web-only and multiple worker-only processes using the shared database queue backend, **When** users or schedules enqueue background tasks (such as library scans or release searches), **Then** web processes enqueue tasks without running background workers, and worker processes claim and execute tasks with distributed exclusivity (zero duplicate execution across concurrent workers).
2. **Given** an instance is configured to use a pluggable external message broker queue backend across web and worker processes, **When** tasks are enqueued, **Then** work dispatches transparently through the external broker while task execution state, progress, and history remain visible in the System Tasks view.
3. **Given** a worker process crashes or loses connectivity mid-task, **When** its task lease expires without a heartbeat renewal, **Then** the orphaned task is automatically recovered back to retryable or failed state rather than remaining stuck indefinitely in a running state.
4. **Given** an operator runs the default all-in-one role without an external broker, **When** the single process starts, **Then** web serving, scheduling, and background task execution operate together cleanly with zero external infrastructure dependencies.

---

### User Story 4 - Production Health Probes, Operational Metrics & Reference Fleet Topologies (Priority: P2)

As an operations engineer or homelab administrator running container orchestration and monitoring dashboards, I want dedicated liveness probes, dependency-aware readiness probes, optional scrapeable operational metrics labeled by instance and media domain, and ready-to-adapt reference deployment templates so I can monitor, alert on, and deploy fleets reliably.

**Why this priority**: Production fleets require standardized health checks for automated restarts and traffic routing, plus quantitative telemetry to detect failing indexers, growing queues, or stalled workers before users notice missing media.

**Independent Test**: Query the liveness, readiness, and metrics endpoints on a healthy instance; simulate a database or broker outage and verify the readiness probe transitions to an unready status while liveness confirms the process is alive; inspect exported metrics to confirm instance and media-domain labels plus indexer, download queue, import, worker, and plugin health telemetry.

**Acceptance Scenarios**:

1. **Given** an instance is running normally, **When** an orchestrator probes liveness and readiness endpoints, **Then** both report healthy status; **When** a critical backing dependency (database or configured external task broker) becomes unreachable, **Then** readiness immediately reports unavailable while liveness reflects process vitality.
2. **Given** metrics export is enabled in configuration, **When** a monitoring scraper requests the metrics endpoint, **Then** it receives standardized counters, histograms, and gauges labeled by `instance_id` and `media_type` covering indexer query latency and errors, active download queue depth by client and status, media import counts and durations, background worker queue depth, and plugin circuit-breaker states—without leaking secrets or sensitive credentials.
3. **Given** an operator wants to deploy any of the supported topologies (single-media dedicated, 5-instance dedicated fleet with shared sync and reverse proxy, split web/worker with external broker, or combined homelab), **When** they consult the shipped reference deployment templates, **Then** each topology is documented with valid, ready-to-customize configuration examples.

---

### Edge Cases

- **Local UI Edit vs. Shared Config Conflict**: When a resource is managed by shared sync, operators MUST NOT lose local per-domain categories, priority, or enable toggles on reconciliation, and centrally managed connection settings MUST clearly indicate shared ownership so edits are not silently overwritten without warning.
- **Removed Resource in Shared Manifest**: When a previously synced resource is removed from the shared manifest, the system MUST handle removal safely according to an explicit pruning policy (defaulting to disabling or detaching rather than silently destroying active download tracking or history unless explicit prune mode is enabled).
- **Unreachable or Malformed Shared Config Source**: If a remote shared config source is temporarily unreachable or contains invalid syntax/missing secret references during a periodic sync, the instance MUST abort that sync atomically, preserve all existing working configurations, record a health warning, and never delete or corrupt live clients/indexers.
- **Duplicate `sync_id` or Disabled Media Type in Shared Manifest**: Duplicate sync identifiers within a manifest MUST be rejected during validation; shared manifest items scoped strictly to media domains that are disabled on a given instance MUST be ignored cleanly by that instance (preserving Constitution Principle III).
- **Peer Switcher Self-Link & Auth Isolation**: If a fleet-wide peer list includes the local instance itself, the switcher MUST recognize and deduplicate the local instance instead of showing a duplicate self-link. Peer health checks MUST NOT require sharing sensitive admin credentials across peer browsers.
- **Mixed Broker / Role Misconfiguration**: Starting a web-only process without any compatible shared database or external broker when background work is expected, or pointing an external-broker backend to an unreachable broker at boot, MUST surface clear startup diagnostics and readiness failures.
- **Secret Redaction in Metrics, Probes & Sync Diagnostics**: Sync error logs, readiness failure reasons, peer status responses, and metrics labels MUST redact all API keys, passwords, tokens, and connection-string credentials.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001 (Process Roles)**: System MUST support boot-time process role selection (`all`, `web`, or `worker`) so operators can run a single combined process by default or separate horizontally scalable web-serving replicas from dedicated background worker replicas.
- **FR-002 (Dual Queue Scaling Backends)**: System MUST support distributed multi-worker task execution using both (a) a zero-external-broker shared database queue with exclusive row-claim locking and lease/heartbeat recovery, and (b) a built-in Redis external message-broker queue backend selectable purely via configuration behind the existing task queue contract (while keeping additional brokers such as RabbitMQ cleanly pluggable via the public task-queue plugin contract), with task status and history remaining visible in the System Tasks view.
- **FR-003 (Storage Namespace Isolation)**: System MUST support per-instance database schema/namespace isolation so multiple dedicated instances—including multiple instances of the same media domain—can safely share a single relational database server with zero table, migration, download, or job collisions.
- **FR-004 (Shared Infrastructure Config Sync Engine)**: System MUST provide a declarative Shared Infrastructure Config Sync mechanism supporting local declarative files (YAML/JSON) and optional read-only HTTP configuration endpoints to reconcile shared Download Clients, Indexers, Remote Path Mappings, and Notification Targets identified by stable `sync_id` keys across a fleet.
- **FR-005 (Secret Reference Resolution in Shared Manifests)**: Shared declarative manifests MUST support runtime secret substitution from environment variables and local secret files (`file://...`), restricting file reads strictly to configurable allowlisted secret directories (defaulting to `/run/secrets` and `<data_dir>/secrets`) and rejecting path traversal or symlink escapes, while aborting sync atomically on unresolved or disallowed secret references.
- **FR-006 (Managed Ownership & Local Override Preservation)**: Resources reconciled by shared sync MUST record their managed origin (`managed_by = "shared_sync"`, `sync_id`), prevent silent clobbering of local per-instance overrides (categories, local enabled state, priority, domain bindings), display a clear `"Managed by Shared Sync"` indicator in the web interface, and protect centrally managed fields from conflicting local edits.
- **FR-007 (Safe Reconciliation & Drift Diagnostics)**: Shared config sync MUST run on startup and on a configurable periodic schedule (plus manual admin trigger), validate manifests atomically before applying changes, skip resources scoped solely to disabled media domains, surface sync status and last error in System Health Checks, and support explicit configurable handling for entries removed from the manifest (`disable`, `detach`, or `delete`), defaulting to `disable` so removed resources immediately stop executing while preserving history and local records.
- **FR-008 (Optional Cross-Instance Peer Switcher)**: System MUST allow operators to configure optional peer instance definitions (display name, instance ID, enabled media domains, public navigation URL, and optional internal health URL), probe each peer's unauthenticated readiness and liveness endpoints asynchronously from the server on a background cache interval (requiring zero cross-instance credentials and never blocking local requests), and render a cohesive workspace/peer switcher in the web header with domain accents and cached health badges (`healthy`, `degraded`, `unreachable`).
- **FR-009 (Liveness & Readiness Probes)**: System MUST expose lightweight, unauthenticated-friendly liveness and dependency-aware readiness probe endpoints suitable for container and cluster orchestrators; readiness MUST verify database connectivity and (when configured) external task broker reachability, returning an unavailable status when critical dependencies fail.
- **FR-010 (Operational Metrics Export)**: System MUST provide an opt-in scrapeable operational metrics endpoint (disabled by default; when enabled, authenticated by default requiring admin session or API key, with an explicit opt-in configuration flag to allow unauthenticated scraping on trusted internal networks) exporting counters, histograms, and gauges labeled by `instance_id` and `media_type` for: HTTP request telemetry, indexer query latency and error counts (by indexer and protocol), active download queue depth (by client and status), import counts and durations, background task queue depth and failures, plugin circuit-breaker states, and shared config sync status.
- **FR-011 (Reference Multi-Topology Deployment Templates)**: System MUST include ready-to-adapt reference deployment configurations demonstrating all four production topologies: (1) single-media dedicated instance, (2) full 5-instance per-media-type fleet with shared declarative config sync, isolated database schemas, peer switcher, and reverse proxy, (3) high-scale split web/worker fleet with an external task broker, and (4) combined all-in-one homelab setup.
- **FR-012 (Zero-Regression Composable Isolation & RBAC)**: All new fleet, sync, peer, scaling, and metrics features MUST preserve strict disabled-domain isolation (Constitution Principle III), redact all secrets from logs/diagnostics/metrics, and enforce administrator-only authorization for manual sync triggers and sync configuration visibility.

### Key Entities *(include if feature involves data)*

- **Shared Infrastructure Manifest**: Versioned declarative specification listing centrally managed Download Clients, Indexers, Remote Path Mappings, and Notification Targets, each keyed by a unique `sync_id`, optional media-type scope filter, connection settings (with secret references), and manifest-level reconciliation policy.
- **Synced Resource Binding**: Persistence metadata linking a local plugin instance or remote path mapping to its `sync_id`, `managed_by` origin, last synced content hash, sync timestamp, and preserved local override fields.
- **Config Sync Run Record**: Audit summary of each shared config sync execution (source, status, created/updated/unchanged/detached counts, redacted error details, timestamp).
- **Peer Instance Definition & Health Snapshot**: Configured peer node descriptor (`instance_id`, `display_name`, `media_types`, `public_url`, `internal_health_url`) paired with a cached, non-blocking reachability status (`healthy`, `degraded`, `unreachable`), latency, and last checked timestamp.
- **Distributed Task Lease**: Shared-queue or external-broker job execution record tracking `task_run_id`, `worker_id`, lease expiration, heartbeat timestamp, attempt count, and lifecycle state.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001 (Multi-Instance Fleet Isolation & Reconciliation)**: A 3-instance dedicated fleet (Movies, Audiobooks, TV Series) sharing a single relational database server (via isolated namespaces) and one declarative shared infrastructure manifest boots cleanly, reconciles 100% of shared clients/indexers/path-mappings/notifications with zero cross-instance collisions, preserves per-instance categories across subsequent credential/indexer updates, and reconciles manifest changes within one sync cycle.
- **SC-002 (Same-Domain Multi-Instance Coexistence)**: Two dedicated instances of the same media domain (such as `movies-hd` and `movies-4k`) operate concurrently against the same database server and shared download clients with 0% cross-instance download, table, or task collisions.
- **SC-003 (Horizontal Worker Scaling & Exclusivity)**: Deploying a web-only process alongside 2 concurrent worker processes executes 100 concurrently enqueued tasks with 0 duplicate executions and 100% completion across both the shared database queue backend and the external broker queue backend, while keeping web responsiveness under 100 ms at the 95th percentile during active worker load.
- **SC-004 (Worker Crash Lease Recovery)**: Simulating an abrupt worker crash mid-task recovers 100% of orphaned running tasks automatically once the configured lease timeout elapses, allowing healthy workers to retry or finalize them cleanly.
- **SC-005 (Non-Blocking Peer Switcher Fault Isolation)**: Taking one or more configured peer instances completely offline causes 0% errors and less than 5 ms added latency on local instance interactions, while accurately surfacing an `unreachable` badge in the switcher within 5 seconds of a failed background probe.
- **SC-006 (Production Probes & Telemetry Accuracy)**: Readiness probes transition from healthy to unavailable within 2 seconds of a simulated database or broker disconnect, and enabled metrics endpoints export accurate, secret-free counters/gauges/histograms across indexer, queue, import, worker, and plugin health dimensions.
- **SC-007 (Secret & Boundary Compliance)**: 100% of secrets injected via environment or file references in shared manifests remain masked/redacted across API responses, logs, sync reports, health checks, and exported metrics, and disabled media domains retain zero mounted routes, navigation items, migrations, or background jobs.

## Assumptions

- **Existing Core Foundations**: Builds directly on Feature `001` (composable instance runtime, `process_role`, `db_schema`, `TaskQueueBackend` contract, auth/RBAC), Feature `002` (plugin registry, `PluginInstance` secret encryption/masking, circuit breakers), Feature `004` (remote path mappings and download clients), Feature `011` (notification targets), and the existing Kubernetes Helm chart.
- **Reconciliation Removal Default**: When an entry is removed from a shared manifest, the safe default behavior is `"disable"` (disabling the locally synced resource while keeping history and audit logs intact), with optional `"detach"` or `"delete"` modes explicitly selectable in the manifest policy.
- **Peer Health Caching Default**: Server-side peer probes target each peer's unauthenticated readiness/liveness endpoints asynchronously on a default 30-second background cache interval with a strict 2-second per-peer probe timeout (requiring zero cross-instance credentials), mapping ready to `healthy`, alive-but-unready to `degraded`, and timeout/error to `unreachable` so user page loads read strictly from cache and never block on peer network latency.
- **Metrics Access Default**: Operational metrics export is disabled by default (`metrics_enabled = false`) for minimal footprint in small homelabs; when enabled, access requires admin or API-key authentication by default unless the operator explicitly enables unauthenticated scraping for trusted internal networks.
- **Out of Scope**: Active-active multi-region WAN database replication and custom Kubernetes Operator CRDs (standard Kubernetes Helm charts, Deployments, ConfigMaps, and Secrets consume the declarative manifest and health/readiness probes natively).
