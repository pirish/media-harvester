# Media Harvester — Product Plan & Spec Kit Roadmap

> **Role**: Senior Product Owner  
> **Target Tooling**: GitHub Spec Kit (`specify` CLI v0.16+ / `/speckit.*` workflow)  
> **Project Codename**: `media-harvester`  
> **Language & Paradigm**: Python 3.12+ (async-first, modular, plugin-driven) + React/TypeScript SPA

---

## 1. Product Vision & Executive Summary

**Media Harvester** is a modern, Python-native reimplementation of the `*arr` media automation ecosystem (Radarr, Sonarr, Lidarr, Readarr) unified under a single modular architecture while preserving **dedicated, domain-specific user interfaces and isolated settings** for five media types:

1. **Movies** *(M1 Priority)*
2. **Audiobooks** *(M1 Priority)*
3. **TV Series**
4. **Music**
5. **Books (eBooks)**

Media Harvester automates discovery, release evaluation, download queuing, and clean file organization across **both Torrent and Usenet** ecosystems—while **strictly delegating all actual file transfers** to external dedicated download clients (**qBittorrent** and **SABnzbd** out of the box) and **leaving all downstream media library metadata & playback management** to dedicated media servers (Plex, Jellyfin, Emby, Navidrome, Calibre, Kavita, Audiobookshelf).

Unlike monolithic or copy-pasted codebases, Media Harvester is architected from day one around two foundational pillars:
- **Pluggable Extensibility**: Indexer websites, download clients, metadata providers, notification targets, task queue backends, and auth providers are first-class plugins loaded via standardized contracts.
- **Composable Instance Scalability**: The same codebase runs as a **dedicated single-media-type instance** (e.g., an Audiobooks-only container), a **fleet of dedicated per-media-type instances** (with optional declarative shared config sync for clients/indexers), or a **combined multi-media instance** for lightweight homelabs—without sacrificing per-media-type UI or settings isolation.

---

## 2. Target User Personas

| Persona | Profile | Primary Goals | Key Pain Points Today |
| :--- | :--- | :--- | :--- |
| **Homelab Curator** | Runs 1–5 media libraries on a home server or NAS | Reliable automation across movies, audiobooks, TV, music, and books with minimal overhead | Managing 5 separate `.NET` forks with inconsistent UX, duplicated client configs, and weak audiobook support |
| **Scale-Out Operator** | Runs large libraries across Docker/K8s | Isolate heavy media workloads into dedicated instances with independent scaling, PostgreSQL/external broker support, and RBAC | Monolithic single-process bottlenecks, SQLite lock contention, inability to scale one media domain independently |
| **Plugin Developer** | Community contributor adding a tracker, custom indexer, or client (Transmission, Deluge, NZBGet) | Write and distribute a clean Python package without forking core server code | Compiled C# forks, undocumented internal APIs, lack of declarative config UI generation |

---

## 3. Core Product Principles & Non-Negotiable Boundaries

1. **No Direct Downloading (Strict Delegation)**: Media Harvester searches indexers, evaluates candidates, and submits grabs (`.nzb`, `.torrent`, magnet links, or URLs) to external download clients. It **never** implements a BitTorrent swarm client or NNTP binary downloader.
2. **Strict File-Acquisition & Organization Boundary**: Media Harvester hardlinks/moves and renames completed media files into clean per-media-type root folders. It **never** writes sidecar metadata files (`.nfo`, `metadata.opf`, `metadata.json`, artwork exports), rewrites embedded audio/ebook tags, or mutates downstream databases (e.g., Calibre DB). Downstream media servers own all library metadata; Media Harvester optionally sends lightweight read-only "trigger library scan" pings (`011`).
3. **Dedicated Domain UX & Settings per Media Type**: Movies, Audiobooks, TV, Music, and Books each have tailored domain models, dedicated React workspace modules with distinct visual accents/navigation, and independent settings (root folders, quality profiles, custom formats, naming templates, client categories, indexer categories).
4. **Composable Instance Topology**: Enabled media types are configured at boot (`HARVESTER_ENABLED_MEDIA_TYPES`). Disabled media types do not mount routes, UI navigation, database migrations/workers, or scheduled jobs.
5. **Pluggable by Default**: Built-in integrations (qBittorrent, SABnzbd, Torznab, Newznab, TMDB, Audnexus, TVDB, MusicBrainz, OpenLibrary) use the **exact same public plugin contracts** available to third-party Python plugins.

---

## 4. Locked Product & Architectural Decisions

All major architectural forks have been resolved and locked in for `/speckit.constitution` and `/speckit.plan`:

| # | Decision Area | Locked Choice | Impacts |
| :--- | :--- | :--- | :--- |
| **D1** | **Deployment Topology** | All three modes from one codebase: single-media dedicated instance, multi-instance fleet (one per media type) with optional declarative shared config sync for clients/indexers, and combined homelab mode. | `001`, `012` |
| **D2** | **Database Backend** | Dual backend via SQLAlchemy 2.x async + Alembic: **SQLite (WAL mode)** as zero-config default, and **PostgreSQL** (with per-instance schema isolation) for fleets and heavy workloads. | `001`, `012` |
| **D3** | **Background Jobs & Workers** | Built-in async scheduler + DB-backed job queue (`SKIP LOCKED` split `web`/`worker` on Postgres) as zero-dependency default, **behind a pluggable `TaskQueueBackend` interface** that also supports external brokers (Redis/RabbitMQ via Taskiq/Celery). | `001`, `012` |
| **D4** | **Web Frontend** | **React + TypeScript + Vite SPA** served by FastAPI, with lazy-loaded per-media-type workspace modules and distinct per-media color accents/navigation. | `001`, `002`, `006`–`010` |
| **D5** | **Authentication & RBAC** | Pragmatic `*arr`-style defaults (`forms`, `basic`, `external` reverse-proxy header, or `none` for trusted LAN + always-on rotatable API key), **built on a pluggable Auth/RBAC foundation** supporting optional multi-user accounts, OIDC/OAuth2, and per-media-type roles (`admin`, `curator`, `readonly`). | `001`, `012` |
| **D6** | **Plugin Loading & Isolation** | Trusted local Python plugins discovered via `importlib.metadata` entry points **and** a drop-in `<data_dir>/plugins/` directory, with typed contracts, JSON-Schema dynamic UI forms, timeouts, rate limiting, and circuit breakers. | `002`, `003`, `004`, `011` |
| **D7** | **External API Interop** | Clean native `/api/v1/` REST API for v1 (works immediately with Prowlarr/Jackett via Torznab/Newznab), with an extension point for an optional `*arr v3` API compatibility shim as a post-MVP module/plugin (for Overseerr/Jellyseerr/Prowlarr app-sync). | `001`, `002` |
| **D8** | **Metadata Providers** | Direct pluggable providers with local caching & rate limiting: zero-key open defaults (MusicBrainz, OpenLibrary, Audnexus) and user-supplied API keys where required (TMDB, TVDB, Hardcover). | `006`–`010` |
| **D9** | **Post-Download Scope** | Full `*arr` file import & folder/file renaming (hardlink-first for torrents, atomic move for usenet, recycle bin on upgrades), **strictly omitting** sidecar metadata writes (`.nfo`/`.opf`/`metadata.json`/tag-rewriting/Calibre-DB writes). | `005`–`010` |
| **D10** | **Notifications & Hooks** | Keep `011` supporting both messaging/webhooks (Discord, Ntfy, Generic Webhook, Email) and lightweight read-only "trigger library scan" hooks (Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita). | `011` |
| **D11** | **M1 Initial Priority** | Built-in qBittorrent, SABnzbd, Torznab, Newznab + **Movies (`006`) and Audiobooks (`007`)** as the initial M1 vertical slices, validating two distinct media domains end-to-end before expanding to TV, Music, and Books. | `006`, `007` |

---

## 5. Phased Delivery Roadmap & Spec Kit Feature Sequence

Media Harvester is decomposed into **12 cohesive, dependency-ordered feature specifications** grouped into **4 milestones**. Delivering both **Movies** and **Audiobooks** in Milestone 1 immediately proves single-file video vs. single/multi-file audio parsing, per-media UI/settings isolation, and dual-instance fleet operation.

### Feature Dependency Graph

```mermaid
flowchart TD
    F001["001: Core Platform & Instance Runtime"]
    F002["002: Plugin Architecture & Registry"]
    F003["003: Indexer Framework (Torznab/Newznab)"]
    F004["004: Download Client Orchestration (qBit/SAB)"]
    F005["005: Decision Engine & Import Pipeline"]
    F006["006: Media — Movies (M1 Priority)"]
    F007["007: Media — Audiobooks (M1 Priority)"]
    F008["008: Media — TV Series"]
    F009["009: Media — Music"]
    F010["010: Media — Books (eBooks)"]
    F011["011: Notifications & Scan Hooks"]
    F012["012: Multi-Instance Fleet & Scaling"]

    F001 --> F002
    F002 --> F003
    F002 --> F004
    F003 --> F005
    F004 --> F005

    F005 --> F006
    F005 --> F007
    F005 --> F008
    F005 --> F009
    F005 --> F010
    F005 --> F011

    F001 --> F012
    F004 --> F012
    F006 --> F012
    F007 --> F012
```

### Milestone & Feature Catalog

| Milestone | Spec ID | Feature Specification | Value Delivered | Parallelizable After |
| :--- | :--- | :--- | :--- | :--- |
| **M1: Foundation & Dual-Media MVP (Movies + Audiobooks)** | `001` | [001-core-platform-and-instance-runtime.md](docs/speckit/specs/001-core-platform-and-instance-runtime.md) | Composable single/multi-instance runtime, SQLite+Postgres, pluggable task queue, pragmatic auth + optional RBAC/OIDC, React/TS workspace shell | — |
| | `002` | [002-plugin-architecture-and-registry.md](docs/speckit/specs/002-plugin-architecture-and-registry.md) | Typed plugin contracts, entry-point & drop-in dir discovery, JSON-Schema dynamic settings UI, timeouts/rate-limit/circuit-breaker isolation | `001` |
| | `003` | [003-indexer-framework-torznab-newznab.md](docs/speckit/specs/003-indexer-framework-torznab-newznab.md) | Torznab & Newznab built-in plugins, custom site plugin SDK, RSS sync, concurrent automatic & interactive search | `002` |
| | `004` | [004-download-client-orchestration.md](docs/speckit/specs/004-download-client-orchestration.md) | qBittorrent & SABnzbd built-in plugins, delegation-only queue, per-media categories, remote path mapping, delay profiles, blocklist & auto-retry | `002` (parallel w/ `003`) |
| | `005` | [005-decision-engine-and-import-pipeline.md](docs/speckit/specs/005-decision-engine-and-import-pipeline.md) | Per-media quality/custom-format profiles, explainable release ranking, hardlink/atomic-move file importer & naming engine, recycle bin, history | `003`, `004` |
| | `006` | [006-media-movies.md](docs/speckit/specs/006-media-movies.md) | **M1 Vertical Slice A**: Dedicated Movies UI & settings, TMDB metadata, collections, availability tracking, calendar, clean file import | `005` |
| | `007` | [007-media-audiobooks.md](docs/speckit/specs/007-media-audiobooks.md) | **M1 Vertical Slice B**: Dedicated Audiobooks UI & settings, narrator/duration/abridgment metadata, single M4B & multi-file MP3/FLAC sets, duration verification | `005` (parallel w/ `006`) |
| **M2: Core Media Expansion & Notifications** | `008` | [008-media-tv-series.md](docs/speckit/specs/008-media-tv-series.md) | Dedicated TV Series UI & settings, Series/Season/Episode hierarchy, Standard/Daily/Anime numbering, season packs & multi-episode files | `005` |
| | `009` | [009-media-music.md](docs/speckit/specs/009-media-music.md) | Dedicated Music UI & settings, MusicBrainz metadata, Artist/Album/Track hierarchy, lossless/lossy profiles, read-only audio tag verification | `005` |
| | `011` | [011-notifications-and-media-server-hooks.md](docs/speckit/specs/011-notifications-and-media-server-hooks.md) | Messaging/webhooks (Discord, Ntfy, Webhook, Email) & debounced read-only library scan pings (Plex, Jellyfin/Emby, Navidrome, Audiobookshelf, Kavita) | `005` |
| **M3: Reading Media** | `010` | [010-media-books.md](docs/speckit/specs/010-media-books.md) | Dedicated Books (eBook) UI & settings, OpenLibrary/Hardcover metadata, Author/Book/Edition/Series, EPUB/AZW3/MOBI/PDF/CBZ validation & clean file import | `005` |
| **M4: Production Fleet & Horizontal Scale** | `012` | [012-multi-instance-federation-and-scaling.md](docs/speckit/specs/012-multi-instance-federation-and-scaling.md) | Dedicated 5-instance fleet deployment, declarative shared config sync, cross-instance peer switcher, split `web`/`worker` (Postgres `SKIP LOCKED` + external broker), Prometheus metrics | `001`, `004`, `006`, `007` |

---

## 6. How to Consume This Plan with Spec Kit

All files in `docs/speckit/` sit outside `.specify/` and `specs/` so initializing Spec Kit will never overwrite them.

### Step 1: Initialize Spec Kit in This Repository
```bash
specify init . --ai <your-agent>   # e.g., claude, copilot, cursor, gemini
```

### Step 2: Establish the Project Constitution (Run Once)
Run `/speckit.constitution` and pass [constitution-seed.md](docs/speckit/constitution-seed.md) as the input prompt.

### Step 3: Execute Features Sequentially (or in Parallel Branches After `005`)
For each feature `NNN` in order (`001` through `012`):

1. **Specify**: Run `/speckit.specify` using `docs/speckit/specs/NNN-*.md` (everything **above** `## Technical Plan Hints`).
2. **Clarify** *(optional spot-check)*: Run `/speckit.clarify` to verify any edge cases specific to that feature.
3. **Plan**: Run `/speckit.plan` feeding the `## Technical Plan Hints (For /speckit.plan)` section from `docs/speckit/specs/NNN-*.md`.
4. **Tasks & Analyze**: Run `/speckit.tasks`, then `/speckit.analyze` to verify zero constitution violations and full requirement coverage.
5. **Implement**: Run `/speckit.implement` to build and test step-by-step.

---

## 7. Top Risks & Mitigations

| Risk | Severity | Impact | Mitigation Built into Specs |
| :--- | :--- | :--- | :--- |
| **Lowest-Common-Denominator UX** | High | Users reject a generic UI that misses domain nuances (audiobook narrators/chapters, anime numbering, movie editions) | Constitution Principle IV + separate lazy-loaded React workspaces with distinct visual accents & isolated settings (`001`, `006`–`010`) |
| **Release Parsing Accuracy Across 5 Domains** | High | Wrong matches or cross-domain grabs (e.g., eBook grabbed by Audiobooks) | Domain-specific parser hooks + explicit cross-domain rejection rules + golden-corpus regression suites (`005`–`010`) |
| **Data Loss / Broken Seeding During Import** | Critical | Moving active torrent files breaks seeding; destructive overwrites lose rare media | Constitution Principle VI: hardlink-first for torrents, atomic moves, recycle bin preservation, pre-import integrity/duration checks (`005`, `007`) |
| **Plugin Instability Crashing Host** | High | A buggy scraper or client plugin takes down all automation | Isolated plugin execution wrappers, strict timeouts, rate-limiters, circuit breakers, and health alerts (`002`) |
| **Database / Worker Contention at Scale** | Medium | Heavy RSS sync + library scans stall UI on SQLite | Dual SQLite/PostgreSQL backend, dedicated per-media-type instances, and pluggable `TaskQueueBackend` (`SKIP LOCKED` + external broker option) (`001`, `012`) |
