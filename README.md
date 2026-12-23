# Media Harvester

[![Release](https://img.shields.io/github/v/release/pirish/media-harvester?include_prereleases&sort=semver&label=release)](https://github.com/pirish/media-harvester/releases)
[![CI](https://github.com/pirish/media-harvester/actions/workflows/ci.yml/badge.svg)](https://github.com/pirish/media-harvester/actions/workflows/ci.yml)
[![Release Pipeline](https://github.com/pirish/media-harvester/actions/workflows/release.yml/badge.svg)](https://github.com/pirish/media-harvester/actions/workflows/release.yml)
[![Docker Image](https://github.com/pirish/media-harvester/actions/workflows/docker-image.yml/badge.svg)](https://github.com/pirish/media-harvester/actions/workflows/docker-image.yml)
[![Helm Chart](https://github.com/pirish/media-harvester/actions/workflows/helm-chart.yml/badge.svg)](https://github.com/pirish/media-harvester/actions/workflows/helm-chart.yml)
[![Python Package](https://github.com/pirish/media-harvester/actions/workflows/python-package.yml/badge.svg)](https://github.com/pirish/media-harvester/actions/workflows/python-package.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776ab)](https://www.python.org/downloads/)

**Media Harvester** is a modern, Python-native, composable media automation platform covering **Movies**, **Audiobooks**, **TV Series**, **Music**, and **Books**. Built with FastAPI, SQLAlchemy 2.x (async), React + TypeScript, and a typed Plugin SDK, it runs equally well as a lightweight single-domain container, an all-in-one homelab appliance, a 5-instance dedicated fleet with declarative Shared Config Sync, or a horizontally scaled Kubernetes deployment.

---

## Table of Contents

- [Core Architecture & Design Principles](#core-architecture--design-principles)
- [Intended Workflows](#intended-workflows)
- [Composable Media Domains](#composable-media-domains)
- [Built-in Plugins & Configuration Guides](#built-in-plugins--configuration-guides)
  - [Download Clients](#download-clients)
  - [Indexers](#indexers)
  - [Metadata Providers](#metadata-providers)
  - [Notifications & Media Server Refresh Hooks](#notifications--media-server-refresh-hooks)
  - [Task Queue Backends](#task-queue-backends)
  - [Custom Plugin SDK](#custom-plugin-sdk)
- [Quick Start](#quick-start)
  - [1. Python / CLI](#1-python--cli)
  - [2. Docker Compose Reference Topologies](#2-docker-compose-reference-topologies)
  - [3. Kubernetes Helm Chart](#3-kubernetes-helm-chart)
- [Multi-Instance Fleet Federation & Shared Config Sync](#multi-instance-fleet-federation--shared-config-sync)
- [Horizontal Scaling & Observability](#horizontal-scaling--observability)
- [Configuration Reference](#configuration-reference)
- [CLI Reference](#cli-reference)
- [Authentication & RBAC](#authentication--rbac)
- [Local Development & Verification](#local-development--verification)

---

## Core Architecture & Design Principles

1. **Composable Media Domains (Zero Unused Footprint)** — Enable exactly the media types you want via `HARVESTER_ENABLED_MEDIA_TYPES` (`movies`, `audiobooks`, `tv`, `music`, `books`). Disabled domains mount **zero** API routes, **zero** UI workspaces, **zero** database migrations, and **zero** background tasks.
2. **Strict Download Delegation** — Media Harvester never embeds a BitTorrent or NNTP transfer client. It discovers, evaluates, and delegates grabs strictly to external Torrent and Usenet clients with isolated per-domain categories and automatic failure blocklisting/fallback.
3. **Strictly Non-Destructive File Organization** — Active torrent seeds are hardlinked (zero-copy, seeding-safe); completed Usenet downloads are atomically moved. Media headers (MKV/MP4/FLAC/MP3/M4B/EPUB/PDF/CBZ) are inspected strictly **read-only**—Media Harvester never writes `.nfo`/poster sidecars, never mutates embedded audio tags, and never touches downstream media server databases.
4. **Plugin-First Extensibility** — All 28 built-in integrations (download clients, indexers, metadata providers, media server refreshers, alerting & interactive ChatOps bots, and external task queues) dogfood the same versioned, Pydantic-typed Plugin SDK with dynamic UI form rendering and circuit-breaker fault isolation.
5. **Security & Secret Hygiene** — All API keys, passwords, and tokens are stored encrypted at rest (Fernet), marked write-only in schemas/UI, and globally redacted from structured logs, error traces, and Prometheus metrics. `file://` secrets in shared manifests are strictly allowlist-sandboxed.

---

## Intended Workflows

See the full **[Intended Workflows Guide](docs/workflows/README.md)** for end-to-end architecture diagrams, operational invariants, and step-by-step walkthroughs:

- **[1. Initial Setup & Existing Library Onboarding](docs/workflows/initial-setup-and-library-onboarding.md)** — Topology selection, hardlink-safe `/data` storage layout, Remote Path Mappings, Auth/RBAC, plugin setup, and read-only existing-library scanning.
- **[2. Acquisition, Decision Engine & Non-Destructive Import](docs/workflows/acquisition-and-import-pipeline.md)** — RSS Sync vs. interactive/missing search, Quality Profiles, Custom Formats, Delay Profiles, automatic blocklisting, seeding-safe hardlinks, and Manual Import.
- **[3. Domain-Specific Workflows](docs/workflows/media-domains.md)** — Tailored workflows for Movies, Audiobooks, TV Series (Standard/Daily/Anime), Music, and Books.
- **[4. Media Server Hooks, Alerting & Off-Network ChatOps](docs/workflows/notifications-and-chatops.md)** — Targeted read-only server refreshes, 5-second burst coalescing, and interactive Telegram, WhatsApp, and IRC slash/bot commands.
- **[5. Multi-Instance Fleets, Shared Sync & Scaling](docs/workflows/multi-instance-and-scaling.md)** — Dual-quality stacks (`movies-hd` + `movies-4k`), 5-instance fleets with PostgreSQL schema isolation, `shared-infra.yaml` Config Sync, split `web`/`worker` + Redis, and Prometheus monitoring.

---

## Composable Media Domains

Run one dedicated instance per domain, dual instances of the same domain (e.g., `movies-hd` + `movies-4k`), or combine any subset into a single UI with automatic workspace switching:

| Domain | `enabled_media_types` | Workspace Accent | Built-in Metadata Providers | Key Workflows |
| :--- | :--- | :--- | :--- | :--- |
| **Movies** | `movies` | Amber | [TMDB Movies](docs/plugins/metadata/tmdb-movies.md) | Minimum availability milestones, franchise collections, custom formats, quality upgrades, calendar & wanted |
| **Audiobooks** | `audiobooks` | Violet | [Audnexus + OpenLibrary](docs/plugins/metadata/audnexus.md) *(zero-key)* | Narrator & unabridged/abridged awareness, `.m4b`/multi-file chapter inspection, author & series views |
| **TV Series** | `tv` | Cyan | [TMDB TV](docs/plugins/metadata/tmdb-tv.md), [TheTVDB v4](docs/plugins/metadata/tvdb-v4.md) | Standard (`S01E01`), Daily (`YYYY-MM-DD`), and Anime (absolute numbering), season packs, calendar |
| **Music** | `music` | Emerald | [MusicBrainz](docs/plugins/metadata/musicbrainz.md) *(zero-key + mirror support)* | Artist/release-group filtering (Albums, EPs, Singles, Live), lossless FLAC/ALAC/MP3 read-only matching |
| **Books** | `books` | Terracotta | [OpenLibrary](docs/plugins/metadata/openlibrary.md) *(zero-key)*, [Google Books](docs/plugins/metadata/google-books.md) *(zero-key)*, [Hardcover](docs/plugins/metadata/hardcover.md) | Author/series/edition tracking, ISBN-10/13 resolution, EPUB/PDF/CBZ/CBR read-only inspection, calendar |

---

## Built-in Plugins & Configuration Guides

Browse the full categorized index in [`docs/plugins/README.md`](docs/plugins/README.md), or jump directly to any plugin's dedicated configuration guide below.

### Download Clients

| Plugin | Plugin ID | Protocol | Configuration Guide |
| :--- | :--- | :--- | :--- |
| **qBittorrent** | `qbittorrent` | Torrent | [docs/plugins/download-clients/qbittorrent.md](docs/plugins/download-clients/qbittorrent.md) |
| **SABnzbd** | `sabnzbd` | Usenet | [docs/plugins/download-clients/sabnzbd.md](docs/plugins/download-clients/sabnzbd.md) |

### Indexers

| Plugin | Plugin ID | Protocol | Configuration Guide |
| :--- | :--- | :--- | :--- |
| **Torznab** (Torrent / Prowlarr / Jackett) | `torznab` | Torrent | [docs/plugins/indexers/torznab.md](docs/plugins/indexers/torznab.md) |
| **Newznab** (Usenet) | `newznab` | Usenet | [docs/plugins/indexers/newznab.md](docs/plugins/indexers/newznab.md) |

### Metadata Providers

| Plugin | Plugin ID | Media Domain | Auth Required? | Configuration Guide |
| :--- | :--- | :--- | :---: | :--- |
| **TMDB (The Movie Database)** | `core.metadata.tmdb` | `movies` | API Key or Bearer Token | [docs/plugins/metadata/tmdb-movies.md](docs/plugins/metadata/tmdb-movies.md) |
| **Audnexus + OpenLibrary** | `builtin.metadata.audnexus` | `audiobooks` | Zero-Key | [docs/plugins/metadata/audnexus.md](docs/plugins/metadata/audnexus.md) |
| **TMDB TV** | `builtin.metadata.tmdb_tv` | `tv` | API Key or Bearer Token | [docs/plugins/metadata/tmdb-tv.md](docs/plugins/metadata/tmdb-tv.md) |
| **TheTVDB v4** (TV & Anime) | `builtin.metadata.tvdb_v4` | `tv` | API Key (+ opt. PIN) | [docs/plugins/metadata/tvdb-v4.md](docs/plugins/metadata/tvdb-v4.md) |
| **MusicBrainz** | `musicbrainz` | `music` | Zero-Key | [docs/plugins/metadata/musicbrainz.md](docs/plugins/metadata/musicbrainz.md) |
| **OpenLibrary** | `books.openlibrary` | `books` | Zero-Key | [docs/plugins/metadata/openlibrary.md](docs/plugins/metadata/openlibrary.md) |
| **Google Books** | `books.googlebooks` | `books` | Zero-Key (opt. key) | [docs/plugins/metadata/google-books.md](docs/plugins/metadata/google-books.md) |
| **Hardcover** | `books.hardcover` | `books` | Bearer Token | [docs/plugins/metadata/hardcover.md](docs/plugins/metadata/hardcover.md) |

### Notifications & Media Server Refresh Hooks

#### Read-Only Media Server Refresh Plugins

| Plugin | Plugin ID | Target Server | Configuration Guide |
| :--- | :--- | :--- | :--- |
| **Plex Media Server** | `notifications.plex` | Plex (targeted section/path scan) | [docs/plugins/notifications/plex.md](docs/plugins/notifications/plex.md) |
| **Jellyfin / Emby** | `notifications.jellyfin_emby` | Jellyfin or Emby (`/Library/Media/Updated`) | [docs/plugins/notifications/jellyfin-emby.md](docs/plugins/notifications/jellyfin-emby.md) |
| **Navidrome** | `notifications.navidrome` | Navidrome (Subsonic `startScan`) | [docs/plugins/notifications/navidrome.md](docs/plugins/notifications/navidrome.md) |
| **Audiobookshelf** | `notifications.audiobookshelf` | Audiobookshelf (library scan) | [docs/plugins/notifications/audiobookshelf.md](docs/plugins/notifications/audiobookshelf.md) |
| **Kavita** | `notifications.kavita` | Kavita (targeted folder / library scan) | [docs/plugins/notifications/kavita.md](docs/plugins/notifications/kavita.md) |
| **Komga** | `notifications.komga` | Komga (library scan) | [docs/plugins/notifications/komga.md](docs/plugins/notifications/komga.md) |

#### Alerting & Automation Plugins

| Plugin | Plugin ID | Transport | Configuration Guide |
| :--- | :--- | :--- | :--- |
| **Generic HTTP Webhook** | `notifications.webhook` | HTTP(S) JSON + optional HMAC-SHA256 | [docs/plugins/notifications/webhook.md](docs/plugins/notifications/webhook.md) |
| **Discord** | `notifications.discord` | Discord Channel Webhook Embeds | [docs/plugins/notifications/discord.md](docs/plugins/notifications/discord.md) |
| **Ntfy** | `notifications.ntfy` | Ntfy Push Topics | [docs/plugins/notifications/ntfy.md](docs/plugins/notifications/ntfy.md) |
| **Gotify** | `notifications.gotify` | Gotify Push Server | [docs/plugins/notifications/gotify.md](docs/plugins/notifications/gotify.md) |
| **SMTP Email** | `notifications.smtp` | SMTP (STARTTLS / SSL / Relay) | [docs/plugins/notifications/smtp.md](docs/plugins/notifications/smtp.md) |
| **Telegram** | `notifications.telegram` | Bot API Alerts + Slash Commands (Polling/Webhook) | [docs/plugins/notifications/telegram.md](docs/plugins/notifications/telegram.md) |
| **WhatsApp** | `notifications.whatsapp` | Meta Cloud API & WAHA / Evolution / Generic Bridge | [docs/plugins/notifications/whatsapp.md](docs/plugins/notifications/whatsapp.md) |
| **IRC** | `notifications.irc` | Direct TLS/SASL/NickServ Alerts & Bot Commands | [docs/plugins/notifications/irc.md](docs/plugins/notifications/irc.md) |
| **Media-Cron Push Trigger** | `notifications.media_cron` | Signed Webhook / Local CLI Wake-Up ([Integration Guide](docs/integrations/media-cron.md)) | [docs/plugins/notifications/media-cron.md](docs/plugins/notifications/media-cron.md) |
| **Custom Script** | `notifications.custom_script` | Local Exec (`shell=False`, admin opt-in) | [docs/plugins/notifications/custom-script.md](docs/plugins/notifications/custom-script.md) |

### Task Queue Backends

| Plugin | Plugin ID | Backend Name | Configuration Guide |
| :--- | :--- | :--- | :--- |
| **Redis Task Queue** | `task_queues.redis` | `redis` | [docs/plugins/task-queues/redis.md](docs/plugins/task-queues/redis.md) |

### Custom Plugin SDK

Build third-party indexers, download clients, metadata providers, notification hooks, or external task queue backends using Python entry points (`media_harvester.plugins`) or local drop-in plugins:

- **SDK Documentation**: [`docs/plugin-sdk.md`](docs/plugin-sdk.md)
- **Runnable Examples**: [`examples/plugins/`](examples/plugins/) (`custom_transmission_client.py`, `custom_site_indexer.py`, `sample_download_client.py`, `sample_indexer.py`)

---

## Quick Start

### 1. Python / CLI

```bash
pip install media-harvester

# Single dedicated domain (SQLite WAL zero-config)
HARVESTER_ENABLED_MEDIA_TYPES=movies media-harvester serve

# Combined multi-media instance
HARVESTER_ENABLED_MEDIA_TYPES=movies,audiobooks,tv,music,books media-harvester serve --port 8989
```

Open `http://localhost:8989` to access the web UI, or inspect the interactive OpenAPI schema at `http://localhost:8989/docs`.

### 2. Docker Compose Reference Topologies

Four production-ready stacks are included under [`deploy/compose/`](deploy/compose/):

| Topology | Directory | Description |
| :--- | :--- | :--- |
| **Single Dedicated Media** | [`deploy/compose/single-media/`](deploy/compose/single-media/docker-compose.yml) | Minimal single-domain SQLite container (`movies`) with `/healthz` & `/readyz` probes |
| **Combined Homelab** | [`deploy/compose/combined-homelab/`](deploy/compose/combined-homelab/docker-compose.yml) | All 5 domains (`movies,audiobooks,tv,music,books`) in one container with PostgreSQL 16 |
| **5-Instance Dedicated Fleet** | [`deploy/compose/fleet-5-instances/`](deploy/compose/fleet-5-instances/docker-compose.yml) | 5 isolated domain instances sharing one PostgreSQL 16 DB via `db_schema` isolation, [`shared-infra.yaml`](deploy/compose/fleet-5-instances/shared-infra.yaml) Config Sync, Peer Switcher, and [`Caddyfile`](deploy/compose/fleet-5-instances/Caddyfile) reverse proxy |
| **Split Web + Workers + Redis** | [`deploy/compose/split-web-worker-redis/`](deploy/compose/split-web-worker-redis/docker-compose.yml) | Horizontally scaled `web` + 2x `worker` replicas on PostgreSQL 16 + Redis task queue + Prometheus `/metrics` |

Example launch:

```bash
docker compose -f deploy/compose/combined-homelab/docker-compose.yml up -d
```

### 3. Kubernetes Helm Chart

Install directly from GHCR or from the local chart directory ([`charts/media-harvester/README.md`](charts/media-harvester/README.md)):

```bash
helm install media-harvester oci://ghcr.io/pirish/charts/media-harvester \
  --namespace media --create-namespace
```

The chart supports all configuration modes (`values.yaml`, user-provided YAML/TOML ConfigMap, or `HARVESTER_*` environment ConfigMap), split `web` + `worker` deployments, HPA/PDB, PostgreSQL schema isolation, Kubernetes `Secret` storage for `databaseUrl` and `taskQueueRedisUrl`, and `/healthz` + `/readyz` probes.

---

## Multi-Instance Fleet Federation & Shared Config Sync

When running dedicated instances per media type (or dual instances like `movies-hd` and `movies-4k`), Media Harvester eliminates repetitive manual configuration:

- **Shared Declarative Config Sync (`HARVESTER_SHARED_CONFIG_SOURCE`)**: Point every instance at a shared YAML/JSON manifest (local volume mount or read-only HTTP URL) describing Download Clients, Indexers, Remote Path Mappings, and Notification Targets.
  - **Secret Substitution**: Supports `${ENV_VAR}` and allowlist-sandboxed `file:///run/secrets/...` (`HARVESTER_SYNC_SECRET_ALLOWED_DIRS`), blocking path traversal and symlink escapes.
  - **Local Override Preservation**: Synced connection credentials and URLs are write-protected (`409 Conflict` with `"Managed by Shared Sync"` badges in the UI), while per-instance categories (`category_*`), priorities, and tags remain editable locally and survive re-syncs.
  - **Safe Removal Policy**: Defaults to `on_missing: disable` (preserving history/local state), with opt-in `detach` or `delete`.
  - **Disabled-Domain Filtering**: Entries scoped to disabled media types are skipped cleanly.
- **Non-Blocking Cross-Instance Peer Switcher (`HARVESTER_PEER_INSTANCES`)**: Configure peer URLs to render a header dropdown with domain accents and cached server-side health indicators (`healthy`, `degraded`, `unreachable`) polled against unauthenticated `/readyz` & `/healthz` endpoints—with zero cross-instance credentials and zero blocking if a peer goes offline.

---

## Horizontal Scaling & Observability

- **Process Roles (`HARVESTER_PROCESS_ROLE`)**:
  - `all` *(default)* — Runs HTTP API/SPA and background `TaskRunner` in one process.
  - `web` — Serves HTTP API, WebSocket/SSE updates, and SPA without running background polling loops.
  - `worker` (or `media-harvester worker`) — Runs the distributed `TaskRunner` worker loop alongside lightweight `/healthz`, `/readyz`, and `/metrics` endpoints.
- **Task Queue Backends (`HARVESTER_TASK_QUEUE_BACKEND`)**:
  - `database` *(default)* — Zero-broker queue backed by SQLite WAL or PostgreSQL 16+ (`SELECT ... FOR UPDATE SKIP LOCKED`).
  - `redis` — Built-in [`RedisTaskQueuePlugin`](docs/plugins/task-queues/redis.md) using instance-namespaced Redis lists and atomic `SET NX EX` worker leases.
- **Health Probes & Prometheus Metrics**:
  - `GET /healthz` — Unauthenticated liveness probe (`200 OK` with `instance_id`, `process_role`, `uptime_seconds`).
  - `GET /readyz` — Unauthenticated readiness probe verifying database connectivity and active task queue backend (`503 Service Unavailable` when degraded).
  - `GET /metrics` — Opt-in Prometheus exposition (`HARVESTER_METRICS_ENABLED=true`). Authenticated by default (requires admin session or `X-Api-Key`), with explicit `HARVESTER_METRICS_PUBLIC=true` opt-in for trusted internal scraper networks. Exports per-instance HTTP latency/counts, download queue depth, task queue depth, plugin circuit-breaker states, sync status, and peer health with zero secrets.

---

## Configuration Reference

Configuration follows strict precedence: **CLI flags > Environment variables (`HARVESTER_*`) > Config file (`.yaml`/`.toml`) > Defaults**.

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `HARVESTER_ENABLED_MEDIA_TYPES` | *(required)* | Comma-separated domains: `movies`, `audiobooks`, `tv`, `music`, `books`. |
| `HARVESTER_INSTANCE_ID` | `default` | Unique slug (`^[a-z0-9][a-z0-9_-]{0,63}$`) isolating logs, Redis keys, and peer dedup. |
| `HARVESTER_INSTANCE_NAME` | `Media Harvester` | Display name shown in UI header and peer switchers. |
| `HARVESTER_PROCESS_ROLE` | `all` | Runtime role: `all`, `web`, or `worker`. |
| `HARVESTER_HOST` / `HARVESTER_PORT` | `0.0.0.0` / `8989` | Bind address and port. |
| `HARVESTER_DATA_DIR` | `./data` | Persistent data directory (SQLite DB, internal artwork cache, local secrets). |
| `HARVESTER_DATABASE_URL` | *(SQLite in `data_dir`)* | Optional PostgreSQL 16+ async URL (`postgresql+asyncpg://...`). |
| `HARVESTER_DB_SCHEMA` | `null` | Optional PostgreSQL schema name for multi-instance single-DB isolation. |
| `HARVESTER_SECRET_KEY` | *(auto-generated)* | Fernet master key for encrypting stored plugin credentials. |
| `HARVESTER_AUTH_MODE` | `forms` | Auth mode: `forms`, `basic`, `external`, `oidc`, or `none`. |
| `HARVESTER_AUTH_RBAC_ENABLED` | `false` | Enables granular `admin`, `curator`, and `readonly` roles + per-domain scopes. |
| `HARVESTER_TASK_QUEUE_BACKEND` | `database` | Task queue backend: `database` or `redis`. |
| `HARVESTER_TASK_QUEUE_REDIS_URL` | `null` | Redis connection URL when `task_queue_backend=redis`. |
| `HARVESTER_SHARED_CONFIG_SOURCE` | `null` | Path or read-only HTTP(S) URL to `shared-infra.yaml`. |
| `HARVESTER_SYNC_SECRET_ALLOWED_DIRS` | `["/run/secrets"]` | Allowlisted directories for `file://` secrets in shared manifests (`<data_dir>/secrets` always appended). |
| `HARVESTER_PEER_INSTANCES` | `[]` | JSON list of peer instances (`[{"instance_id","name","url","media_types"}]`). |
| `HARVESTER_ALLOW_CUSTOM_SCRIPTS` | `false` | Explicit boot opt-in required to enable `notifications.custom_script`. |
| `HARVESTER_METRICS_ENABLED` | `false` | Enables Prometheus `/metrics` endpoint. |
| `HARVESTER_METRICS_PUBLIC` | `false` | Allows unauthenticated scraping of `/metrics` (requires `metrics_enabled=true`). |
| `HARVESTER_LOG_FORMAT` / `HARVESTER_LOG_LEVEL` | `console` / `INFO` | Structured logging format (`console` or `json`) and level (`DEBUG`–`ERROR`). |

---

## CLI Reference

```bash
# Start full server or specific role
media-harvester serve --media-types movies,tv --port 8989
media-harvester serve --config /etc/media-harvester/config.yaml --role web

# Start dedicated background worker (serves /healthz, /readyz, /metrics + TaskRunner)
media-harvester worker --media-types movies

# Database migrations & config validation
media-harvester db migrate --media-types movies,music
media-harvester config validate --config /etc/media-harvester/config.yaml
```

---

## Authentication & RBAC

Media Harvester supports five authentication modes (`HARVESTER_AUTH_MODE`) plus scoped API keys (`X-Api-Key`):

- `forms` *(default)* — Built-in Argon2id local user login with secure HTTP-only session cookies.
- `basic` — HTTP Basic Authentication.
- `external` — Reverse-proxy SSO header trust (Authelia, Authentik, Traefik ForwardAuth via `HARVESTER_AUTH_EXTERNAL_HEADER` & `HARVESTER_AUTH_EXTERNAL_GROUPS_HEADER`).
- `oidc` — OpenID Connect / OAuth2 with group-to-role RBAC mappings (`HARVESTER_AUTH_OIDC_*`).
- `none` — Local/trusted network mode (no login prompt).

---

## Local Development & Verification

### Prerequisites

- Python **3.12+** and [`uv`](https://docs.astral.sh/uv/)
- Node.js **20+** and `npm`
- Optional: `helm` 3.x (for chart validation)

### Setup & Quality Gates

```bash
# 1. Install backend dependencies & pre-commit hooks
uv sync --extra dev
uv run pre-commit install

# 2. Backend lint, strict typecheck, and test suite
uv run ruff check src tests examples scripts
uv run mypy src tests examples
uv run pytest -q

# 2b. Optional: run the live PostgreSQL 16 & Redis 7 migration/queue tests (Podman or Docker)
podman compose -f docker-compose.test.yml up -d
HARVESTER_TEST_POSTGRES_URL="postgresql+asyncpg://harvester:harvester@127.0.0.1:55432/harvester_test" \
  HARVESTER_TEST_REDIS_URL="redis://127.0.0.1:56379/15" \
  uv run pytest -q
podman compose -f docker-compose.test.yml down -v

# 3. Frontend typecheck, unit tests, and production bundle
cd frontend
npm ci
npx tsc --noEmit
npm test -- --run
npm run build
cd ..

# 4. Kubernetes Helm chart lint
helm lint --strict charts/media-harvester
```
