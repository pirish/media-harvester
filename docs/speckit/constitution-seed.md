# Media Harvester — Project Constitution (Seed for `/speckit.constitution`)

> **Usage**: Feed this document into `/speckit.constitution` after running `specify init` to generate `.specify/memory/constitution.md`.

---

## Core Principles

### Principle I: Strict Download Delegation (Zero Direct Transfers)
Media Harvester MUST NEVER download media payloads directly over BitTorrent, NNTP/Usenet, or direct file-transfer protocols. Its responsibility ends at discovering releases, evaluating quality/rules, retrieving small metadata descriptors (`.torrent` files, magnet URIs, `.nzb` payloads, or indexer download URLs), queuing those jobs into external dedicated download clients (e.g., qBittorrent, SABnzbd), tracking client status, and importing completed local files. Any feature, plugin, or PR that embeds a BitTorrent client or NNTP binary downloader violates this constitution and MUST be rejected.

### Principle II: Strict File-Organization Boundary (Downstream Apps Own Library Metadata)
Media Harvester's post-download scope is strictly **file validation, hardlinking/atomic moving, and clean folder/filename organization** into per-media-type root folders. Media Harvester MUST NOT write sidecar metadata files (`.nfo`, `metadata.opf`, `metadata.json`, artwork exports into media folders), rewrite embedded audio/ebook tags, or directly mutate external application databases (such as Calibre DB). Downstream media players and library managers (Plex, Jellyfin, Emby, Navidrome, Calibre, Kavita, Komga, Audiobookshelf) own all library metadata and playback state; Media Harvester may only inspect media files **read-only** for import validation and optionally send lightweight, read-only "trigger library scan" notifications.

### Principle III: Composable Instance Isolation & Scalability
Every media domain (`movies`, `audiobooks`, `tv`, `music`, `books`) MUST be implemented as a self-contained, toggleable module. The runtime MUST support booting with:
1. A **single media type** as a dedicated, lightweight instance;
2. **Multiple independent instances** (one dedicated instance per media type, or multiple instances of the same type) operating concurrently with optional declarative shared config sync for common clients/indexers; or
3. A **combined multi-media instance** enabling any subset or all five media types.

Disabled media types MUST NOT mount HTTP/API routes, render UI navigation entries, register background jobs, or allocate domain-specific runtime resources. Adding or removing an enabled media type MUST require configuration changes only—never code changes.

### Principle IV: Dedicated Domain Interfaces & Isolated Settings
Shared infrastructure MUST NEVER force a lowest-common-denominator user experience or shared configuration across media types. Each enabled media type MUST expose:
- Its own dedicated, lazy-loaded React/TypeScript UI workspace, route namespace, distinct visual accent/branding, terminology, and views tailored to its domain hierarchy;
- Its own isolated configuration scope for root folders, quality definitions, quality profiles, custom formats/release rules, naming templates, metadata preferences, download client categories, and indexer category mappings.

### Principle V: Plugin-First Extensibility & Fault Isolation
External integrations—specifically **Indexers (Torrent & Usenet websites)**, **Download Clients**, **Metadata Providers**, **Notifications/Scan Hooks**, and **Pluggable Infrastructure Backends** (Task Queues, Auth Providers, optional API Compatibility Shims)—MUST be implemented through versioned, typed plugin interfaces. Built-in integrations (qBittorrent, SABnzbd, Torznab, Newznab, etc.) MUST consume the exact same public plugin API as third-party plugins.
- Plugins MUST declare their configuration schema declaratively (JSON Schema / Pydantic model) so the UI renders settings forms and validation dynamically without hardcoded per-plugin frontend code.
- Plugins MUST be discovered dynamically via standard Python package entry points (`importlib.metadata`) AND an optional local drop-in plugin directory (`<data_dir>/plugins/`).
- Plugin execution MUST be isolated with enforced timeouts, rate-limit handling, structured error capture, and automatic circuit-breaking so a failing plugin can never crash the host server or block other plugins.

### Principle VI: Non-Destructive, Deterministic Library File Operations
File operations against user media libraries MUST prioritize data safety and seeding integrity:
- Torrent imports MUST default to **hardlinks** (falling back to copy when cross-filesystem) so active seeding in clients like qBittorrent is never broken.
- Usenet imports MUST support atomic moves (or copy + verify + cleanup across filesystems).
- Existing library files MUST NEVER be silently overwritten without an explicit upgrade decision logged in History and optional preservation in a configurable recycle bin.
- Remote Path Mappings MUST be supported cleanly to translate container/remote download client paths to local host paths without modifying client configuration.

### Principle VII: Pythonic Async-First Core, Strong Typing & Contract-First Testing
The backend MUST be written in modern Python (3.12+) with strict static typing (`mypy`/`pyright` clean), Pydantic v2 validation, and non-blocking async I/O. Blocking filesystem or CPU-heavy operations (e.g., audio/video header inspection) MUST run in bounded worker threads/executors. Every feature MUST ship with:
- Clean versioned REST APIs under `/api/v1/` (OpenAPI 3.1 auto-generated), keeping core APIs clean while allowing an optional `*arr v3` compatibility shim as a separate post-MVP plugin/module;
- **Unit tests** (including golden-corpus parser fixtures per media type), **Contract tests** for every built-in plugin using mocked HTTP fixtures, and **Integration tests** validating instance-mode isolation, SQLite + PostgreSQL migrations, and end-to-end grab-to-import flows.

---

## Technical & Operational Standards

### Security, Authentication & Privacy
- API keys, indexer credentials, download client passwords, and OIDC secrets MUST be redacted from all logs, health reports, and API responses (write-only masked fields in UI/API).
- Optional encryption-at-rest for stored credentials via a configurable secret key.
- Default pragmatic authentication supporting `none` (trusted reverse proxy), `basic`, `forms`, and `external` proxy headers alongside always-on rotatable `X-Api-Key` headers—built on a clean **RBAC + OIDC/OAuth2-capable** auth architecture so multi-user role-based access (`admin`, `curator`, `readonly`, scoped per media type) can be enabled without architectural rewrites.

### Data Persistence, Queueing & Observability
- Dual relational storage via SQLAlchemy 2.x async + Alembic: **SQLite (WAL mode)** for zero-dependency single/homelab deployments and **PostgreSQL** (with optional per-instance schema isolation) for fleets and high-concurrency workloads.
- Pluggable `TaskQueueBackend` abstraction: zero-dependency DB-backed async scheduler/queue by default (supporting both single-process and PostgreSQL `SKIP LOCKED` split `web`/`worker`), with clean support for external broker backends (Redis/RabbitMQ via Taskiq/Celery).
- Structured JSON/console logging with secret redaction and correlation IDs, System Health Check engine, and immutable History/Blocklist audit trails.

---

## Governance

- Every feature specification (`spec.md`) and implementation plan (`plan.md`) MUST pass a **Constitution Check** explicitly verifying compliance with Principles I–VII.
- Any deviation MUST be documented in `plan.md` under a `Complexity / Exception Tracking` table with a clear tracking spec reference.
- Amendments to this Constitution require an explicit version increment and documented rationale before dependent plans are revised.
