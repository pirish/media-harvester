# Quickstart & Validation Guide: Multi-Instance Fleet Federation & Horizontal Scaling (`012`)

**Feature**: `012-multi-instance-federation-scaling`
**Prerequisites**: Python 3.12+, `uv`, Node.js 22+, Helm 3.16+, Docker Compose (optional for full container fleet runs)

## 1. Automated Verification Suite

Run the targeted Feature `012` test suites locally (all tests run cleanly without requiring external PostgreSQL/Redis daemons, with optional live PostgreSQL & Redis tests enabled via environment variables):

```bash
# Unit tests: manifest parsing, secret allowlist sandboxing, sync diffing, peer cache, metrics registry
uv run pytest -q tests/unit/test_fleet_sync.py tests/unit/test_observability_and_peers.py

# Contract tests: Redis TaskQueueBackendPlugin (in-memory async fake + optional live Redis)
uv run pytest -q tests/contract/test_redis_task_queue.py

# E2E integration tests: 3-instance fleet sync, same-domain coexistence, split web+2x workers,
# crash lease recovery, offline peer fault isolation, /healthz, /readyz, /metrics auth & redaction
uv run pytest -q tests/integration/test_fleet_federation_e2e.py

# Frontend Vitest suite: PeerSwitcher & Managed-by-Shared-Sync badges + Fleet Sync settings panel
cd frontend && npm test -- --run src/__tests__/FleetPeerSwitcher.test.tsx
```

### Optional Live PostgreSQL & Redis Verification

```bash
HARVESTER_TEST_POSTGRES_URL="postgresql+asyncpg://harvester:harvester@localhost:5432/harvester" \
HARVESTER_TEST_REDIS_URL="redis://localhost:6379/15" \
uv run pytest -q tests/integration/test_fleet_federation_e2e.py tests/contract/test_redis_task_queue.py
```

## 2. Validate Reference Docker Compose Topologies

All four reference topologies ship under `deploy/compose/` and can be syntax-validated via Docker Compose (or inspected directly):

```bash
docker compose -f deploy/compose/single-media/docker-compose.yml config -q
docker compose -f deploy/compose/fleet-5-instances/docker-compose.yml config -q
docker compose -f deploy/compose/split-web-worker-redis/docker-compose.yml config -q
docker compose -f deploy/compose/combined-homelab/docker-compose.yml config -q
```

## 3. Validate Kubernetes Helm Chart Parity

```bash
helm lint --strict charts/media-harvester
helm template mh-fleet charts/media-harvester \
  --set config.metrics.enabled=true \
  --set config.fleet.sharedConfigSource=/etc/media-harvester/shared-infra.yaml \
  --set worker.enabled=true \
  --set config.taskQueue.backend=redis
```

## 4. End-to-End Acceptance Checklist

| Scenario | How to Verify | Expected Outcome |
| --- | --- | --- |
| **SC-001 (3-Instance Fleet Sync)** | Run `test_three_instance_fleet_shared_sync_and_reconciliation` | All 3 instances reconcile shared clients/indexers/mappings/notifications; updating secret in manifest updates all 3 while preserving local categories |
| **SC-002 (Same-Domain Coexistence)** | Run `test_same_domain_dual_instance_coexistence` | `movies-hd` and `movies-4k` share DB & clients with 0 collisions |
| **SC-003 (Split Web + 2x Workers)** | Run `test_split_web_and_two_workers_100_jobs_no_duplicates` | 100 queued jobs complete exactly once across both DB and Redis backends; web p95 < 100 ms |
| **SC-004 (Worker Crash Recovery)** | Run `test_worker_crash_lease_recovery` | Orphaned running task is reaped and retried after lease expiry |
| **SC-005 (Offline Peer Isolation)** | Run `test_peer_switcher_offline_fault_isolation` | Local instance responds in < 5 ms extra latency; offline peer shows `unreachable` |
| **SC-006 (Probes & Metrics)** | Run `test_probes_readiness_and_prometheus_metrics` | `/readyz` flips to `503` on DB/Redis outage; `/metrics` enforces auth by default (`Q1`) and exports labeled series |
| **SC-007 (Secret & Domain Safety)** | Run `test_secret_sandboxing_redaction_and_disabled_domain_skip` | `file://` outside allowlist rejected (`Q4`), secrets redacted everywhere, disabled domains skipped |
