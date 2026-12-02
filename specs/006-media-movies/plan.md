# Implementation Plan: Movies Media Module

**Branch**: `006-media-movies` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/006-media-movies/spec.md`

---

## Summary

Deliver the complete, self-contained **Movies** media domain module (`media_type="movies"`) — Media Harvester's first full end-to-end **MVP vertical slice** (TMDB/IMDB Search -> Add & Monitor with Availability Gating -> RSS/Automatic/Interactive Search via Torznab & Newznab -> Decision Engine Evaluation -> External Grab Delegation to qBittorrent & SABnzbd -> Hardlink/Atomic-Move Import with Movies Naming Templates, Companion Subtitles & Read-Only Video Probing -> Collections, Library Import Scanner, Calendar + `.ics` Feed, Wanted Views & Bulk Management).

Movies runs as an isolated domain module with its own independent Alembic migration branch (`movies_0001_initial`), built-in `TmdbMetadataProviderPlugin` dogfooding `MetadataProviderPlugin`, a purpose-built deterministic `MoviesMediaParser` (`>= 98%` across 150+ golden releases), `MoviesImportStrategy`, `VideoMediaInfoProber` (`ffprobe` via `asyncio.to_thread` with graceful degradation), domain hooks into Feature `005`'s `ImportPipelineService`, and a dedicated lazy-loaded amber-themed Movies React/TypeScript workspace.

---

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict`, `ruff`), TypeScript 5.x + React 18+ + Vite (frontend)  
**Primary Dependencies**: FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic (multi-head branch migrations), `httpx` (async HTTP + mock transports), `structlog`, `ffprobe` (optional host CLI via `asyncio.to_thread`, zero new Python dependencies)  
**Storage**: SQLite (WAL mode, default) & PostgreSQL 16+ (with `db_schema` isolation); Movies tables live in domain branch `src/media_harvester/media/movies/migrations/movies_0001_initial.py`; cached artwork lives strictly under `<data_dir>/media_cover/movies/`  
**Testing**: `pytest` + `pytest-asyncio` (unit + 160-release golden parser fixture + plugin/OpenAPI contract + full ASGI E2E integration + optional PostgreSQL branch migration), `vitest` + React Testing Library + `tsc --noEmit` + `vite build`  
**Target Platform**: Linux server / Docker containers (single-domain Movies instance, multi-instance fleet, or combined multi-media instance)  
**Project Type**: Modular full-stack web service (FastAPI backend + lazy-loaded React/Vite SPA)  
**Performance Goals**: Parser `< 1ms/release` (`>= 98%` accuracy on 150+ golden corpus), Bulk Edit of 100 movies `< 2s`, Calendar & Library queries non-blocking async, video probing bounded by `asyncio.Semaphore(4)` with 15s timeout  
**Constraints**: Zero direct BitTorrent/Usenet transfers (Principle I), zero `.nfo`/artwork/tag writes into user library folders (Principle II), zero routes/tables/UI/jobs when `movies` disabled (Principle III), 100% isolated Movies settings (Principle IV), `apikey` query auth restricted strictly to read-only `.ics` with log redaction (Clarification Q3)  
**Scale/Scope**: 6 domain tables (`movies_root_folders`, `movie_collections`, `movies`, `movie_files`, `movie_import_exclusions`, `movies_metadata_cache`), 27 new `/api/v1/movies/*` paths (32 HTTP operations, 35 schemas), 1 built-in `MetadataProviderPlugin` (`core.metadata.tmdb`), 3 scheduled Movies tasks (`movies.rss_sync`, `movies.metadata_refresh`, `movies.disk_sync`), 1 dedicated lazy-loaded Movies workspace with 8 tabs/views

---

## Constitution Check

*GATE: Evaluated before Phase 0 and re-checked post-Phase 1 design.*

| Principle | Compliance Verification (Pre- & Post-Design) | Status |
| --- | --- | --- |
| **I. Strict Download Delegation** | Movies acquisition (`auto_search`, `rss_sync`, `wanted_batch_search`, `interactive_grab`, `fallback_search`) strictly delegates validated `.torrent`/magnet/`.nzb` descriptors via Feature `004`'s `DownloadOrchestrationService` to external clients (`qBittorrent`/`SABnzbd`). Zero direct media transfer code. | **PASS** |
| **II. Strict File-Organization Boundary** | `MoviesImportStrategy` and `VideoMediaInfoProber` inspect video files strictly read-only. Poster/backdrop cover art is cached exclusively under `<data_dir>/media_cover/movies/` — NEVER in user library root folders. Companion subtitles are transferred only from the downloaded release when enabled; zero `.nfo`, metadata JSON, or tag writes. | **PASS** |
| **III. Composable Instance Isolation** | `MoviesMediaModule` is dynamically loaded only when `"movies"` is in `enabled_media_types`. Domain migrations live in `src/media_harvester/media/movies/migrations/` (skipped when disabled), Movies UI lives in the lazy-loaded `frontend/src/workspaces/movies/` chunk, and `movies.*` tasks/health checks/seeds register exclusively when enabled. | **PASS** |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | Movies exposes its own amber (`#f59e0b`) workspace with Movies-native views (Poster Grid/Table/Overview, Movie Detail, Add Movie, Collections, Wanted, Calendar, Activity, Movies Settings) and isolated root folders, 21 MB/min quality definitions, 5 starter profiles, naming templates, preferences, indexer categories, and download client category. | **PASS** |
| **V. Plugin-First Extensibility & Fault Isolation** | `TmdbMetadataProviderPlugin` subclasses `MetadataProviderPlugin` with Pydantic v2 `TmdbConfig` (`SecretStr` masking), dynamic JSON Schema UI form rendering, `PluginExecutionGuard` timeouts/circuit-breaking, and mocked-HTTP contract tests. | **PASS** |
| **VI. Non-Destructive, Deterministic File Operations** | All automated, manual, upgrade, and companion subtitle transfers run through Feature `005`'s `SafeFileTransferEngine` (hardlink-first for torrents, atomic move for usenet, recycle bin on upgrades, disk-space & collision guards). Root Folder changes leave disk untouched unless `move_files=true`; Delete leaves disk untouched unless `delete_files=true`; Library Import Scanner is 2-step read-only preview-and-confirm. | **PASS** |
| **VII. Pythonic Async-First Core, Strong Typing & Contract Testing** | All backend modules target Python 3.12+, `mypy --strict`, `ruff`, Pydantic v2 OpenAPI 3.1 schemas, `asyncio.to_thread` for `ffprobe`/filesystem scans, plus unit (160-release golden corpus), contract (TMDB + OpenAPI parity), and integration (SQLite + PostgreSQL + full grab-to-import E2E) suites. | **PASS** |

---

## Project Structure

### Documentation (this feature)

```text
specs/006-media-movies/
├── spec.md                              # Feature specification (with 5 resolved clarifications)
├── checklists/
│   └── requirements.md                  # 16/16 validated spec quality checklist
├── plan.md                              # This implementation plan
├── research.md                          # Phase 0 architecture & tooling decisions (R-001..R-009)
├── data-model.md                        # Phase 1 Movies schema, state machine & starter seeds
├── quickstart.md                        # Phase 1 end-to-end validation guide
├── contracts/
│   ├── openapi-movies.yaml              # OpenAPI 3.1.0 contract (27 paths, 32 operations, 35 schemas)
│   └── tmdb-and-movies-hooks.md         # TMDB plugin, MediaParser, ImportStrategy & pipeline hook contracts
└── tasks.md                             # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── app.py                           # Wire Movies lifecycle, conditional TMDB plugin registration, domain import/rename hooks, .ics apikey log redaction
│   ├── auth/dependencies.py             # Add get_calendar_principal (read-only .ics query apikey support)
│   ├── decisions/
│   │   ├── defaults.py                  # Expand movies 21 MB/min definitions, 5 starter profiles & FR-005 naming tokens
│   │   └── service.py                   # Seed multiple starter profiles & order default profile first
│   ├── importing/
│   │   └── service.py                   # Add DomainImportContext resolver, companion subtitle transfer, post-import & post-rename listeners
│   └── logging.py                       # Redact `apikey=` query param in access/structured logs
└── media/
    └── movies/
        ├── __init__.py
        ├── module.py                    # MoviesMediaModule (routes, parser, strategy, tasks, health checks, migrations path)
        ├── migrations/
        │   └── movies_0001_initial.py   # Independent Alembic branch (`branch_labels=("movies",)`)
        ├── db_models.py                 # MoviesRootFolder, MovieCollection, Movie, MovieFile, MovieImportExclusion, MoviesMetadataCache
        ├── schemas.py                   # Pydantic v2 request/response DTOs matching openapi-movies.yaml
        ├── tmdb.py                      # TmdbMetadataProviderPlugin (MetadataProviderPlugin) + ArtworkCache
        ├── parser.py                    # MoviesMediaParser (MediaParser) tuned to Radarr/TRaSH conventions
        ├── mediainfo.py                 # Read-only VideoMediaInfoProber (ffprobe via asyncio.to_thread)
        ├── strategy.py                  # MoviesImportStrategy (ImportStrategy + companion subtitle discovery)
        ├── availability.py              # Pure availability & cutoff-unmet evaluation (Clarification Q2)
        ├── calendar.py                  # Calendar events & RFC 5545 .ics feed builder (Clarification Q3)
        ├── scanner.py                   # Two-step read-only Library Import Scanner & TMDB matcher (Clarification Q4)
        ├── service.py                   # MoviesLibraryService, MoviesAcquisitionService (Auto/RSS/Wanted/Fallback), Collections & Disk Sync
        ├── health.py                    # MoviesHealthCheck (TMDB provider status, root folders, ffprobe availability)
        └── router.py                    # FastAPI router mounted at /api/v1/movies (extends FoundationalMediaModule router)

frontend/src/
├── api/client.ts                        # Typed Movies API client methods & DTO interfaces
├── workspaces/movies/
│   ├── index.tsx                        # Dedicated Movies workspace shell (tabs, amber branding, routing state)
│   ├── MoviesLibraryView.tsx            # Poster Grid / Table / Overview views, filters, sorting & atomic Bulk Edit
│   ├── MovieDetailView.tsx              # Hero, MediaInfo, Interactive Search, Files/Rename, History, Edit, Safe Delete
│   ├── AddMovieView.tsx                 # TMDB/IMDB lookup + Add Movie configuration modal
│   ├── CollectionsView.tsx              # TMDB Collections management & Add Missing
│   ├── WantedView.tsx                   # Wanted Missing & Cutoff Unmet + Search Selected / Search All
│   ├── CalendarView.tsx                 # Month / Week / Agenda calendar + iCalendar (.ics) subscription bar
│   ├── LibraryImportView.tsx            # 2-step read-only Library Import Scanner preview & commit UI
│   └── MoviesSettingsView.tsx           # Isolated Movies Settings tabs (Media Management, Profiles, Definitions, Indexers, Clients, Metadata)
└── MoviesWorkspace.test.tsx             # Vitest component tests for Movies workspace flows

tests/
├── fixtures/
│   └── movies_parser_golden.json        # 160+ real-world movie release golden corpus (SC-001)
├── unit/
│   ├── test_movies_parser.py            # Golden corpus (>= 98% gate) + editions, HDR/DV, CAM/TS, multi-part
│   ├── test_movies_availability_calendar.py  # Availability milestones, 90-day fallback, .ics RFC 5545 & redaction
│   └── test_movies_mediainfo_strategy.py     # VideoMediaInfoProber (mock + graceful fallback), subtitle companions, naming tokens
├── contract/
│   └── test_movies_contract.py          # TmdbMetadataProviderPlugin mocked-HTTP contract + OpenAPI 3.1 parity + disabled exclusion
└── integration/
    ├── test_movies_vertical_slice.py    # Full SC-002 E2E: Add -> Auto/RSS Search -> Grab (qBittorrent & SABnzbd) -> Hardlink/Move Import -> MediaInfo -> History -> Failed Fallback + RBAC + Isolation + optional Postgres branch migration
    └── test_movies_library_collections_calendar.py  # Root Folders, 2-step Library Import Scanner, Collections, Wanted, Calendar .ics query auth, Bulk Edit (<2s), Safe Delete & Organize/Rename
```

**Structure Decision**: Extends the existing modular monolith layout (`src/media_harvester/media/movies/` + lazy-loaded `frontend/src/workspaces/movies/`) established in Features `001`–`005`, keeping all Movies tables in an independent Alembic branch (`movies/migrations/`) so disabled-Movies instances incur zero schema, route, background-job, or UI bundle overhead.

---

## Complexity Tracking

No Constitution violations or exceptions required. All 7 Core Principles and Technical Standards pass cleanly.
