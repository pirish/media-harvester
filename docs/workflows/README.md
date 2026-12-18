# Media Harvester — Intended Workflows Guide

Media Harvester is designed around predictable, non-destructive, composable automation workflows that scale cleanly from a single SQLite container to a multi-instance Kubernetes fleet — and remain effortless to operate both on-network (Web UI / REST API) and off-network (Telegram, WhatsApp, and IRC ChatOps).

---

## Workflow Guides

| Guide | What It Covers | Best For |
| :--- | :--- | :--- |
| **[1. Initial Setup & Library Onboarding](initial-setup-and-library-onboarding.md)** | Topology selection, hardlink-safe storage layout, Auth/RBAC, connecting indexers/clients/metadata, Remote Path Mappings, and scanning existing libraries safely | Day-0 deployment & migrating existing libraries |
| **[2. Acquisition, Decision Engine & Import Pipeline](acquisition-and-import-pipeline.md)** | RSS Sync vs. interactive/missing search, Quality Profiles, Custom Formats, Delay Profiles, delegated downloads, automatic blocklisting, hardlink/move imports, and Manual Import | Tuning release quality & understanding how files move |
| **[3. Domain-Specific Workflows](media-domains.md)** | Dedicated walkthroughs for **Movies**, **Audiobooks**, **TV Series** (Standard/Daily/Anime), **Music**, and **Books** — metadata profiles, calendars, series/collections, and read-only format handling | Day-to-day library curation per media type |
| **[4. Media Server Hooks, Alerts & Off-Network ChatOps](notifications-and-chatops.md)** | Targeted Plex/Jellyfin/Navidrome/Audiobookshelf/Kavita/Komga refreshes, burst coalescing, alerting plugins, and interactive Telegram/WhatsApp/IRC slash & bot commands | Post-import automation & off-network control |
| **[5. Multi-Instance Fleets, Shared Sync & Scaling](multi-instance-and-scaling.md)** | Dual-quality stacks (`movies-hd` + `movies-4k`), 5-instance fleets with PostgreSQL schema isolation, declarative `shared-infra.yaml` sync, Peer Switcher, split `web`/`worker` + Redis, and Prometheus observability | Homelab fleets & production Kubernetes operations |

---

## End-to-End Automation Lifecycle

Every enabled media domain follows the same clean, decoupled automation loop:

```mermaid
flowchart LR
    A["1. Discover & Add<br/>(Web UI, API, or ChatOps /search → /add)"] --> B["2. Monitor & Track<br/>(Metadata Refresh, Availability, Calendar, Wanted)"]
    B --> C["3. Candidate Discovery<br/>(Periodic RSS Sync or On-Demand Search)"]
    C --> D["4. Decision Engine<br/>(Quality Profile, Custom Formats, Delay Profile, Blocklist)"]
    D -->|"Approved"| E["5. Delegated Download<br/>(qBittorrent / SABnzbd via Domain Category)"]
    E -->|"Failure"| F["Auto-Blocklist &<br/>Retry Next Candidate"]
    F --> D
    E -->|"Completed"| G["6. Non-Destructive Import<br/>(Read-Only Probe → Hardlink Torrent / Atomic Move Usenet)"]
    G --> H["7. Coalesced Notifications<br/>(Targeted Media Server Scan + Mobile/IRC Alerts)"]
    H --> I["8. Off-Network Control<br/>(Telegram / WhatsApp / IRC ChatOps)"]
```

---

## Core Operational Invariants ("Golden Rules")

Media Harvester enforces five strict architectural invariants across every workflow:

1. **Zero Embedded Transfers** — Media Harvester never opens BitTorrent sockets or Usenet NNTP streams. All downloads are delegated to external clients ([qBittorrent](../plugins/download-clients/qbittorrent.md), [SABnzbd](../plugins/download-clients/sabnzbd.md), or custom download client plugins) using isolated per-domain categories.
2. **Strictly Non-Destructive File Handling** —
   - Completed torrents are **hardlinked** (zero extra disk space, seeding remains completely intact) when downloads and media libraries share a filesystem.
   - Completed Usenet downloads are **atomically moved**.
   - Media files (MKV, MP4, FLAC, MP3, M4B, EPUB, PDF, CBZ/CBR) are inspected **strictly read-only**. Media Harvester never creates `.nfo`/poster sidecars, never modifies embedded audio/book tags, and never writes to downstream Plex/Jellyfin/Navidrome/Audiobookshelf/Kavita/Komga databases.
3. **Zero Footprint for Disabled Domains** — Only domains listed in `HARVESTER_ENABLED_MEDIA_TYPES` mount API routes, UI workspaces, database migrations, metadata plugins, or scheduled background tasks. Commands or shared-sync entries targeting disabled domains are rejected or skipped cleanly.
4. **Reversible Maintenance & Preview-First Operations** — Library renames (`organize/preview` → `organize/apply`), existing-library onboarding (`library-import/scan` → `library-import/commit`), and optional upgrade Recycle Bins prevent accidental destructive changes.
5. **Secret Hygiene Everywhere** — All credentials are Fernet-encrypted at rest, write-only in schemas/UI, redacted from structured logs/error traces/audit records/metrics, and never exposed across peer links.

---

## Scheduled Background Tasks Reference

When `HARVESTER_PROCESS_ROLE` is `all` or `worker`, the `TaskRunner` executes singleton background tasks (coordinated via SQLite WAL, PostgreSQL `FOR UPDATE SKIP LOCKED`, or Redis leases). Any task can also be inspected or triggered manually under **System → Tasks** or via `POST /api/v1/tasks/{task_key}/run`.

| Task Key | Scope | Default Interval | Purpose |
| :--- | :--- | :--- | :--- |
| `<domain>.rss_sync` | Each enabled domain | `900s` (15m) (`HARVESTER_INDEXER_RSS_SYNC_INTERVAL_SECONDS`) | Fetches newest Torznab/Newznab RSS feeds and evaluates candidates against monitored items |
| `<domain>.queue_sync` | Each enabled domain | Adaptive (`HARVESTER_DOWNLOAD_QUEUE_ACTIVE_POLL_SECONDS`) | Polls download clients, imports completed items, auto-blocklists failures, and handles opt-in cleanup |
| `<domain>.metadata_refresh` | Each enabled domain | `21600s` (Movies) / `86400s` (others) | Refreshes metadata, release dates, collections, episodes, albums, and editions from configured providers |
| `<domain>.disk_sync` | Each enabled domain | `43200s` (Movies) / `21600s` (others) | Reconciles on-disk library files against the database (read-only) |
| `<domain>.recycle_bin_cleanup` | Each enabled domain | `86400s` (24h) | Prunes expired upgraded files from the opt-in Recycle Bin (no-op when `cleanup_days=0`) |
| `core.notification_retry_dispatch` | Core | `30s` | Re-dispatches failed notification deliveries with exponential backoff |
| `core.shared_config_sync` | Core *(when configured)* | `HARVESTER_SHARED_CONFIG_SYNC_INTERVAL_SECONDS` | Reconciles declarative `shared-infra.yaml` into local plugin instances & path mappings |
| `core.health_check` | Core | `HARVESTER_HEALTH_CHECK_INTERVAL_SECONDS` | Runs system, storage, indexer, client, and plugin health checks |
| `core.chatops_cleanup` | Core | `3600s` (1h) | Prunes expired `/search` selections, processed update receipts, and aged ChatOps audit rows |
| `core.task_retention_cleanup` | Core | `86400s` (24h) | Prunes old task run history and expired notification delivery audit records |

*(In addition, active Telegram long-polling and persistent IRC bot connections run as worker-leased background loops when enabled on `notifications.telegram` / `notifications.irc` targets.)*

---

## Related Documentation

- **[Main README](../../README.md)** — Quick start, CLI reference, and environment variable matrix
- **[Built-in Plugin Catalog](../plugins/README.md)** — Configuration guides for all 28 built-in plugins
- **[Plugin Developer SDK Guide](../plugin-sdk.md)** — Architecture and authoring guide for custom plugins
