# Phase 0 Research: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling (`012`)

**Feature**: `012-multi-instance-federation-scaling`
**Date**: 2026-12-02

## R1. Shared Infrastructure Config Sync Ownership & Local Override Isolation

- **Decision**: Persist sync ownership in dedicated core tables (`shared_sync_bindings`, `shared_sync_runs`, migration `0007_fleet_federation_and_sync`) referencing `plugin_instances.instance_id` and `remote_path_mappings.mapping_id` by stable manifest `sync_id`. Centrally managed connection fields are locked against UI/API overwrites (returning `409 Conflict` with field details), while local per-instance fields (`enabled`, `priority`, `tags`, `media_types`, and local download/indexer categories) are preserved across reconciliations.
- **Rationale**: Keeping sync binding metadata in its own table avoids intrusive `ALTER TABLE` mutations on SQLite while giving every `PluginInstanceDTO` and `RemotePathMappingDTO` a clean `managed_by` + `sync_id` + `locked_fields` projection. Separating managed connection settings from local per-domain overrides satisfies Constitution Principles III and IV so `movies-hd` and `movies-4k` (or `movies` and `audiobooks`) can share one qBittorrent/SABnzbd definition with distinct categories and enablement states.
- **Alternatives Considered**:
  - Adding `managed_by`/`sync_id` columns directly onto `plugin_instances` and `remote_path_mappings`: works on PostgreSQL but complicates SQLite table-rebuild migrations and splits audit metadata across multiple tables.
  - Full-overwrite GitOps sync (discarding all local fields): violates Constitution Principle IV and breaks per-media-type category isolation when one manifest serves 5 dedicated instances.

## R2. Secret Reference Substitution & Filesystem Sandboxing (`Q4`)

- **Decision**: Support `${ENV_VAR}` and `file:///path/to/secret` substitution inside string leaf values of the parsed YAML/JSON manifest via a dedicated `ManifestSecretResolver`. Restrict `file://` reads strictly to canonical paths inside `config.sync_secret_allowed_dirs` (defaulting to `("/run/secrets", str(config.data_dir / "secrets"))`), resolving symlinks via `Path.resolve()` and rejecting any path outside the allowlist or containing unresolved variables atomically before any DB write occurs. Register all resolved secret values with `get_secret_registry()`.
- **Rationale**: Prevents SSRF/LFI-style host file exfiltration if a remote HTTP manifest is compromised, while supporting standard Docker Compose secrets (`/run/secrets/*`) and Kubernetes Secret volume mounts out of the box. Atomic pre-apply validation guarantees a missing secret or syntax error never corrupts existing working clients/indexers.
- **Alternatives Considered**:
  - Allowing arbitrary absolute paths for `file://`: rejected as a host file-read vulnerability for remote manifests.
  - `${ENV_VAR}` only: rejected because Kubernetes and Docker Swarm standard practice mounts secrets as files under `/run/secrets`.

## R3. Built-in Redis External Task Queue Backend (`Q2`)

- **Decision**: Add `redis>=5.2,<6` (`redis.asyncio`) and implement `RedisTaskQueueBackend` + `RedisTaskQueuePlugin(TaskQueueBackendPlugin)` (`backend_name = "redis"`) registered in `BUILTIN_PLUGINS`. Store durable `ScheduledTask` and `TaskRun` records in the relational DB (preserving System Tasks UI, run history, singleton conflict checks, and retention pruning identically to `DatabaseTaskQueue`), while using Redis Lists (`LPUSH` / `BRPOP` / `RPOP`) and atomic lease keys (`SET mh:{instance_id}:lease:{run_id} {worker_id} NX EX {lease_seconds}`) for zero-duplicate multi-worker dispatch and lock-free horizontal scaling.
- **Rationale**: Pure-async `redis.asyncio` adds a single lightweight dependency with zero C compilation, supports both real Redis servers and deterministic in-memory async Redis fakes in CI tests, cleanly honors the existing `TaskQueueBackend` protocol from Feature `001`, and keeps RabbitMQ or other brokers cleanly pluggable via `TaskQueueBackendPlugin` without bundling unused AMQP dependencies.
- **Alternatives Considered**:
  - `taskiq-redis` / `celery`: introduces heavy secondary worker frameworks with duplicate serialization/CLI lifecycles that conflict with Media Harvester's existing `TaskRunner` and `TaskQueueBackend` contract.
  - Bundling `aio-pika` (RabbitMQ) by default: unnecessary dependency weight when `Q2` locked Redis as the single built-in external broker and left RabbitMQ pluggable via `TaskQueueBackendPlugin`.

## R4. Peer Instance Switcher Probing & Fault Isolation (`Q5`)

- **Decision**: Implement `PeerHealthService` on the backend holding an in-memory cached snapshot per configured `PeerInstanceConfig` (deduplicating self by `instance_id`). A background asyncio loop probes each peer's unauthenticated `{probe_url}/readyz` (with fallback to `{probe_url}/healthz`) every `peer_health_poll_interval_seconds` (default `30s`) with a strict `2.0s` HTTP timeout. Status maps cleanly: `readyz == 200` -> `"healthy"`; `readyz == 503` (or `healthz == 200` while `readyz != 200`) -> `"degraded"`; timeout or network error -> `"unreachable"`. Frontend reads strictly from local cached `GET /api/v1/fleet/peers` (and `bootstrap.peers`), ensuring 0 ms blocking on user page loads.
- **Rationale**: Server-side cached polling avoids browser CORS issues, never leaks internal URLs or credentials to the browser, requires zero cross-instance API keys, and ensures offline peers add zero latency to local operations (`SC-005`).
- **Alternatives Considered**:
  - Client-side browser fetch to each peer: breaks under CORS, mixed-content, and internal Kubernetes service URLs.
  - Synchronous peer probing during `/api/v1/system/bootstrap`: violates `SC-005` by adding multi-second latency whenever a peer is offline.

## R5. Production Liveness/Readiness Probes & Per-Instance Prometheus Metrics (`Q1`)

- **Decision**:
  - Mount unauthenticated root probes `GET /healthz` (process alive, `200 OK`) and `GET /readyz` (verifies `db.ping()` + `task_queue.health_check().severity == "ok"`, returning `200 OK` or `503 Service Unavailable` with redacted component statuses), bypassing SPA fallback routing.
  - Add `prometheus-client>=0.21,<1` and construct an isolated `CollectorRegistry` inside `MetricsService` attached to `app.state.metrics_service` (preventing cross-instance collisions when running multiple `create_app()` instances in the same process or test suite).
  - Gate `GET /metrics` behind `config.metrics_enabled` (default `False` -> returns `404`), and when enabled enforce admin session or `X-Api-Key` authentication by default (`config.metrics_public = False`) unless explicitly opted into unauthenticated scraping (`config.metrics_public = True`, `Q1`).
  - Collect request histograms via HTTP middleware, event counters via `EventBus` listeners, and live gauges (download queue depth, task queue depth, plugin circuit states, sync status, peer health) via fast async DB/cache refresh on scrape.
- **Rationale**: Per-app `CollectorRegistry` makes multi-instance in-process testing trivial and thread/async-safe, while standard `prometheus_client.generate_latest` guarantees 100% Prometheus/OpenMetrics exposition compliance with minimal code.
- **Alternatives Considered**:
  - Global `REGISTRY` in `prometheus-client`: causes `ValueError: Duplicated timeseries in CollectorRegistry` whenever multiple `create_app()` instances boot in tests.
  - Hand-rolled text metrics serializer: fragile escaping and missing standard histogram bucket/sum/count formatting.

## R6. Helm Chart & Reference Docker Compose Topologies

- **Decision**: Ship four validated reference Docker Compose stacks under `deploy/compose/` (`single-media`, `fleet-5-instances`, `split-web-worker-redis`, `combined-homelab`) plus a sample `shared-infra.yaml` and `Caddyfile`, AND update `charts/media-harvester/` to use `/healthz` for liveness, `/readyz` for readiness, expose `config.fleet.*` and `config.metrics.*` in `values.yaml`/`templates/configmap.yaml`, and place `secret.taskQueueRedisUrl` (`HARVESTER_TASK_QUEUE_REDIS_URL`) in `templates/secret.yaml` so Redis credentials never land in a plaintext `ConfigMap`.
- **Rationale**: Keeps Docker Compose and Kubernetes Helm deployments 100% in sync with `InstanceConfig`, allowing operators to start from any topology with zero guesswork.
