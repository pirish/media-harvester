# Redis Task Queue Plugin

> **Plugin ID**: `task_queues.redis` · **Category**: `task_queues` · **Backend Name**: `redis` · **API Version**: `1`

The built-in **Redis Task Queue** plugin provides a horizontal multi-worker task queue backend powered by `redis.asyncio`. It pairs an instance-namespaced Redis ready list (`harvester:<instance_id>:queue:ready`) and atomic `SET NX EX` worker lease keys (`harvester:<instance_id>:lease:<run_id>`) with Media Harvester's durable SQL `scheduled_tasks` / `task_runs` audit tables—guaranteeing zero duplicate task executions across multiple concurrent `worker` replicas while keeping full System Tasks UI visibility and automatic crash lease recovery.

> **When to use Redis vs. Database Queue**:
> - For single-node or small PostgreSQL 16+ fleets, the default zero-broker `database` backend (`SELECT ... FOR UPDATE SKIP LOCKED`) requires no external broker.
> - Enable `task_queues.redis` when scaling out multiple `web` and `worker` pods/containers with high-throughput task dispatch or sub-second worker claim latency.

---

## Capabilities

| Capability | Supported | Details |
| :--- | :---: | :--- |
| Multi-Worker Zero-Duplicate Claims | Yes | Atomic `RPOP` + `SET NX EX` lease acquisition + SQL `queued -> running` CAS guard |
| Worker Heartbeat & Crash Recovery | Yes | Renews both Redis lease TTL (`EXPIRE`) and SQL `lease_expires_at`; stale leases are reaped and retried automatically |
| Instance Namespace Isolation | Yes | All Redis keys are prefixed with `harvester:<instance_id>:` so a shared Redis cluster safely hosts an entire fleet |
| Readiness Probe Integration | Yes | `/readyz` pings Redis and returns `503 Service Unavailable` on broker disconnect |
| Health Check Integration | Yes | Reports broker connectivity errors directly in System Health and Prometheus metrics |

---

## Configuration Reference

### Environment / Instance Configuration (Primary Activation)

| Environment Variable | Config File Key | Type | Default | Secret | Description |
| :--- | :--- | :--- | :--- | :---: | :--- |
| `HARVESTER_TASK_QUEUE_BACKEND` | `task_queue_backend` | `string` | `"database"` | No | Set to `"redis"` to activate `RedisTaskQueuePlugin`. |
| `HARVESTER_TASK_QUEUE_REDIS_URL` | `task_queue_redis_url` | `string` (`SecretStr`) | `null` | **Yes** | Redis connection URL (e.g., `redis://:secret@redis:6379/0` or `rediss://...` for TLS). Stored in Kubernetes `Secret` (never `ConfigMap`) in the Helm chart. |
| `HARVESTER_PROCESS_ROLE` | `process_role` | `enum` | `"all"` | No | Set to `"web"` on HTTP/SPA replicas and `"worker"` on background worker replicas (or run `media-harvester worker`). |
| `HARVESTER_TASK_LEASE_SECONDS` | `task_lease_seconds` | `integer` | `60` (`>= 10`) | No | Lease TTL applied to both Redis `SET NX EX` keys and SQL task leases. |
| `HARVESTER_TASK_HEARTBEAT_SECONDS` | `task_heartbeat_seconds` | `integer` | `15` (`>= 5`) | No | Interval at which active workers renew their Redis/SQL leases. |

### Plugin Config Schema (`RedisTaskQueueConfig`)

| Field | UI Label | Type | Required / Default | Constraints / Options | Secret | Description |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `redis_url` | Redis Connection URL | `string` (`SecretStr`) | `"redis://localhost:6379/0"` | Write-only | **Yes** | Redis connection URI (supports `redis://`, `rediss://`, auth credentials, and DB index). Overridden by `HARVESTER_TASK_QUEUE_REDIS_URL` when set. |

---

## Setup Examples

### 1. Docker Compose (Split Web + 2x Workers + Redis + PostgreSQL)

See the full runnable stack in [`deploy/compose/split-web-worker-redis/docker-compose.yml`](../../../deploy/compose/split-web-worker-redis/docker-compose.yml):

```yaml
services:
  web:
    image: ghcr.io/pirish/media-harvester:latest
    environment:
      HARVESTER_INSTANCE_ID: "movies-prod"
      HARVESTER_ENABLED_MEDIA_TYPES: "movies"
      HARVESTER_PROCESS_ROLE: "web"
      HARVESTER_DATABASE_URL: "postgresql+asyncpg://harvester:${PG_PASS}@postgres:5432/harvester"
      HARVESTER_TASK_QUEUE_BACKEND: "redis"
      HARVESTER_TASK_QUEUE_REDIS_URL: "redis://:${REDIS_PASS}@redis:6379/0"

  worker:
    image: ghcr.io/pirish/media-harvester:latest
    command: ["media-harvester", "worker"]
    deploy:
      replicas: 2
    environment:
      HARVESTER_INSTANCE_ID: "movies-prod"
      HARVESTER_ENABLED_MEDIA_TYPES: "movies"
      HARVESTER_DATABASE_URL: "postgresql+asyncpg://harvester:${PG_PASS}@postgres:5432/harvester"
      HARVESTER_TASK_QUEUE_BACKEND: "redis"
      HARVESTER_TASK_QUEUE_REDIS_URL: "redis://:${REDIS_PASS}@redis:6379/0"
```

### 2. Kubernetes Helm Chart (`values.yaml`)

```yaml
config:
  instanceId: "movies-prod"
  enabledMediaTypes: ["movies"]
  taskQueue:
    backend: "redis"

secret:
  databaseUrl: "postgresql+asyncpg://harvester:pass@postgres:5432/harvester"
  taskQueueRedisUrl: "redis://:redispass@redis:6379/0" # Stored in Kubernetes Secret

worker:
  enabled: true
  replicaCount: 2
```

---

## Operational Notes & Troubleshooting

- **Matching `HARVESTER_INSTANCE_ID`**: All `web` and `worker` processes belonging to the same logical instance **must** share the exact same `HARVESTER_INSTANCE_ID`, `HARVESTER_DATABASE_URL`, and `HARVESTER_TASK_QUEUE_REDIS_URL`.
- **Worker Probes**: Running `media-harvester worker` (alias for `media-harvester serve --role worker`) keeps `/healthz`, `/readyz`, and optional `/metrics` listening for Kubernetes liveness/readiness probes and Prometheus scraping while executing the background `TaskRunner` loop.
- **Credential Redaction**: Passwords embedded inside `HARVESTER_TASK_QUEUE_REDIS_URL` are registered with Media Harvester's secret registry and automatically scrubbed from structured logs and health diagnostics.

---

[← Back to Plugin Catalog](../README.md) · [← Back to Main README](../../../README.md)
