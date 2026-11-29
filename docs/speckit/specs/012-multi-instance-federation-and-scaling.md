# Feature Specification: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling

**Feature Branch**: `012-multi-instance-federation-and-scaling`  
**Milestone**: M4 — Production Fleet & Horizontal Scale  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001-core-platform-and-instance-runtime`, `004-download-client-orchestration`, `006-media-movies`, `007-media-audiobooks`

---

## Overview

Elevate Media Harvester's composable single-media-type instance design (`001`) into a full **production-scale multi-instance fleet architecture**. When operators run **dedicated independent instances per media type** (e.g., separate containers/deployments for `movies`, `audiobooks`, `tv`, `music`, and `books`—or multiple instances of the same media type, such as `movies-hd` and `movies-4k`), this feature delivers:
1. **Declarative / Shared Config Sync** for common infrastructure (Download Clients, Indexers, Remote Path Mappings, Notifications) so operators configure qBittorrent/SABnzbd/indexers once while keeping per-media-type categories and domain settings strictly isolated;
2. **Optional Fleet Peer Switcher** in the React SPA header so operators can jump seamlessly across dedicated instances with non-blocking health badges;
3. **Separated Web + Background Worker Horizontal Scaling** supporting both zero-broker **PostgreSQL `SKIP LOCKED`** workers AND an optional **External Broker Task Queue Plugin** (Redis / RabbitMQ) for high-throughput fleets;
4. **Production Observability** (Prometheus metrics, liveness/readiness probes, OpenTelemetry tracing hooks).

---

## User Scenarios & Testing

### User Story 1 — Deploy a Dedicated Multi-Instance Fleet with Shared Declarative Config Sync (Priority: P1)
As a Scale-Out Operator, I want to deploy dedicated Media Harvester instances (one each for `movies`, `audiobooks`, `tv`, `music`, `books`—or multiple instances of the same type like `movies-1080p` + `movies-4k`) sharing a declarative infrastructure definition for qBittorrent, SABnzbd, and Indexers while retaining completely isolated libraries, quality profiles, categories, and databases.

**Independent Test**: Spin up a test fleet of 3 dedicated instances (`movies`, `audiobooks`, `tv`) referencing a shared declarative `shared-infra.yaml` (defining 1 qBittorrent, 1 SABnzbd, 2 indexers, and Remote Path Mappings) plus instance-specific local overrides; verify each instance imports shared clients/indexers with its own isolated category and PostgreSQL schema, and verify updating the shared config cleanly reconciles across instances.

**Acceptance Scenarios**:
1. **Given** a shared declarative configuration file (or HTTP config source) defining Download Clients, Indexers, and Remote Path Mappings with `managed_by="shared_sync"`, **When** each dedicated instance starts or runs its Config Sync job, **Then** each instance upserts the shared definitions while preserving its own per-media-type categories, enabled flags, and local domain settings.
2. **Given** an operator updates the SABnzbd API key or adds a new Torznab indexer once in the shared config, **When** sync runs across the fleet, **Then** all dedicated instances pick up the updated client/indexer safely without touching any local library items, quality profiles, or media-specific overrides.
3. **Given** two dedicated instances of the SAME media type (`instance_id="movies-hd"` with category `movies-hd`, and `instance_id="movies-4k"` with category `movies-4k`), **When** running concurrently against the same qBittorrent/SABnzbd servers and PostgreSQL cluster (separate schemas), **Then** both operate with zero collision on downloads, database tables, or background jobs.

---

### User Story 2 — Seamless Cross-Instance Navigation Switcher (Priority: P2)
As an Operator running dedicated instances per media type (`movies.home.lan`, `audiobooks.home.lan`, `tv.home.lan`, `music.home.lan`, `books.home.lan`), I want each instance's UI header to optionally display a **Peer Instance Switcher** with live health badges so navigating between dedicated instances feels as cohesive as a unified app—without introducing a single point of failure.

**Independent Test**: Configure `peer_instances` on Instance A (`movies`) pointing to Instance B (`audiobooks`) and Instance C (`tv`); verify the UI switcher renders links with distinct media accents + cached health indicators, and verify Instance A remains 100% functional if Instance B goes offline.

**Acceptance Scenarios**:
1. **Given** peer instance URLs configured via env/YAML (`HARVESTER_PEER_INSTANCES`), **When** the user views any instance's UI, **Then** the top workspace bar shows both the local enabled media type(s) and direct switcher links to configured peer instances with lightweight reachability/health dots.
2. **Given** peer Instance B (`audiobooks`) is down or restarting, **When** the user operates Instance A (`movies`), **Then** Instance A experiences zero latency degradation or errors (peer status checks are cached and non-blocking) and shows Instance B as `unreachable` in the switcher.

---

### User Story 3 — Split Web + Worker Scaling (PostgreSQL `SKIP LOCKED` & External Broker Support) (Priority: P2)
As a Scale-Out Operator with a massive library (50k+ episodes or 100k+ tracks), I want to run **Web/API** and **Worker** roles as separate processes—either using PostgreSQL `SKIP LOCKED` with zero extra infrastructure OR plugging in an external Redis/RabbitMQ broker—so heavy library scans, RSS syncs, and media file probing never slow down the web UI or API.

**Independent Test**: Run two integration test scenarios: (a) `role=web` + 2× `role=worker` backed by PostgreSQL `SKIP LOCKED`, and (b) `role=web` + 2× `role=worker` backed by the built-in Redis `TaskQueueBackendPlugin`; enqueue 100 jobs and verify zero duplicate executions and low Web API latency.

**Acceptance Scenarios**:
1. **Given** `HARVESTER_PROCESS_ROLE=web` and `HARVESTER_PROCESS_ROLE=worker` running against PostgreSQL (`task_queue_backend=database`), **When** a user triggers a Library Scan or Search from the web UI, **Then** `web` enqueues the job record and `worker` claims and executes it with distributed lock safety (zero duplicate execution across 2+ workers).
2. **Given** `HARVESTER_TASK_QUEUE_BACKEND=redis` (or `rabbitmq` plugin) configured across `web` and `worker` replicas, **When** jobs are enqueued, **Then** they dispatch through the external broker transparently using the exact same `TaskQueueBackend` contract from `001`, with job status still visible in the System Tasks UI.
3. **Given** `HARVESTER_PROCESS_ROLE=all` (default), **When** running a lightweight standalone instance, **Then** web + scheduler + worker run together inside a single process with zero external broker required.

---

### User Story 4 — Production Health Probes & Prometheus Metrics (Priority: P2)
As an SRE / Homelab Operator running Docker/Kubernetes + Grafana, I want `/healthz` (liveness), `/readyz` (readiness), and `/metrics` (Prometheus) endpoints per instance so I can monitor indexer errors, queue depth, import rates, and per-media-type library stats cleanly.

**Independent Test**: Query `/healthz`, `/readyz`, and `/metrics` on a running instance; simulate DB or broker disconnect to confirm `/readyz` returns `503 Service Unavailable`; verify Prometheus metrics expose `instance_id`, `media_type`, indexer latency, active downloads, and import counts.

**Acceptance Scenarios**:
1. **Given** metrics are enabled (`HARVESTER_METRICS_ENABLED=true`), **When** Prometheus scrapes `/metrics`, **Then** counters/histograms/gauges are exported for: indexer query duration & error counts (labeled by `indexer`, `protocol`, `media_type`), active queue depth (by `client`, `status`), import count & duration, worker queue depth, and plugin circuit-breaker state.

---

## Edge Cases

- **Config Sync Conflict (Local UI Edit vs. Shared Config)**: Shared-synced resources are badged `"Managed by Shared Sync"` in the UI—locking synced connection fields while still allowing local per-media-type category/priority/enable overrides—preventing silent overwrites on next sync.
- **Secret Injection in Shared Config**: Shared YAML supports `${ENV_VAR}` and `file:///run/secrets/...` references so operators never commit plaintext API keys or passwords into GitOps repos.
- **PostgreSQL Schema Isolation**: Supports `HARVESTER_DB_SCHEMA=harvester_movies` so all 5 dedicated instances can safely share one PostgreSQL database without table-name collisions.
- **Worker crash mid-job**: Lease/heartbeat timeout on claimed jobs automatically recovers orphaned `running` jobs back to `failed` or `retry` state after configurable lease expiration.

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST support `HARVESTER_PROCESS_ROLE` (`all` | `web` | `worker`) so operators can run all-in-one processes for simple setups or split stateless Web replicas + dedicated Worker replicas.
- **FR-002**: System MUST support both **PostgreSQL `SKIP LOCKED`** (`database` backend) AND a built-in external broker **`TaskQueueBackendPlugin`** (Redis via Taskiq/async Redis, plus RabbitMQ adapter option) selectable strictly via configuration.
- **FR-003**: System MUST support PostgreSQL schema-level isolation (`HARVESTER_DB_SCHEMA`) so multiple dedicated instances (e.g., `movies`, `audiobooks`, `tv`, `music`, `books`, or `movies-hd` + `movies-4k`) can share one PostgreSQL server cleanly.
- **FR-004**: System MUST provide a **Shared Infrastructure Config Sync** engine supporting declarative YAML/JSON files (with `${ENV}` / secret-file substitution) or a central read-only config endpoint to synchronize shared Download Clients, Indexers, Remote Path Mappings, and Notifications across dedicated instances without overwriting local per-media-type settings/categories.
- **FR-005**: System MUST support optional **Peer Instance Discovery / UI Switcher** (`peer_instances` configuration) rendering cross-instance navigation links and cached, non-blocking health badges in the React web shell.
- **FR-006**: System MUST expose `/healthz` (process liveness), `/readyz` (DB + broker + critical dependency readiness), and optional `/metrics` (Prometheus exposition format) labeled by `instance_id` and `media_type`.
- **FR-007**: System MUST ship reference deployment templates:
  1. Single-media dedicated Docker Compose example (e.g., Audiobooks-only or Movies-only);
  2. Full 5-instance dedicated-per-media-type Docker Compose fleet with shared config sync + PostgreSQL schemas + reverse proxy (Traefik/Caddy/Nginx) example;
  3. High-scale split `web`/`worker` + Redis broker Docker Compose example;
  4. Combined all-in-one homelab Docker Compose example.

### Key Entities
- **SharedInfraManifest**: Versioned declarative schema for shared `download_clients`, `indexers`, `remote_path_mappings`, and `notifications` with `sync_id` keys and secret references.
- **PeerInstanceConfig**: Configured peer node metadata (`instance_id`, `display_name`, `media_types`, `public_url`, `internal_health_url`).
- **DistributedJobLease**: DB-backed or broker-backed job claim record (`job_id`, `worker_id`, `leased_until`, `heartbeat_at`, `status`).

---

## Success Criteria

- **SC-001**: Automated multi-container integration test boots 3 dedicated single-media instances (`movies`, `audiobooks`, `tv`) sharing one PostgreSQL server (separate schemas) and one `shared-infra.yaml`, proving zero cross-instance collisions and clean config reconciliation on change.
- **SC-002**: Running `role=web` + 2× `role=worker` executes 100 queued jobs with zero duplicate execution on BOTH PostgreSQL `SKIP LOCKED` and the Redis broker plugin while preserving Web API p95 latency under 100ms.
- **SC-003**: Peer switcher handles offline peer instances with zero UI blocking and accurate degraded badge display within 5 seconds.

---

## Out of Scope
- Active-active multi-region WAN replication.
- Custom Kubernetes Operator (standard Helm charts / Deployments / ConfigMaps consume the declarative config and `/healthz` + `/readyz` probes cleanly).

---

## Technical Plan Hints (For `/speckit.plan`)

- **Queue Backends**: Implement `PostgresSkipLockedQueue` (zero external broker) and `RedisTaskQueuePlugin` (using `taskiq-redis` or `redis.asyncio` streams/lists) behind `001`'s `TaskQueueBackend` contract, plus optional `RabbitMQTaskQueuePlugin` (`aio-pika`).
- **Metrics**: `prometheus-client` exposing `/metrics` gated behind config flag or separate admin port.
- **Schema Isolation**: Configure SQLAlchemy `execution_options(schema_translate_map={None: db_schema})` and Alembic `version_table_schema=db_schema` so all models and migrations seamlessly target the configured instance schema.
