# Implementation Plan: TV Series Media Module

**Branch**: `008-media-tv-series` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/008-media-tv-series/spec.md`

## Summary

Deliver the **TV Series Media Module** (`media_type="tv"`) as a self-contained, Sonarr-parity standalone media domain operable either alone (`HARVESTER_ENABLED_MEDIA_TYPES=tv`) or alongside Movies and Audiobooks with zero cross-domain leakage. The implementation adds:

1. An independent Alembic migration branch (`tv_0001_initial`, `branch_labels = ("tv",)`) and SQLAlchemy 2.x async domain schema modeling **Series → Season (including Season `0` Specials) → Episode → Episode File (many-to-one for multi-episode files with reference-counted retention)** plus **Scene Numbering Mapping**, isolated **TV Root Folders**, **TV Metadata Cache**, and **TV Preferences** (Standard/Daily/Anime naming templates, 5 multi-episode styles, Season Pack eligibility & unmonitored toggle, TV/Anime indexer categories, companion subtitles, disk sync deletion policy).
2. Two pluggable built-in `MetadataProviderPlugin` implementations (`builtin.metadata.tmdb_tv` and `builtin.metadata.tvdb_v4`) exposed strictly via `TvMediaModule.get_builtin_plugins()`, resolving via highest-priority enabled provider with automatic failover under `PluginExecutionGuard`, cross-ID deduplication across `tvdb_id`/`tmdb_id`/`imdb_id`, and local artwork caching strictly under `<data_dir>/media_cover/tv/`.
3. A **TV Release Parser** (`>= 97%` accuracy on a `>= 200`-item golden corpus) covering Standard single & multi-episode releases (`S01E05`, `S01E05E06`, `S01E05-E08`, `1x05`), Daily air-date releases (`YYYY-MM-DD`), Anime dual numbering (absolute numbers + `SxxExx`, fansub group, dual-audio, `v2`), Season Packs, Complete Series Packs, and per-series `SceneNumberingMapping` translation — backed by 18 TV `mb_per_minute` quality tiers (preserving all 7 existing Feature `005` TV quality IDs) and 5 starter TV Quality Profiles (`HD-1080p` default, `HD-720p/1080p`, `Ultra-HD`, `SD`, `Any`).
4. Runtime-scaled Season Pack evaluation & configurable eligibility gating (`75%` default), per-episode atomic import hooked into `ImportPipelineService.register_domain_importer("tv", ...)` with partial-pack `Manual Import Required` queueing for remaining unmatched video files, reference-counted multi-episode `EpisodeFile` retention on partial upgrades, strictly read-only video probing (`TvVideoMediaInfoProber`, decoupled from Movies), all 8 Add-time Monitoring Policies + `monitor_new_seasons`, and a two-step read-only Library Import Scanner.
5. Dedicated `/api/v1/tv/*` REST + `.ics` endpoints (replacing scaffold `POST /manual-import` with TV's domain manual import), TV RSS candidate evaluation hooked into `tv.rss_sync` plus 2 additional TV-only jobs (`tv.metadata_refresh`, `tv.disk_sync`), `TvHealthCheck`, and a lazy-loaded cyan-accented (`#06b6d4`) React/TypeScript TV Series workspace.

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict`, `ruff`) & TypeScript 5.x / React 18+ / Vite (frontend SPA)

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic, `httpx`, `structlog`, optional host `ffprobe` via `asyncio.create_subprocess_exec` (**zero new external Python dependencies**)
- Frontend: React, TypeScript, Vite, Vitest, Testing Library (**zero new external JS dependencies**)

**Storage**: Dual-backend SQLite (WAL mode default) & PostgreSQL 16+ via SQLAlchemy 2.x async + independent Alembic branch `tv_0001_initial`; cached UI poster/banner/fanart artwork strictly in `<data_dir>/media_cover/tv/`

**Testing**: `pytest` + `pytest-asyncio` (unit tests with `>= 200`-item golden TV parser corpus, naming/monitoring/scene-mapping unit tests, mocked-HTTP TVDB v4 + TMDB TV provider contract tests, OpenAPI 3.1 contract tests, ASGI vertical-slice integration tests covering 10+ episode season pack, partial-pack manual import, multi-episode reference-counted upgrade, Daily & Anime dual numbering, scanner, calendar `.ics`, wanted, bulk edit/delete, RBAC, isolation, and optional PostgreSQL multi-branch migration tests), `mypy --strict`, `ruff`, plus frontend `tsc --noEmit`, `vitest`, and Vite chunk build

**Target Platform**: Linux server / Docker containers (dedicated `tv`-only instances or combined `movies,audiobooks,tv` topologies)

**Project Type**: Full-stack modular web service (Python FastAPI backend + lazy-loaded React/TypeScript SPA)

**Performance Goals**:
- TV Release Parser evaluates 500 candidates in `< 150ms` (`>= 97%` golden corpus accuracy across `>= 200` cases)
- Season Pack import (10+ episodes) completes atomically per episode without blocking the event loop
- Bulk edit of up to 100 series completes atomically in `< 2s`
- Read-only `ffprobe` and directory walking offloaded off the event loop (`asyncio.create_subprocess_exec` / `asyncio.to_thread`)

**Constraints**:
- Zero direct BitTorrent/NNTP transfers (Constitution Principle I)
- Strictly zero `.nfo`/artwork sidecar writes (`tvshow.nfo`, `episode.nfo`, `poster.jpg`, `banner.jpg`, `fanart.jpg`) into library folders and zero video file tag/stream mutations (Constitution Principle II)
- Zero cross-domain imports between `media.tv` and `media.movies` or `media.audiobooks`; zero footprint (no routes, migrations, plugins, seeds, jobs, health checks, or UI chunk) when `tv` is disabled (Constitution Principle III)
- Never hold an open SQLite write transaction across `PluginExecutionGuard.execute(...)` calls

**Scale/Scope**: Single-domain & combined homelab/fleet deployments managing hundreds of TV/Anime series and tens of thousands of episodes (including 100+ episode anime and multi-season packs)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Pre-Design Check | Post-Design Check | Verification Strategy |
|-----------|------------------|-------------------|----------------------|
| **I. Strict Download Delegation** | PASS — All episode, multi-episode, and season-pack grabs delegate exclusively to external Torrent (`qBittorrent`) or Usenet (`SABnzbd`) clients via `DownloadOrchestrationService` under `harvester-tv`. | PASS — Confirmed in `contracts/openapi-tv.yaml` (`/grab`, `/search`, `/wanted/search`) and `research.md` R-03; zero direct media transfer logic. | Integration tests assert grabs invoke mocked external download clients and never perform direct BitTorrent/NNTP/video downloads. |
| **II. Strict File-Organization Boundary** | PASS — Zero `.nfo`/artwork sidecar writes into library folders and zero video tag/stream modifications; read-only `ffprobe` probing only. | PASS — `TvImportStrategy` classifies `.nfo`/artwork/samples/featurettes as `"ignored"`; `TvVideoMediaInfoProber` runs read-only `ffprobe`; cached UI art stays strictly under `<data_dir>/media_cover/tv/`. | Unit & integration tests assert exact library folder file lists (zero `.nfo`/`.jpg`/`.png` written) and unmodified source/hardlink file hashes. |
| **III. Composable Instance Isolation** | PASS — Independent Alembic branch (`tv_0001_initial`), conditional built-in plugins via `TvMediaModule.get_builtin_plugins()`, conditional jobs & health check, lazy-loaded frontend chunk, zero imports from `media.movies` or `media.audiobooks`. | PASS — Verified in `data-model.md`, `contracts/tv-providers-and-hooks.md`, and `quickstart.md` Scenarios A/B/C; `TvVideoMediaInfoProber` is self-contained inside `media/tv/mediainfo.py`. | Isolation tests verify `movies`-only (404 on `/tv/*`, zero TV plugins/jobs/tables), `tv`-only, and combined `movies,audiobooks,tv` modes. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS — Dedicated cyan (`#06b6d4`) TV workspace with Series → Season → Episode hierarchy, Calendar, Wanted, and isolated TV settings (Root Folders, Standard/Daily/Anime naming, Multi-Episode style, Season Pack rules, TV `5000` & Anime `5070` categories, TV Quality Profiles). | PASS — Confirmed across all 8 React sub-views (`research.md` R-07) and isolated `tv_root_folders` / `tv_preferences` tables (`data-model.md`). | Combined-mode integration & frontend tests assert mutating TV settings never alters Movies or Audiobooks settings. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS — `TmdbTvMetadataProviderPlugin` and `TvdbV4MetadataProviderPlugin` implement public `MetadataProviderPlugin` with write-only `SecretStr` configs and `PluginExecutionGuard` circuit breaking + priority failover. | PASS — Confirmed in `contracts/tv-providers-and-hooks.md` §1–2; provider outages gracefully degrade and fail over to next enabled provider. | Mocked-HTTP contract tests cover TMDB TV & TVDB v4 search/metadata/season-episode fetch, JWT login caching, failover, timeouts, and secret redaction. |
| **VI. Non-Destructive, Deterministic File Ops** | PASS — Hardlink-first for torrents, atomic move for usenet, reference-counted multi-episode `EpisodeFile` retention on partial upgrades, per-episode atomic season-pack import with remaining unmatched files queued for Manual Import, opt-in delete/move, 2-step read-only Library Import Scanner. | PASS — Confirmed in `data-model.md` §3.2 (reference-counted retention invariant) and `research.md` R-03/R-05. | Integration tests verify torrent hardlinks (same inode), usenet atomic move, partial multi-episode upgrade retention (shared file stays on disk until zero refs), partial-pack Manual Import, and scanner zero-disk-mutation. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | PASS — Python 3.12+, `mypy --strict`, `ruff`, Pydantic v2 OpenAPI 3.1, non-blocking probing/scanning, golden parser corpus (`>= 200`, `>= 97%`), SQLite + optional PostgreSQL tests. | PASS — Complete OpenAPI 3.1 contract in `contracts/openapi-tv.yaml` and provider/hook contracts in `contracts/tv-providers-and-hooks.md`. | CI gate: `ruff`, `mypy --strict`, `pytest`, `tsc --noEmit`, `vitest`, `vite build`. |

## Project Structure

### Documentation (this feature)

```text
specs/008-media-tv-series/
├── plan.md                                      # This file (/speckit-plan output)
├── research.md                                  # Phase 0 architectural decisions (R-01..R-08)
├── data-model.md                                # Phase 1 SQLAlchemy schema, ER diagram & invariants
├── quickstart.md                                # Phase 1 runnable validation & smoke guide
├── contracts/
│   ├── openapi-tv.yaml                          # Phase 1 OpenAPI 3.1 contract (/api/v1/tv/*)
│   └── tv-providers-and-hooks.md                # Phase 1 TMDB TV / TVDB v4, parser, hooks & RBAC contracts
├── checklists/
│   └── requirements.md                          # Spec quality checklist (16/16 passed)
└── tasks.md                                     # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── app.py                                   # Conditional TvService, tv.rss_sync callback, tv.metadata_refresh, tv.disk_sync & TvHealthCheck wiring
│   └── decisions/
│       └── defaults.py                          # Expand TV quality tiers to 18 mb_per_minute tiers (preserving all 7 existing IDs) + 5 starter TV Quality Profiles
└── media/
    └── tv/
        ├── __init__.py
        ├── module.py                            # TvMediaModule (migrations, parser, strategy, TMDB/TVDB builtin plugins, router stripping scaffold /manual-import)
        ├── db_models.py                         # SQLAlchemy 2.x models (8 domain tables: tv_root_folders..tv_preferences)
        ├── migrations/
        │   └── tv_0001_initial.py               # Independent Alembic branch (`branch_labels=("tv",)`)
        ├── schemas.py                           # Pydantic v2 request/response DTOs matching OpenAPI 3.1
        ├── metadata_providers.py                # TmdbTvMetadataProviderPlugin + TvdbV4MetadataProviderPlugin + cross-ID dedup/failover helpers
        ├── parser.py                            # TvMediaParser (Standard, Multi-Ep, Daily, Anime absolute+SxxExx, Season/Full Packs, SceneNumberingMapping)
        ├── naming.py                            # Standard/Daily/Anime + 5 Multi-Episode styles + Folder formatting & live preview
        ├── monitoring.py                        # All 8 Add-time Monitoring Policies + monitor_new_seasons + Season 0 Specials guard
        ├── mediainfo.py                         # Self-contained strictly read-only TvVideoMediaInfoProber (optional host ffprobe)
        ├── strategy.py                          # TvImportStrategy (video-only + optional companion subtitle classification, sample/extra/sidecar exclusion)
        ├── scanner.py                           # Two-step read-only TvLibraryScanner (Series/Season/Specials/Anime discovery)
        ├── calendar.py                          # TV episode calendar query (premiere/finale/status flags) & RFC 5545 `.ics` serializer
        ├── health.py                            # TvHealthCheck (TV root folders, TMDB/TVDB provider readiness, optional ffprobe notice)
        ├── service.py                           # TvService (Series/Season/Episode CRUD, search/grab, Season Pack scaling, per-ep atomic import, ref-counted upgrades, manual import, rename, bulk)
        └── router.py                            # FastAPI APIRouter mounted at `/api/v1/tv`

frontend/src/workspaces/tv/
├── index.tsx                                    # Lazy-loaded cyan-accented (#06b6d4) TV workspace shell & tab router
├── api.ts                                       # Isolated TV API client helpers (typed DTOs for /api/v1/tv/*)
├── SeriesLibraryView.tsx                        # Poster Grid, Table, Overview views + filters + atomic Bulk Edit & Bulk Delete
├── SeriesDetailView.tsx                         # Collapsible Season panels, Episode rows, Scene Mapping editor, Interactive Search, History tab, Rename, Refresh, Delete
├── AddSeriesView.tsx                            # Search TVDB/TMDB, Series Type, Monitoring Policy, Monitor New Seasons, Season Folders, Quality Profile, Root Folder
├── CalendarView.tsx                             # Month/Week/Agenda calendar, monitored/premiere/finale filters, status colors, `.ics` URL helper
├── WantedView.tsx                               # Missing Episodes & Cutoff Unmet tabs + Search Selected / Search All
├── LibraryImportView.tsx                        # Two-step read-only Library Import Scanner preview & commit
├── TvQueueView.tsx                              # Scoped TV Queue/Activity, TV History & TV Blocklist views + Manual Import modal for unmatched season-pack files
└── TvSettingsView.tsx                           # Isolated TV settings (Root Folders, Standard/Daily/Anime/Multi-Ep Naming + Preview, Season Packs, TV/Anime Categories, Profiles, Providers)

tests/
├── fixtures/
│   └── tv_parser_corpus.json                    # >= 200 golden real-world TV, Daily, Multi-Episode, Anime, Season Pack & Full Series Pack releases
├── unit/
│   ├── test_tv_parser.py                        # Golden corpus >=97% accuracy + SceneNumberingMapping translation tests
│   └── test_tv_naming_and_monitoring.py         # Standard/Daily/Anime templates, all 5 Multi-Episode styles, all 8 Monitoring Policies + monitor_new_seasons
├── contract/
│   ├── test_tv_metadata_providers_contract.py   # Mocked-HTTP TMDB TV + TVDB v4 login/search/season-episode/failover/cross-ID dedup contract tests
│   └── test_tv_openapi_contract.py              # OpenAPI 3.1 route/schema parity & disabled-mode 404 verification
└── integration/
    ├── test_tv_vertical_slice.py                # End-to-end Series/Season/Episode, 10+ ep Season Pack, partial-pack Manual Import, ref-counted multi-ep upgrade, Daily/Anime, Scanner, Calendar, Wanted, Bulk, RBAC
    └── test_tv_isolation.py                     # Dedicated tv-only, disabled-tv (movies-only), combined movies+audiobooks+tv isolation + optional PostgreSQL branch tests

frontend/src/workspaces/tv/__tests__/
└── TvWorkspace.test.tsx                         # Vitest + Testing Library coverage for cyan workspace rendering, views & isolation
```

**Structure Decision**: Extends the established monorepo domain architecture (`src/media_harvester/media/<domain>/` + `frontend/src/workspaces/<domain>/` + `tests/{unit,contract,integration}/`) with **zero core architectural changes** — reusing `ImportPipelineService.register_domain_importer("tv", ...)` and `require_calendar_access("tv")` built in Feature `007`, and touching only `core/decisions/defaults.py` (TV quality tier expansion + starter profiles) and `core/app.py` (conditional TV service/job/health wiring).

## Complexity Tracking

No Constitution violations exist; all seven principles pass cleanly both pre-design and post-design.

| Design Choice | Why Needed | Simpler Alternative Rejected Because |
|---------------|------------|--------------------------------------|
| Separate `TvVideoMediaInfoProber` inside `media/tv/mediainfo.py` | Preserves strict Constitution Principle III isolation so `media/tv` has zero Python imports from `media/movies` (enabling `tv`-only deployments without touching Movies modules). | Importing `media.movies.mediainfo` directly would couple two independent media domains and violate Principle III. |
| Reference-counted `EpisodeFile` retention on partial multi-episode upgrades | Multiple `Episode` rows (e.g., `S01E01` and `S01E02`) can legitimately point to one multi-episode file (`S01E01E02.mkv`); upgrading only `E01` must not delete the file still serving `E02` (Clarification Q3, Principle VI). | Unconditionally recycling `old_episode_file` on any single-episode upgrade would cause immediate data loss for sibling episodes sharing the multi-episode file. |
| Two built-in TV metadata providers (`TMDB TV` + `TVDB v4`) with priority failover | TVDB v4 excels for anime/absolute numbering while many homelabs already hold a TMDB key from Movies; automatic failover + cross-ID deduplication (`tvdb_id`/`tmdb_id`/`imdb_id`) prevents lock-in and duplicate series. | Hardcoding a single TV provider would either lock out existing TMDB users or degrade Anime absolute-episode metadata quality. |
