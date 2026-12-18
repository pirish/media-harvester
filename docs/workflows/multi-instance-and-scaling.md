# 5. Multi-Instance Fleets, Dual-Quality Stacks & Horizontal Scaling

As your library grows, Media Harvester scales smoothly without duplicating manual plugin configuration or risking background task collisions.

---

## Workflow 1: Dual-Instance Same-Domain Stack (e.g., `movies-hd` + `movies-4k`)

A classic homelab workflow is running two separate Movies instances — one maintaining 1080p releases for remote streaming and another maintaining 4K HDR Remuxes for a home theater — while sharing the same qBittorrent, SABnzbd, Prowlarr/Torznab indexers, and Telegram bot alerts.

### How to Configure It Cleanly

1. **Unique Instance Identity**:
   - Instance A: `HARVESTER_INSTANCE_ID=movies-hd`, `HARVESTER_INSTANCE_NAME="Movies HD"`, `HARVESTER_DB_SCHEMA=movies_hd`
   - Instance B: `HARVESTER_INSTANCE_ID=movies-4k`, `HARVESTER_INSTANCE_NAME="Movies 4K"`, `HARVESTER_DB_SCHEMA=movies_4k`
2. **Distinct Download Categories & Root Folders**:
   - Point both instances at the **same** `shared-infra.yaml` so qBittorrent/SABnzbd/indexer URLs and credentials stay in sync automatically.
   - Override `category_movies` locally on each instance (e.g., `harvester-movies-hd` vs. `harvester-movies-4k`) — **local overrides survive every Shared Config Sync**.
   - Configure distinct Root Folders (`/data/media/movies-hd` and `/data/media/movies-4k`) and distinct Quality Profiles (`1080p Bluray` vs. `2160p Remux`).
3. **Clear Notifications & ChatOps Attribution**:
   - Every outbound Telegram/WhatsApp/IRC/Discord alert and ChatOps reply is prefixed with `[Movies HD]` or `[Movies 4K]` so you always know which instance acted.

---

## Workflow 2: 5-Instance Dedicated Fleet with Peer Switcher

Reference stack: [`deploy/compose/fleet-5-instances/`](../../deploy/compose/fleet-5-instances/docker-compose.yml)

```mermaid
flowchart TB
    RP["Reverse Proxy (Caddy / Traefik)<br/>movies.lan · tv.lan · music.lan · books.lan · audio.lan"]
    RP --> M["movies<br/>schema: movies"]
    RP --> T["tv<br/>schema: tv"]
    RP --> MU["music<br/>schema: music"]
    RP --> B["books<br/>schema: books"]
    RP --> A["audiobooks<br/>schema: audiobooks"]

    SYNC["shared-infra.yaml<br/>(Shared Download Clients, Indexers,<br/>Path Mappings &amp; Notifications)"] -.-> M & T & MU & B & A
    M & T & MU & B & A --> PG[("Single PostgreSQL 16 DB<br/>(Isolated Schemas per Instance)")]
```

### Key Fleet Mechanisms

1. **Single-Database PostgreSQL Schema Isolation**:
   - Every instance connects to the same PostgreSQL 16 database (`HARVESTER_DATABASE_URL`) with its own `HARVESTER_DB_SCHEMA` (`movies`, `tv`, `music`, `books`, `audiobooks`).
   - Alembic migrations and tables remain completely isolated per schema — restarting or upgrading one domain never blocks or impacts the other four.
2. **Non-Blocking Cross-Instance Peer Switcher**:
   - Set `HARVESTER_PEER_INSTANCES` (JSON list of `instance_id`, `name`, `url`, `media_types`) on each instance.
   - The UI header renders an instant domain-accented switcher with cached server-side health badges (`healthy`, `degraded`, `unreachable`) polled against unauthenticated `/readyz` & `/healthz` endpoints.
   - **Zero cross-instance credentials** are stored or exchanged, and an offline peer never blocks the UI of healthy peers.

---

## Workflow 3: Declarative Shared Config Sync (`shared-infra.yaml`)

Instead of clicking through 5 instances every time you rotate a qBittorrent password, add a Torznab indexer, or update a Discord/Telegram notification target, manage shared infrastructure declaratively in one manifest (`HARVESTER_SHARED_CONFIG_SOURCE=/etc/harvester/shared-infra.yaml` or a read-only HTTPS URL).

### Example `shared-infra.yaml`

```yaml
version: 1
on_missing: disable # Safe default: disable removed entries instead of deleting local history

download_clients:
  - sync_id: qbit-primary
    plugin_id: qbittorrent
    display_name: "Primary qBittorrent"
    priority: 10
    settings:
      base_url: "http://qbittorrent:8080"
      username: "admin"
      password: "file:///run/secrets/qbit_password" # Sandboxed secret file (or "${QBIT_PASSWORD}")

indexers:
  - sync_id: prowlarr-torznab
    plugin_id: torznab
    display_name: "Prowlarr All"
    settings:
      base_url: "http://prowlarr:9696/1/api"
      api_key: "${PROWLARR_API_KEY}"

remote_path_mappings:
  - sync_id: qbit-nas-map
    host: "qbittorrent"
    remote_path: "/downloads"
    local_path: "/data/torrents"

notifications:
  - sync_id: ops-telegram
    plugin_id: notifications.telegram
    display_name: "Ops Telegram"
    enabled_media_types: ["movies", "tv"] # Automatically skipped on music/books/audiobooks instances!
    settings:
      bot_token: "file:///run/secrets/telegram_bot_token"
      chat_id: "${TELEGRAM_CHAT_ID}"
      enable_commands: true
      command_transport: "polling"
```

### How Reconciliation Works

1. **Startup + Scheduled + On-Demand**: Runs automatically at startup, on every `core.shared_config_sync` interval, or immediately via **Settings → Fleet & Shared Config Sync → Sync Now** (`POST /api/v1/fleet/sync`) or ChatOps `/sync`.
2. **Secret Sandboxing**: `file://` secrets are strictly restricted to allowlisted directories (`HARVESTER_SYNC_SECRET_ALLOWED_DIRS`, defaulting to `/run/secrets` plus `<data_dir>/secrets`), rejecting path traversal (`..`) and symlink escapes.
3. **Write Protection & Local Overrides**:
   - Centrally managed credentials and URLs show a **"Managed by Shared Sync"** badge in the UI and return `409 Conflict` if edited locally to prevent drift.
   - Instance-local fields (`category_*`, `priority`, local tags) remain editable per instance and are preserved across re-syncs.
4. **Safe Removal (`on_missing`)**:
   - `disable` *(default)* — Disables instances removed from the manifest while preserving audit history and tracked downloads.
   - `detach` — Leaves the plugin enabled and converts it back to local management.
   - `delete` — Permanently deletes removed entries.

---

## Workflow 4: Horizontal Scaling (`web` + `worker` + Redis) & Kubernetes Operations

Reference Compose stack: [`deploy/compose/split-web-worker-redis/`](../../deploy/compose/split-web-worker-redis/docker-compose.yml)
Helm Chart: [`charts/media-harvester/`](../../charts/media-harvester/README.md)

```mermaid
flowchart LR
    LB["Ingress / Load Balancer"] --> W1["Web Pod 1<br/>HARVESTER_PROCESS_ROLE=web"]
    LB --> W2["Web Pod 2<br/>HARVESTER_PROCESS_ROLE=web"]
    W1 & W2 --> PG[("PostgreSQL 16")]
    W1 & W2 --> RD[("Redis Task Queue")]
    RD --> WK1["Worker Pod 1<br/>HARVESTER_PROCESS_ROLE=worker"]
    RD --> WK2["Worker Pod 2<br/>HARVESTER_PROCESS_ROLE=worker"]
    WK1 & WK2 --> PG
    WK1 -.->|"SQL Lease Winner"| CHAT["Telegram Poller &amp;<br/>Persistent IRC Bot"]
    PROM["Prometheus Scraper"] --> W1 & W2 & WK1 & WK2
```

### Intended Production Operations

1. **Split Process Roles**:
   - Run `HARVESTER_PROCESS_ROLE=web` replicas behind your Ingress/Load Balancer for responsive HTTP/SPA/WebSocket traffic without background polling load.
   - Run `HARVESTER_PROCESS_ROLE=worker` (or `media-harvester worker`) replicas to execute scheduled tasks (`rss_sync`, `queue_sync`, `metadata_refresh`, `disk_sync`, notification retries) and host interactive listeners.
2. **Zero Duplicate Polling Across Workers**:
   - Set `HARVESTER_TASK_QUEUE_BACKEND=redis` with `HARVESTER_TASK_QUEUE_REDIS_URL` (or rely on PostgreSQL `FOR UPDATE SKIP LOCKED` with `database` mode) so tasks execute once across the worker pool.
   - **Telegram Long-Polling** (`TelegramPollingService`) and **IRC Bot Sessions** (`IrcBotService`) acquire distributed SQL leases in `chat_poller_states` (distinguished by `platform`), ensuring only **one** worker polls Telegram or maintains the IRC socket per configured target — with automatic lease failover if a worker restarts.
3. **Kubernetes Liveness & Readiness Probes**:
   - `GET /healthz` — Unauthenticated liveness probe (`200 OK` with `instance_id`, `process_role`, `uptime_seconds`).
   - `GET /readyz` — Unauthenticated readiness probe verifying database and Redis/queue connectivity (`503 Service Unavailable` when degraded).
4. **Prometheus Observability (`/metrics`)**:
   - Enable with `HARVESTER_METRICS_ENABLED=true`.
   - Protected by admin auth / `X-Api-Key` by default; set `HARVESTER_METRICS_PUBLIC=true` only inside trusted internal Kubernetes/monitoring networks.
   - Track HTTP latency histograms, download queue depths, task queue depths, plugin circuit-breaker states, Shared Config Sync status, peer health, and ChatOps command counts (`harvester_chatops_commands_total`).

---

[← Previous: Notifications & ChatOps](notifications-and-chatops.md) · [Back to Workflows Hub](README.md) · [Main README](../../README.md)
