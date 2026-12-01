# Implementation Plan: Download Client Orchestration (qBittorrent, SABnzbd & Pluggable Clients)

**Branch**: `004-download-client-orchestration` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/004-download-client-orchestration/spec.md`

---

## Summary

Implement Media Harvester's strictly delegated download client orchestration layer via Feature `002`'s pluggable `DownloadClientPlugin` contract (Constitution Principles I & V). Deliver:
1. Expanded, backward-compatible `DownloadClientPlugin` contract (`DownloadClientCapabilities`, `DownloadOptions`, `DownloadHistoryItem`, enriched `DownloadQueueItem`, `get_categories`, `add_download`, `get_queue`, `get_history`, `remove_download`) plus declarative `BaseDownloadClientConfig` (isolated per-media categories, opt-in `remove_completed=False` / `remove_failed=False` per Clarification Q1).
2. Production-ready built-in **qBittorrent** (`qbittorrent`, WebUI API v2 with `SID` cookie caching & transparent `403` re-auth, version `>=2.8.3` check, `.torrent`/magnet upload, duplicate `info_hash` attachment, ratio/seeding-time limits, seeding-complete detection) and **SABnzbd** (`sabnzbd`, REST API with version `>=3.0.0` & category validation, `.nzb` upload, priority mapping, combined queue+history polling, unpack failure extraction) plugins auto-registered in `BUILTIN_PLUGINS`.
3. Deterministic **Remote Path Mapping** engine (case-insensitive hostname match, `\` → `/` separator normalization, longest-prefix replacement per Clarification Q2) plus `DownloadPathsHealthCheck` surfacing `import_blocked` paths in System Health.
4. Persisted `TrackedDownload` lifecycle state machine, per-media **Delay Profiles** (interactive manual grabs always bypass; tag-matched automatic rules with superseding `pending_delay` cancellation per Clarification Q3), per-media multi-key **Blocklist** (`(indexer_id, guid)` OR `info_hash` OR `(title, protocol, size)` per Clarification Q4), immutable `DownloadHistoryEvent` audit trail, and Alembic migration `0004_download_clients.py` (SQLite WAL & PostgreSQL 16+).
5. Adaptive per-enabled-media Queue Sync background tasks (`{media_type}.queue_sync`, zero tasks for disabled domains), protocol-aware priority routing with circuit-breaker failover, seeding-safe opt-in removal, and `EventBus` + in-process listener seams (`download.completed`, `download.failed`, `download.fallback_search_requested`) for Feature `005`.
6. Documented reference third-party client (`examples/plugins/custom_transmission_client.py`), versioned `/api/v1/download-clients`, `/api/v1/remote-path-mappings`, and `/api/v1/{media_type}/{grab,queue,blocklist,delay-profiles,download-history}` endpoints, plus Plugins page client status + Remote Path Mappings editor, interactive search Grab actions, and per-enabled-media Queue/Blocklist/Delay Profile workspace UI (Clarification Q5).

---

## Technical Context

**Language/Version**: Python 3.12+ (verified on 3.13.2) for backend; TypeScript 5 (strict) + React 19 + Vite 6 for frontend.

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2.x async (`aiosqlite` / `asyncpg`), Alembic, `httpx`, `structlog` (zero new Python dependencies required!).
- Frontend: React 19, React Router v7, TanStack Query v5, Vitest + Testing Library.

**Storage**: Dual SQLAlchemy 2.x async backends (SQLite WAL default + PostgreSQL 16+ with optional `db_schema` isolation); Alembic migration `0004_download_clients.py` adding `remote_path_mappings`, `tracked_downloads`, `delay_profiles`, `blocklist_entries`, and `download_history_events`.

**Testing**: `pytest` + `pytest-asyncio` (unit tests for Remote Path Mapping, Delay Profiles, Blocklist matching, qBittorrent/SABnzbd state mapping; mocked-HTTP contract tests for qBittorrent, SABnzbd, and `custom_transmission_client.py`; async ASGI integration tests for grab routing & failover, shared-server category isolation, adaptive Queue Sync, failed-download recovery, RBAC, disabled-domain `404`, SQLite + PostgreSQL `0004` migrations), `ruff`, `mypy --strict`, `tsc --noEmit`, `vitest`, `vite build`.

**Target Platform**: Linux / Docker / single-host homelab or split `web`/`worker` deployments communicating with remote/containerized qBittorrent and SABnzbd instances.

**Project Type**: Modular full-stack web service (Python FastAPI backend + Vite/React SPA frontend).

**Performance Goals**:
- Adaptive Queue Sync polls every 30s when active/pending items exist and backs off to 90s when idle; failed SABnzbd download transitions to blocklisted + fallback search trigger within one poll cycle (`<= 60s`, `SC-003`).
- Non-blocking async I/O (`httpx` + `asyncio.to_thread` for local path existence checks).

**Constraints**:
- Zero direct BitTorrent or NNTP payload downloads (Constitution Principle I).
- Zero sidecar writes or library metadata mutations (Principle II).
- Zero routes, UI components, or Queue Sync jobs for disabled media types (Principle III).
- Zero hardcoded per-plugin configuration forms in frontend (Principle V).
- Opt-in cleanup defaults (`remove_completed=False`, `remove_failed=False`) and seeding-safe torrent removal (Principle VI + Clarification Q1).

**Scale/Scope**: Supports 1–20 configured Torrent/Usenet clients, hundreds of concurrent tracked downloads, and isolated per-media Queue/Blocklist/Delay Profile scopes across 1–5 enabled media domains.

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified after Phase 1 design.*

| Principle / Standard | Pre-Research Gate | Post-Design Re-Check | Evidence in Feature 004 Design |
|---|---|---|---|
| **I. Strict Download Delegation (Zero Direct Transfers)** | PASS | PASS | Only validated Feature `003` `ReleasePayload` descriptors (`.torrent`, `magnet:`, `.nzb`) are submitted to external clients (`qbittorrent`, `sabnzbd`, third-party plugins); zero P2P/NNTP binary transfer code. |
| **II. Strict File-Organization Boundary** | PASS | PASS | Feature `004` only verifies path existence and emits `download.completed` handoff events; never writes sidecar files, mutates tags, or modifies downstream libraries. |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | `/api/v1/{media_type}/{grab,queue,blocklist,delay-profiles,download-history}`, `{media_type}.queue_sync` tasks, and `DownloadActivityPanel` are mounted strictly for `enabled_media_types`; disabled domains return `404` and schedule `0` jobs. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Separate per-media client categories (`harvester-{media_type}`), isolated per-media Queue, Delay Profiles, Blocklist, History, and workspace UI panels. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | Built-in `qbittorrent` and `sabnzbd` dogfood `DownloadClientPlugin` via `PluginRegistry`; all config rendered dynamically via `DynamicPluginForm.tsx`; all calls run inside `PluginExecutionGuard` with automatic client failover. |
| **VI. Non-Destructive, Deterministic File Operations** | PASS | PASS | Opt-in removal defaults (`remove_completed=False`, `remove_failed=False`); torrents are never removed until BOTH `imported` AND client-confirmed `seeding_complete`; deterministic Remote Path Mappings prevent broken imports. |
| **VII. Async-First Core, Strong Typing & Contract Testing** | PASS | PASS | 100% async `httpx` + `asyncio.to_thread` path checks, `mypy --strict`, Pydantic v2, OpenAPI 3.1 under `/api/v1/`, unit + mocked-HTTP contract + integration suites (SQLite & PostgreSQL). |
| **Security, Auth & Privacy** | PASS | PASS | Client passwords/API keys encrypted via `SecretCipher` & redacted from logs/responses; RBAC (`admin`/`curator`/`readonly`) enforced on every endpoint. |

**Gate Decision**: **PASS** (0 violations; Complexity Tracking not required).

---

## Project Structure

### Documentation (this feature)

```text
specs/004-download-client-orchestration/
├── plan.md                                      # This file (/speckit-plan output)
├── research.md                                  # Phase 0 technical decisions
├── data-model.md                                # 5 DB tables, models & state machines
├── quickstart.md                                # Quality gates & live smoke scenarios
├── contracts/
│   ├── openapi-downloads.yaml                   # OpenAPI 3.1 contract for /api/v1/download-clients, /remote-path-mappings & /api/v1/{media_type}/*
│   └── download-client-plugin-contract.md       # Python DownloadClientPlugin contract & Feature 005 seams
├── checklists/
│   └── requirements.md                          # 16/16 specification quality checklist
└── tasks.md                                     # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── config.py                                # Add download_queue_active_poll_seconds=30, download_queue_idle_poll_seconds=90, download_auto_fallback_search=True
│   ├── app.py                                   # Wire DownloadOrchestrationService, DownloadPathsHealthCheck & per-enabled-media {media_type}.queue_sync tasks
│   ├── db/
│   │   ├── models.py                            # Add RemotePathMapping, TrackedDownload, DelayProfile, BlocklistEntry, DownloadHistoryEvent ORM models
│   │   └── migrations/versions/
│   │       └── 0004_download_clients.py         # Alembic migration creating the 5 new tables (SQLite & PostgreSQL compatible)
│   ├── plugins/
│   │   ├── contracts.py                         # Expand DownloadClientPlugin, DownloadClientCapabilities, DownloadOptions, DownloadHistoryItem, DownloadQueueItem
│   │   ├── __init__.py                          # Re-export expanded download client contract types
│   │   ├── builtins.py                          # Add QBittorrentClientPlugin & SabnzbdClientPlugin to BUILTIN_PLUGINS
│   │   └── testing.py                           # Extend shared compliance harness with DownloadClientPlugin protocol/queue/history/remove assertions
│   ├── downloads/                               # NEW Feature 004 core package
│   │   ├── __init__.py
│   │   ├── models.py                            # BaseDownloadClientConfig, DTOs, errors (DownloadBlocklistedError, DownloadClientUnavailableError, DownloadClientProtocolError)
│   │   ├── paths.py                             # Deterministic RemotePathMapper (case-insensitive host match, \ -> / normalization, longest-prefix match)
│   │   ├── qbittorrent.py                       # Built-in QBittorrentClientPlugin (WebUI API v2, SID cache + 403 re-auth, >=2.8.3, dup hash attach, seed states)
│   │   ├── sabnzbd.py                           # Built-in SabnzbdClientPlugin (REST API, >=3.0.0, categories, addfile/addurl, queue+history, fail_message)
│   │   ├── delay.py                             # DelayProfileService (default profile seeding, tag-matched selection, interactive bypass, superseding cancel)
│   │   ├── blocklist.py                         # BlocklistService (multi-key per-media matching: guid / info_hash / title+protocol+size)
│   │   ├── health.py                            # DownloadPathsHealthCheck surfacing import_blocked downloads in HealthService
│   │   └── service.py                           # DownloadOrchestrationService (grab routing + failover, adaptive Queue Sync, orphans, failed recovery, opt-in cleanup, Feature 005 hooks)
│   └── api/
│       ├── router.py                            # Mount /api/v1/download-clients & /api/v1/remote-path-mappings routers
│       ├── schemas.py                           # Pydantic v2 schemas matching openapi-downloads.yaml
│       └── downloads.py                         # /api/v1/download-clients* & /api/v1/remote-path-mappings* endpoints
└── media/
    └── _scaffold.py                             # Mount /api/v1/{media_type}/{grab,queue,queue/sync,queue/{id},blocklist,delay-profiles,download-history} strictly on enabled modules

examples/plugins/
├── sample_download_client.py                    # Preserved <100 lines & verified green with expanded DownloadClientPlugin contract
└── custom_transmission_client.py                # NEW documented third-party capability-aware DownloadClientPlugin reference (FR-010)

docs/
└── plugin-sdk.md                                # Document expanded DownloadClientPlugin contract, capabilities & custom_transmission_client.py

frontend/src/
├── api/client.ts                                # Add typed download client, Remote Path Mapping, grab, queue, blocklist, delay profile & history API methods
├── components/
│   ├── InteractiveSearchPanel.tsx               # Add Grab button calling POST /api/v1/{media_type}/grab with feedback banner
│   └── DownloadActivityPanel.tsx                # NEW per-media Queue (progress, warnings, Remove+Blocklist+Search), Blocklist & Delay Profiles panel
├── pages/
│   └── PluginsPage.tsx                          # Extend download_clients rows with protocol/categories/cleanup badges + Test routing + Remote Path Mappings editor
├── workspaces/
│   └── WorkspaceShell.tsx                       # Embed DownloadActivityPanel strictly inside lazy-loaded enabled media workspaces
└── Downloads.test.tsx                           # NEW Vitest suite for PluginsPage client/RPM UI, InteractiveSearchPanel Grab & DownloadActivityPanel

tests/
├── unit/
│   ├── test_remote_path_mapping.py              # Case-insensitive host match, Windows/POSIX normalization, longest-prefix, unmapped detection
│   └── test_delay_profiles_and_blocklist.py     # Delay Profile matching, interactive bypass, superseding cancel, multi-key Blocklist matching
├── contract/
│   └── test_download_clients_contract.py        # qBittorrent (incl. 403 SID re-auth & dup hash), SABnzbd, custom_transmission_client & OpenAPI 3.1 parity
└── integration/
    ├── test_download_orchestration_api.py       # Grab routing + failover, Remote Path Mapping API, shared-server category isolation (SC-002), RBAC, 404 disabled domain, custom client drop-in (SC-005)
    └── test_queue_sync_and_recovery.py          # Lifecycle transitions, orphan detection, import_blocked + Health Check (SC-004), failed SABnzbd auto-blocklist + fallback search (SC-003), seeding-safe opt-in removal, Delay Profile promotion, SQLite + PostgreSQL 0004 migration
```

**Structure Decision**: Extends the established modular monolith layout (`src/media_harvester/core/downloads/` + `src/media_harvester/core/api/downloads.py` + `src/media_harvester/media/_scaffold.py` + `frontend/src/` + `examples/plugins/` + `tests/`), keeping all per-media queue/grab/blocklist/delay routes and scheduled tasks isolated strictly inside enabled media domains.

---

## Complexity Tracking

No Constitution violations or exceptions were introduced; table intentionally left empty.
