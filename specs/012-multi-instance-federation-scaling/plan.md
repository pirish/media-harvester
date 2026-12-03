# Implementation Plan: Multi-Instance Fleet Federation, Shared Config Sync & Horizontal Scaling

**Branch**: `012-multi-instance-federation-scaling` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/012-multi-instance-federation-scaling/spec.md`

## Summary

Feature `012` completes Milestone M4 by elevating Media Harvester's composable single/multi-media runtime (`001`–`011`) into a full production multi-instance fleet architecture:
1. **Shared Declarative Infrastructure Sync** (`core/fleet/sync.py`, migration `0007_fleet_federation_and_sync`): Atomically parses YAML/JSON manifests from a local file or read-only HTTP source, resolves `${ENV_VAR}` and allowlist-sandboxed `file://...` secrets (`Q4`), reconciles Download Clients, Indexers, Remote Path Mappings, and Notification Targets by `sync_id` while preserving local per-domain overrides (`enabled`, `priority`, `tags`, `media_types`, categories), protects centrally managed fields with `409 Conflict` + `"Managed by Shared Sync"` UI badges, and defaults removed entries to safe `disable` (`Q3`).
2. **Optional Cross-Instance Peer Switcher** (`core/fleet/peers.py` + `PeerSwitcher.tsx`): Runs non-blocking server-side cached background probes against each peer's unauthenticated `/readyz` & `/healthz` endpoints (`Q5`, zero cross-instance credentials) and renders a fault-isolated fleet switcher in `ShellLayout` with distinct media accents and `healthy`/`degraded`/`unreachable` dots.
3. **Horizontal Split Web + Worker Scaling** (`core/tasks/redis_queue.py` + `DatabaseTaskQueue` verification): Ships a built-in `RedisTaskQueuePlugin` (`TaskQueueBackendPlugin`, `Q2`) using `redis.asyncio` Lists + atomic `SET NX EX` leases paired with durable DB `TaskRun` audit rows, alongside the zero-broker PostgreSQL `SKIP LOCKED` database backend, with automatic stale-lease crash recovery.
4. **Production Probes, Prometheus Metrics & Reference Fleet Topologies** (`core/observability/`, `deploy/compose/`, `charts/media-harvester/`): Exposes root `/healthz` and `/readyz` probes, opt-in per-app-registry `/metrics` (`prometheus-client`, authenticated by default with opt-in `metrics_public` per `Q1`), 4 reference Docker Compose stacks, and full Kubernetes Helm chart parity.

## Technical Context

**Language/Version**: Python 3.12+ (backend, strict `mypy` & `ruff`) + TypeScript 5.x / React 19 / Vite 6 (frontend SPA)

**Primary Dependencies**:
- Existing: FastAPI, SQLAlchemy 2.x async (`aiosqlite`, `asyncpg`), Alembic, Pydantic v2, `httpx`, `pyyaml`, `structlog`, React, TanStack Query
- New lightweight dependencies: `redis>=5.2,<6` (pure-Python async Redis client for built-in `RedisTaskQueuePlugin`), `prometheus-client>=0.21,<1` (isolated per-app `CollectorRegistry` Prometheus exposition)

**Storage**: SQLite (WAL mode, zero-config default) and PostgreSQL 16+ (with per-instance `db_schema` via SQLAlchemy `schema_translate_map` and Alembic `version_table_schema`), plus optional Redis for external task queue brokerage.

**Testing**: `pytest` + `pytest-asyncio` (unit, contract, async ASGI E2E integration, optional live PostgreSQL & Redis markers), Vitest + React Testing Library, `helm lint --strict`, and Docker Compose config validation.

**Target Platform**: Linux containers (Docker / Docker Compose / Kubernetes Helm) and standalone local Python installations.

**Project Type**: Full-stack modular web service (`src/media_harvester/` + `frontend/` + `charts/media-harvester/` + `deploy/compose/`).

**Performance Goals**:
- Web API p95 latency `< 100 ms` during active multi-worker background load (`SC-003`)
- Offline peers add `< 5 ms` latency to local instance requests (`SC-005`)
- Readiness probe transitions within `< 2 s` of DB or broker disconnect (`SC-006`)

**Constraints**:
- Zero direct BitTorrent/NNTP transfers; zero sidecar/tag/downstream-DB writes
- Zero disabled-domain footprint (skipped manifest entries, zero routes/workers/migrations)
- 100% secret masking/redaction across APIs, logs, sync reports, probes, and Prometheus metrics
- Sandbox `file://` secret references strictly inside allowlisted directories (`Q4`)
- `/metrics` disabled by default and authenticated by default when enabled (`Q1`)

**Scale/Scope**: 1 to 5+ dedicated per-domain or same-domain fleet instances sharing 1 PostgreSQL server (isolated schemas) and/or 1 Redis server (namespaced keys), supporting horizontally scaled stateless `web` and `worker` replicas.

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified after Phase 1 design.*

| Principle | Compliance | Verification |
| --- | --- | --- |
| **I. Strict Download Delegation** | PASS | Fleet sync only configures external download client plugins; zero direct transfers introduced. |
| **II. Strict File-Organization Boundary** | PASS | No sidecar writes, tag mutations, or downstream DB writes added. |
| **III. Composable Instance Isolation & Scalability** | PASS | Directly advances Principle III: isolated PostgreSQL schemas, disabled-domain manifest skipping, split `web`/`worker`, optional peer switcher hidden when unconfigured. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | Shared config sync preserves per-domain categories, quality profiles, naming, and local overrides; peer switcher displays domain accents without merging domain settings. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | `RedisTaskQueuePlugin` dogfoods public `TaskQueueBackendPlugin`; RabbitMQ/others remain cleanly pluggable; peer probes and sync failures are fault-isolated with timeouts & health diagnostics. |
| **VI. Non-Destructive, Deterministic Operations** | PASS | Atomic manifest validation before apply; `on_missing="disable"` default preserves history & local records; stale task leases recover cleanly. |
| **VII. Async-First Core, Strong Typing & Contract Testing** | PASS | Strict `mypy` + `ruff` + `tsc`, Pydantic v2 DTOs, Alembic `0007_fleet_federation_and_sync`, unit + Redis contract + multi-instance ASGI E2E + Vitest tests. |

**Gate Result**: **7/7 PASS** — zero Constitution violations.

## Project Structure

### Documentation (this feature)

```text
specs/012-multi-instance-federation-scaling/
├── plan.md              # This file (/speckit-plan output)
├── research.md          # Phase 0 architectural & security decisions
├── data-model.md        # Phase 1 DB schema, manifest schema & Redis key layout
├── quickstart.md        # Phase 1 verification & topology validation guide
├── contracts/
│   └── fleet-scaling-api.md  # REST, probe, metrics & plugin contracts
├── checklists/
│   └── requirements.md  # 16/16 validated spec quality checklist
└── tasks.md             # Phase 2 output (/speckit-tasks — generated next)
```

### Source Code (repository root)

```text
src/media_harvester/core/
├── config.py                                         # Fleet sync, peer, Redis URL & metrics config
├── app.py                                            # Wire fleet sync, peers, Redis plugin, probes & metrics
├── db/
│   ├── models.py                                     # SharedSyncBinding, SharedSyncRun ORM models
│   └── migrations/versions/
│       └── 0007_fleet_federation_and_sync.py         # Core migration (SQLite WAL + Postgres schema)
├── fleet/
│   ├── __init__.py
│   ├── models.py                                     # SharedInfraManifest, PeerInstanceConfig, DTOs
│   ├── secrets.py                                    # Allowlist-sandboxed ${ENV} & file:// secret resolver
│   ├── sync.py                                       # SharedConfigSyncService + HealthCheck + lock guard
│   ├── peers.py                                      # Non-blocking cached PeerHealthService
│   └── router.py                                     # /api/v1/fleet/{peers,sync,sync/status,sync/history}
├── observability/
│   ├── __init__.py
│   ├── metrics.py                                    # Per-instance Prometheus CollectorRegistry & collectors
│   └── router.py                                     # Root /healthz, /readyz, and opt-in /metrics
└── tasks/
    ├── redis_queue.py                                # Built-in RedisTaskQueueBackend & RedisTaskQueuePlugin
    └── registry.py                                   # Auto-register discovered TaskQueueBackendPlugins

frontend/src/
├── api/
│   ├── client.ts                                     # Add has_peers to BootstrapResponse & managed_by/sync_id fields
│   └── fleet.ts                                      # Typed /api/v1/fleet/* API client
├── components/
│   ├── PeerSwitcher.tsx                              # Non-blocking header/sidebar peer navigation with health dots
│   ├── FleetSyncPanel.tsx                            # Admin Shared Config Sync status, bindings & manual sync trigger
│   └── ShellLayout.tsx                               # Mount PeerSwitcher when bootstrap.has_peers is true
├── pages/
│   ├── PluginsPage.tsx                               # Render "Managed by Shared Sync" badge & lock indicators
│   └── SettingsPage.tsx                              # Mount FleetSyncPanel for admins
└── __tests__/
    └── FleetPeerSwitcher.test.tsx                    # Vitest + RTL tests for PeerSwitcher & FleetSyncPanel

deploy/compose/
├── single-media/docker-compose.yml                   # Topology 1: dedicated single-domain instance
├── fleet-5-instances/
│   ├── docker-compose.yml                            # Topology 2: 5 dedicated instances + Postgres + Caddy
│   ├── shared-infra.yaml                             # Example declarative shared manifest
│   └── Caddyfile                                     # Reverse proxy routing per-domain subdomains
├── split-web-worker-redis/docker-compose.yml         # Topology 3: split web + 2x workers + Postgres + Redis
└── combined-homelab/docker-compose.yml               # Topology 4: combined all-in-one homelab stack

charts/media-harvester/
├── values.yaml                                       # Add config.fleet.*, config.metrics.*, and secret.taskQueueRedisUrl
└── templates/
    ├── configmap.yaml                                # Render non-secret fleet & metrics InstanceConfig keys
    ├── secret.yaml                                   # Render HARVESTER_TASK_QUEUE_REDIS_URL secret cleanly
    ├── deployment.yaml                               # Wire /healthz liveness & /readyz readiness probes
    └── _helpers.tpl                                  # Helper probe paths & hasManagedSecret parity

tests/
├── unit/
│   ├── test_fleet_sync.py                            # Secret allowlist, manifest validation, override preservation, Q3/Q4
│   └── test_observability_and_peers.py               # Peer cache/dedup, metrics registry isolation, Q1/Q5
├── contract/
│   └── test_redis_task_queue.py                      # RedisTaskQueueBackend & RedisTaskQueuePlugin contract tests
└── integration/
    └── test_fleet_federation_e2e.py                  # 3-instance fleet, same-domain coexistence, split web+2x workers,
                                                      # crash lease recovery, offline peer isolation, probes & metrics
```

**Structure Decision**: Extends the existing modular core (`src/media_harvester/core/{fleet,observability,tasks}`), React SPA (`frontend/src/`), Kubernetes Helm chart (`charts/media-harvester/`), and adds `deploy/compose/` for the 4 reference Docker Compose stacks (`FR-011`). Zero changes to individual media domain modules are required, preserving strict domain isolation.

## Complexity Tracking

No Constitution violations require exception tracking.
