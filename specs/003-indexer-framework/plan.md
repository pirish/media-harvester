# Implementation Plan: Indexer Framework (Torznab, Newznab & Custom Sites)

**Branch**: `003-indexer-framework` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/003-indexer-framework/spec.md`

---

## Summary

Implement Media Harvester's protocol-aware release discovery layer supporting **both Torrent and Usenet** indexers through Feature `002`'s public `IndexerPlugin` contract. Deliver:
1. Expanded, strongly typed `IndexerPlugin` contracts (`BaseIndexerConfig`, `IndexerCapabilities`, `SearchQuery`, `RssQuery`, `ReleaseCandidate`, `ReleasePayload`) within `PLUGIN_API_VERSION = 1`.
2. Production-ready built-in **Torznab** (`torznab`, Prowlarr/Jackett compatible) and **Newznab** (`newznab`) plugins sharing a hardened `defusedxml`-based Nab XML parser, automatic best-query-mode selection, and standard error-code/quota mapping.
3. Strict host-boundary descriptor payload validation (`fetch_release_payload`: streaming 10 MB byte cap, seamless `3xx → magnet:` conversion, pure-Python raw-slice bencode v1/v2 `info_hash` extraction, `defusedxml` `.nzb` validation, and 100% rejection of HTML login pages/corrupt/oversized payloads).
4. Concurrent fan-out search orchestration (`IndexerOrchestrationService`) with bounded concurrency, Feature `002` `PluginExecutionGuard` isolation, bounded TTL query caching with bypass, intra-indexer deduplication, non-destructive `below_minimum_seeders`/`exceeds_retention` flagging, deterministic priority+date ordering, and persisted per-instance daily UTC-midnight quotas (`indexer_quota_states`) + cached capabilities (`indexer_capabilities_cache`).
5. Per-enabled-media-type scheduled RSS Sync (`IndexerRssSyncService`) with persisted per-`(instance_id, media_type)` cursors (`indexer_sync_states`), 1-page initial sync, bounded multi-page catch-up, zero duplicate emissions, zero jobs for disabled media types, and `EventBus` + in-process listener seams for Feature `005`.
6. Documented reference custom website indexer plugin (`examples/plugins/custom_site_indexer.py`), versioned `/api/v1/indexers` + `/api/v1/{media_type}/search` APIs, enhanced Indexer operational visibility on `PluginsPage.tsx`, and a domain-scoped `InteractiveSearchPanel.tsx` inside enabled media workspaces.

---

## Technical Context

**Language/Version**: Python 3.12+ (runtime verified on 3.13.2) for backend; TypeScript 5 (strict) + React 19 + Vite 6 for frontend.

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2.x async (`aiosqlite` / `asyncpg`), Alembic, `httpx`, `structlog`, `defusedxml>=0.7.1,<1` (newly added for XXE-safe XML parsing).
- Frontend: React 19, React Router v7, TanStack Query v5, Vitest + Testing Library.

**Storage**: Dual SQLAlchemy 2.x async backends (SQLite WAL default + PostgreSQL 16+ with optional `db_schema` isolation); Alembic migration `0003_indexer_framework.py` adding `indexer_capabilities_cache`, `indexer_quota_states`, and `indexer_sync_states` linked via `ON DELETE CASCADE` to `plugin_instances`.

**Testing**: `pytest` + `pytest-asyncio` (unit tests for bencode/payload/Nab XML/cache/quotas, mocked-HTTP contract compliance tests across all 5 media domains including Prowlarr/Jackett fixtures, async ASGI integration tests for concurrent fan-out latency, RSS Sync cursors, RBAC, disabled-domain isolation, SQLite + PostgreSQL migrations), `ruff`, `mypy --strict`, `tsc --noEmit`, `vitest`, `vite build`.

**Target Platform**: Linux / Docker / single-host homelab or split `web`/`worker` fleet deployments.

**Project Type**: Modular full-stack web service (Python FastAPI backend + Vite/React SPA frontend).

**Performance Goals**:
- Concurrent fan-out search across 10 configured Torrent/Usenet indexers completes within `slowest_healthy_indexer_latency + 150ms` orchestration overhead (`SC-002`).
- Descriptor payload streaming enforces 10 MB memory ceiling incrementally without buffering unbounded responses.

**Constraints**:
- Zero BitTorrent P2P or NNTP binary media downloads (Constitution Principle I).
- Zero sidecar writes or external metadata DB mutations (Principle II).
- Zero routes, UI components, or RSS Sync tasks for disabled media types (Principle III).
- Zero hardcoded per-plugin configuration forms in frontend (Principle V).
- Secret-redacted diagnostics across all logs, health reports, and HTTP responses.

**Scale/Scope**: Supports 1–50 configured Torrent/Usenet/custom indexers across 1–5 enabled media domains; bounded search cache (default 256 entries, 300s TTL); RSS Sync default every 900s with 1-page initial sync and 5-page catch-up safety cap.

---

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified after Phase 1 design.*

| Principle / Standard | Pre-Research Gate | Post-Design Re-Check | Evidence in Feature 003 Design |
|---|---|---|---|
| **I. Strict Download Delegation (Zero Direct Transfers)** | PASS | PASS | `fetch_release_payload` strictly enforces size-capped (10 MB default) validated `.torrent`, `magnet:`, or `.nzb` descriptors at both plugin and host boundaries (`payload.py`, `bencode.py`); zero BitTorrent/NNTP payload transfers. |
| **II. Strict File-Organization Boundary** | PASS | PASS | Feature `003` performs release discovery and descriptor validation only; never touches user library directories, sidecar files, or downstream databases. |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | `/api/v1/{media_type}/search` routes, `{media_type}.rss_sync` scheduled tasks, and lazy `InteractiveSearchPanel` workspace views are registered strictly for `enabled_media_types`; disabled domains return `404` and schedule `0` jobs. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Per-media category mappings (`categories_movies`, `categories_audiobooks`, `categories_tv`, `categories_music`, `categories_books`), per-`(instance_id, media_type)` RSS cursors, and domain-tailored search inputs in each enabled workspace. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | Built-in `torznab` and `newznab` dogfood `IndexerPlugin` via `PluginRegistry`; all config rendered dynamically via `DynamicPluginForm.tsx`; all calls execute under `PluginExecutionGuard` (timeouts, rate limits, DB circuit breakers). |
| **VI. Non-Destructive, Deterministic File Operations** | PASS | PASS | Not applicable to search/RSS discovery; no library file mutations performed. |
| **VII. Async-First Core, Strong Typing & Contract Testing** | PASS | PASS | 100% async `httpx` + `asyncio` fan-out, `mypy --strict` + Pydantic v2 models, OpenAPI 3.1 under `/api/v1/`, unit + mocked-HTTP contract + integration suites (SQLite & PostgreSQL). |
| **Security, Auth & Privacy** | PASS | PASS | API keys/cookies stored via `SecretCipher`, registered in secret redactor, never exposed in logs or API responses; built-in plugins fetch `.torrent`/`.nzb` locally so credentials never leak to download clients; RBAC (`admin`/`curator`/`readonly`) enforced on all endpoints. |
| **No CAPTCHA Bypass / FlareSolverr** | PASS | PASS | Permanently out of scope; core never solves CAPTCHAs or embeds anti-bot bypasses. |

**Gate Decision**: **PASS** (0 violations; Complexity Tracking not required).

---

## Project Structure

### Documentation (this feature)

```text
specs/003-indexer-framework/
├── plan.md                              # This file (/speckit-plan output)
├── research.md                          # Phase 0 technical decisions
├── data-model.md                        # DB schema, Pydantic models & state machines
├── quickstart.md                        # Validation scenarios & quality gate commands
├── contracts/
│   ├── openapi-indexers.yaml            # OpenAPI 3.1 contract for /api/v1/indexers & /api/v1/{media_type}/search
│   └── indexer-plugin-contract.md       # Python IndexerPlugin contract & 004/005 seams
├── checklists/
│   └── requirements.md                  # 16/16 specification quality checklist
└── tasks.md                             # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
pyproject.toml                                       # Add defusedxml>=0.7.1,<1 (+ mypy override / types)

src/media_harvester/
├── core/
│   ├── config.py                                    # Add indexer_* defaults (max_descriptor_bytes, search_cache_ttl, max_concurrency, rss_interval, rss_max_pages)
│   ├── app.py                                       # Auto-register built-in torznab/newznab plugins, IndexerOrchestrationService, IndexerRssSyncService & per-enabled-media rss_sync tasks
│   ├── db/
│   │   ├── models.py                                # Add IndexerCapabilitiesCache, IndexerQuotaState, IndexerSyncState ORM models
│   │   └── migrations/versions/
│   │       └── 0003_indexer_framework.py            # Alembic migration for the 3 new tables (SQLite & PostgreSQL compatible)
│   ├── plugins/
│   │   ├── contracts.py                             # Expand IndexerPlugin contract & canonical search/RSS/capabilities/payload types
│   │   ├── builtins.py                              # Built-in plugin registry list (TorznabIndexerPlugin, NewznabIndexerPlugin)
│   │   └── testing.py                               # Extend shared compliance harness with IndexerPlugin protocol/payload assertions
│   ├── indexers/                                    # NEW Feature 003 core package
│   │   ├── __init__.py
│   │   ├── models.py                                # BaseIndexerConfig, DTOs, SearchResponse, warning/error models, default category helpers
│   │   ├── bencode.py                               # Strict pure-Python bencode parser, raw-slice v1/v2 info_hash extractor, magnet validator
│   │   ├── payload.py                               # Streaming 10 MB cap descriptor fetcher, 3xx->magnet redirect handler, .torrent/.nzb validator
│   │   ├── nab.py                                   # Shared defusedxml Torznab/Newznab parser (?t=caps, search/RSS XML, error codes, query mode selector)
│   │   ├── torznab.py                               # Built-in TorznabIndexerPlugin (plugin_id="torznab")
│   │   ├── newznab.py                               # Built-in NewznabIndexerPlugin (plugin_id="newznab")
│   │   ├── cache.py                                 # Bounded in-memory LRU+TTL search result cache
│   │   ├── quotas.py                                # Persisted per-instance UTC-midnight quota service (queries_today, grabs_today, pause)
│   │   ├── service.py                               # IndexerOrchestrationService (capabilities cache, concurrent fan-out search, payload guard)
│   │   └── rss.py                                   # IndexerRssSyncService (per-media cursor pagination, EventBus + 005 listener seam)
│   └── api/
│       ├── router.py                                # Mount /api/v1/indexers router
│       ├── schemas.py                               # Request/response Pydantic v2 schemas matching openapi-indexers.yaml
│       └── indexers.py                              # /api/v1/indexers management, test & refresh-capabilities endpoints
└── media/
    └── _scaffold.py                                 # Mount POST /api/v1/{media_type}/search strictly on enabled MediaModule routers

examples/plugins/
├── sample_indexer.py                                # Updated cleanly to match expanded IndexerPlugin contract (<100 lines)
└── custom_site_indexer.py                           # NEW documented custom website indexer with session auth & authenticated .torrent fetch (FR-010)

docs/
└── plugin-sdk.md                                    # Document IndexerPlugin, BaseIndexerConfig, fetch_release_payload & custom site pattern

frontend/src/
├── api/client.ts                                    # Add typed indexer summary, capabilities refresh & media search API methods
├── components/
│   └── InteractiveSearchPanel.tsx                   # NEW domain-parameterized interactive search UI (protocol badges, flags, warnings)
├── pages/
│   └── PluginsPage.tsx                              # Extend indexer cards with capabilities summary, quota counters, RSS status & Refresh Capabilities button
├── workspaces/
│   └── WorkspaceShell.tsx                           # Embed InteractiveSearchPanel inside enabled media workspaces only
└── Indexers.test.tsx                                # NEW Vitest suite for PluginsPage indexer status/refresh & InteractiveSearchPanel

tests/
├── fixtures/indexers/                               # Recorded Torznab (Prowlarr/Jackett), Newznab, multi-page RSS & sample .torrent/.nzb fixtures across all 5 media domains
├── unit/
│   ├── test_bencode_and_payload.py                  # Bencode v1/v2 info_hash, magnet normalization, streaming 10 MB cap, HTML/XXE rejection, 302->magnet
│   ├── test_nab_xml_parser.py                       # Caps parsing, 5-media query mode selection, Prowlarr/Jackett attrs, error-code mapping, XXE blocking
│   └── test_indexer_cache_and_quotas.py             # LRU+TTL search cache, UTC midnight reset, quota cap enforcement, non-destructive flagging/sorting
├── contract/
│   └── test_indexer_plugins_contract.py             # Torznab, Newznab & custom_site_indexer compliance across Movies/Audiobooks/TV/Music/Books fixtures
└── integration/
    ├── test_indexer_search_and_api.py               # /api/v1/indexers, /api/v1/{media_type}/search, 10-indexer <150ms fan-out benchmark, partial failures, RBAC, 404 disabled domain
    └── test_indexer_rss_sync.py                     # Per-media RSS Sync tasks, 1-page initial sync, cursor pagination stop, 0 duplicates, 0 disabled-domain jobs, SQLite + Postgres migration
```

**Structure Decision**: Extends the established modular monolith layout from Features `001` and `002` (`src/media_harvester/core/` + `src/media_harvester/media/` + `frontend/src/` + `examples/plugins/` + `tests/`). All indexer orchestration and built-in Torznab/Newznab plugins live under `src/media_harvester/core/indexers/` while domain search routes mount through `FoundationalMediaModule` so disabled media types never register routes, UI, or RSS tasks.

---

## Complexity Tracking

No Constitution violations or exceptions were introduced; table intentionally left empty.
