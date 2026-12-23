<!--
Sync Impact Report
==================
- Version change: unversioned template -> 1.0.0 (Initial Ratification)
- Modified principles (template slots -> ratified principles):
  - Principle slot 1 -> I. Strict Download Delegation (Zero Direct Transfers)
  - Principle slot 2 -> II. Strict File-Organization Boundary (Downstream Apps Own Library Metadata)
  - Principle slot 3 -> III. Composable Instance Isolation & Scalability
  - Principle slot 4 -> IV. Dedicated Domain Interfaces & Isolated Settings
  - Principle slot 5 -> V. Plugin-First Extensibility & Fault Isolation
  - Added Principle 6 -> VI. Non-Destructive, Deterministic Library File Operations
  - Added Principle 7 -> VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing
- Added sections:
  - Technical & Operational Standards (Security, Authentication & Privacy; Data Persistence, Queueing & Observability; Web Frontend & Metadata Providers)
  - Development Workflow & Quality Gates
  - Governance (Amendment Procedure, Versioning Policy, Compliance Review)
- Removed sections: None
- Source inputs: docs/speckit/constitution-seed.md, PROJECT_PLAN.md
- Follow-up TODOs: None (all placeholders resolved)
-->

# Media Harvester Constitution

## Core Principles

### I. Strict Download Delegation (Zero Direct Transfers)

Media Harvester MUST NEVER download media payloads directly over BitTorrent, NNTP/Usenet, or direct file-transfer protocols. Its responsibility ends at discovering releases, evaluating quality and custom rules, retrieving small metadata descriptors (`.torrent` files, magnet URIs, `.nzb` payloads, or indexer download URLs), queuing jobs into external dedicated download clients (e.g., qBittorrent, SABnzbd), tracking client status, and importing completed local files. Any feature, plugin, or pull request that embeds a BitTorrent client or NNTP binary downloader violates this constitution and MUST be rejected.

**Rationale**: Delegating transfers keeps Media Harvester focused, lightweight, and legally/operationally decoupled from network-layer download engines that users already tune and secure independently.

### II. Strict File-Organization Boundary (Downstream Apps Own Library Metadata)

Media Harvester's post-download scope is strictly file validation, hardlinking or atomic moving, and clean folder/filename organization into per-media-type root folders. Media Harvester MUST NOT write sidecar metadata files (`.nfo`, `metadata.opf`, `metadata.json`, or artwork exports into media folders), rewrite embedded audio or ebook tags, or directly mutate external application databases (such as Calibre DB). Downstream media players and library managers (Plex, Jellyfin, Emby, Navidrome, Calibre, Kavita, Komga, Audiobookshelf) own all library metadata and playback state; Media Harvester MUST inspect media files read-only for import validation and MAY only send lightweight, read-only "trigger library scan" notifications.

**Rationale**: A strict organization boundary prevents conflicting metadata ownership, corrupted tags, and brittle coupling to third-party media server databases.

### III. Composable Instance Isolation & Scalability

Every media domain (`movies`, `audiobooks`, `tv`, `music`, `books`) MUST be implemented as a self-contained, toggleable module controlled by boot-time configuration (`HARVESTER_ENABLED_MEDIA_TYPES`). The runtime MUST support booting in three topologies from a single codebase:

1. A **single media type** as a dedicated, lightweight instance;
2. **Multiple independent instances** (one dedicated instance per media type, or multiple instances of the same type) operating concurrently with optional declarative shared configuration sync for common download clients and indexers; or
3. A **combined multi-media instance** enabling any subset or all five media types.

Disabled media types MUST NOT mount HTTP/API routes, render UI navigation entries, run domain migrations, register background jobs or workers, or allocate domain-specific runtime resources. Enabling or disabling a media type MUST require configuration changes only—never code changes.

**Rationale**: Users range from lightweight homelabs to scale-out multi-container fleets; composable isolation delivers zero-overhead single-domain deployments and horizontal scaling without maintaining forked codebases.

### IV. Dedicated Domain Interfaces & Isolated Settings

Shared infrastructure MUST NEVER force a lowest-common-denominator user experience or shared settings across media types. Each enabled media type MUST expose:

- Its own dedicated, lazy-loaded React/TypeScript UI workspace, route namespace, distinct visual accent and branding, domain-accurate terminology, and views tailored to its entity hierarchy;
- Its own isolated configuration scope for root folders, quality definitions, quality profiles, custom formats and release rules, naming templates, metadata preferences, download client categories, and indexer category mappings.

**Rationale**: Movies, Audiobooks, TV Series, Music, and Books have fundamentally different hierarchies, release semantics, and curation workflows; domain-specific UX and settings prevent cross-media leakage and misconfiguration.

### V. Plugin-First Extensibility & Fault Isolation

External integrations—specifically Indexers (Torrent and Usenet websites), Download Clients, Metadata Providers, Notifications/Scan Hooks, and Pluggable Infrastructure Backends (Task Queues, Auth Providers, and optional API Compatibility Shims)—MUST be implemented through versioned, typed plugin interfaces. Built-in integrations (qBittorrent, SABnzbd, Torznab, Newznab, TMDB, Audnexus, TVDB, MusicBrainz, OpenLibrary, etc.) MUST consume the exact same public plugin API as third-party plugins.

- Plugins MUST declare their configuration schema declaratively (JSON Schema / Pydantic v2 model) so the UI renders settings forms and validation dynamically without hardcoded per-plugin frontend code.
- Plugins MUST be discovered dynamically via standard Python package entry points (`importlib.metadata`) AND an optional local drop-in plugin directory (`<data_dir>/plugins/`).
- Plugin execution MUST be isolated with enforced timeouts, rate-limit handling, structured error capture, and automatic circuit-breaking so a failing plugin can never crash the host server or block other plugins.

**Rationale**: Dogfooding the public plugin contract guarantees third-party extensibility without forking core code, while runtime fault isolation protects automation reliability from unstable trackers or clients.

### VI. Non-Destructive, Deterministic Library File Operations

File operations against user media libraries MUST prioritize data safety, determinism, and seeding integrity:

- Torrent imports MUST default to hardlinks (falling back to copy when crossing filesystem boundaries) so active seeding in clients such as qBittorrent is never broken.
- Usenet imports MUST support atomic moves (or copy, verify, and cleanup when crossing filesystems).
- Existing library files MUST NEVER be silently overwritten without an explicit upgrade decision logged in History and optional preservation in a configurable recycle bin.
- Remote Path Mappings MUST be supported cleanly to translate container or remote download client paths to local host paths without modifying client configuration.

**Rationale**: User media libraries are often irreplaceable and actively seeded; non-destructive, atomic, and auditable file operations eliminate accidental data loss and broken torrent ratios.

### VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing

The backend MUST be written in modern Python (3.12+) with strict static typing (`mypy`/`pyright` clean), Pydantic v2 validation, and non-blocking async I/O. Blocking filesystem or CPU-heavy operations (such as audio/video header inspection) MUST run in bounded worker threads or executors. Every feature MUST ship with:

- Clean versioned REST APIs under `/api/v1/` (OpenAPI 3.1 auto-generated), keeping core APIs clean while allowing an optional `*arr v3` compatibility shim as a separate post-MVP plugin or module;
- **Unit tests** (including golden-corpus release parser fixtures per media type), **Contract tests** for every built-in plugin using mocked HTTP fixtures, and **Integration tests** validating instance-mode isolation, SQLite and PostgreSQL migrations, and end-to-end grab-to-import flows.

**Rationale**: Strict typing, async discipline, and contract-verified testing prevent runtime regressions across five distinct media domains and multiple pluggable backends.

### VIII. Documentation required

Documentation is just as important, if not more so, than tests.

- Documtation should be added or updated for each new feature or development

**Rationale**: An application isn't useful if the user does not know how to use it.  The more complex the application, the more important the documentation.

## Technical & Operational Standards

### Security, Authentication & Privacy

- API keys, indexer credentials, download client passwords, and OIDC secrets MUST be redacted from all logs, health reports, and API responses (write-only masked fields in UI and API).
- Stored credentials MUST support optional encryption-at-rest via a configurable secret key.
- Default pragmatic authentication MUST support `none` (trusted reverse proxy/LAN), `basic`, `forms`, and `external` proxy headers alongside always-on rotatable `X-Api-Key` headers, built on a pluggable RBAC + OIDC/OAuth2-capable auth architecture so multi-user role-based access (`admin`, `curator`, `readonly`, scoped per media type) can be enabled without architectural rewrites.

### Data Persistence, Queueing & Observability

- Relational storage MUST support dual backends via SQLAlchemy 2.x async and Alembic: **SQLite (WAL mode)** as the zero-dependency default for single/homelab deployments, and **PostgreSQL** (with optional per-instance schema isolation) for fleets and high-concurrency workloads.
- Background execution MUST sit behind a pluggable `TaskQueueBackend` abstraction: a zero-dependency database-backed async scheduler/queue by default (supporting both single-process execution and PostgreSQL `SKIP LOCKED` split `web`/`worker` deployments), with clean support for external broker backends (Redis/RabbitMQ via Taskiq/Celery).
- Observability MUST include structured JSON/console logging with secret redaction and correlation IDs, a System Health Check engine, and immutable History and Blocklist audit trails.

### Web Frontend & Metadata Providers

- The web frontend MUST be a React + TypeScript + Vite SPA served by FastAPI, structured as lazy-loaded per-media-type workspace modules so disabled domains are neither loaded nor surfaced in navigation.
- Metadata integrations MUST be direct pluggable providers with local caching and rate limiting, offering zero-key open defaults where available (e.g., MusicBrainz, OpenLibrary, Audnexus) and user-supplied API keys where required (e.g., TMDB, TVDB, Hardcover).

## Development Workflow & Quality Gates

- **Specification & Plan Gate**: Every feature specification (`spec.md`) and implementation plan (`plan.md`) MUST pass a **Constitution Check** explicitly verifying compliance with Principles I–VII before implementation begins.
- **Boundary Enforcement**: Pull requests MUST be rejected during review if they introduce direct BitTorrent/NNTP payload transfers (Principle I), sidecar metadata writes or tag mutation (Principle II), cross-media settings coupling (Principle IV), or hardcoded per-plugin frontend forms (Principle V).
- **Static Analysis & Schema Gate**: Backend code MUST pass strict static type checking (`mypy`/`pyright`) and linting; frontend code MUST pass TypeScript strict type checking; all `/api/v1/` endpoints MUST validate inputs and outputs through Pydantic v2 schemas reflected in OpenAPI 3.1.
- **Automated Verification Gate**: Every feature MUST pass unit tests (with golden-corpus parser regression fixtures for media domains), mocked-HTTP contract tests for plugins, and integration tests covering enabled/disabled media-type isolation, both SQLite and PostgreSQL migrations, and end-to-end grab-to-import pipelines.
- **Exception Tracking**: Any justified deviation from these principles or standards MUST be documented in `plan.md` under a `Complexity / Exception Tracking` table with explicit rationale and a tracking spec reference.

## Governance

- **Supremacy**: This Constitution supersedes all other project guidelines, plans, and conventions. Use [PROJECT_PLAN.md](../../PROJECT_PLAN.md) and `docs/speckit/specs/` for product roadmap and feature context; where any conflict arises, this Constitution governs.
- **Amendment Procedure**: Amendments require (1) an explicit semantic version increment, (2) a documented rationale and Sync Impact Report at the top of this file, (3) explicit review and approval, and (4) a migration or alignment plan before dependent specifications, plans, or implementations are revised.
- **Versioning Policy**: This Constitution follows Semantic Versioning (`MAJOR.MINOR.PATCH`):
  - `MAJOR`: Backward-incompatible governance changes or principle removals/redefinitions.
  - `MINOR`: New principle or section added, or materially expanded normative guidance.
  - `PATCH`: Clarifications, wording refinements, typo fixes, or non-semantic edits.
- **Compliance Review**: Every `spec.md`, `plan.md`, and pull request MUST verify compliance against Principles I–VII and the Technical & Operational Standards. Reviewers MUST block merges that contain unapproved deviations or missing test/contract coverage.

**Version**: 1.0.0 | **Ratified**: 2026-11-28 | **Last Amended**: 2026-11-28
