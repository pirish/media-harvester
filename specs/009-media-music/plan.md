# Implementation Plan: Music Media Module

**Branch**: `009-media-music` | **Date**: 2026-12-02 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/009-media-music/spec.md`

## Summary

Deliver the complete, self-contained **Music Media Module (`music`)** providing Lidarr parity across a four-level **Artist → Album (Release Group) → Album Release (Edition/Disc) → Track → Track File** hierarchy, powered by a zero-key pluggable **MusicBrainz + Cover Art Archive** metadata provider (configurable mirror URL + polite `1 req/sec` default rate limit), customizable **Metadata Profiles** (with automatic unowned-album retroactivity on edit/reassignment), an 11-tier **Music Release Parser** (`>= 120` golden corpus, `>= 96%` accuracy), **strictly read-only `mutagen` audio tag & technical stream probing** (catching fake/transcoded lossy-as-lossless downloads and incomplete albums while preserving byte-identical torrent hardlinks, zero embedded tag mutations, and zero `.nfo`/cover sidecars), weighted **Album Release edition matching**, atomic all-or-nothing album upgrades, **Multi-Disc** and **Various Artists** naming templates with deterministic precedence, a two-step read-only **Library Import Scanner** (supporting manual MusicBrainz matching plus explicit opt-in local tag-derived records), **Music Release Calendar** (with `.ics` feed), **Wanted** views, atomic **Bulk Edit**, scheduled Music background jobs, and a lazy-loaded emerald (`#10b981`) **Music React/TypeScript workspace**.

## Technical Context

**Language/Version**: Python 3.12+ (backend, strict `mypy` + `ruff`), TypeScript 5.x + React 18/19 + Vite (frontend, `tsc --noEmit`)  
**Primary Dependencies**: FastAPI, SQLAlchemy 2.x async, Alembic, Pydantic v2, httpx, `mutagen>=1.47,<2` (already installed in `pyproject.toml`), structlog; React, Vite, Vitest (zero new third-party dependencies required)  
**Storage**: Dual SQLite (WAL mode) + PostgreSQL 16+ via isolated Music Alembic branch (`music_0001_initial`, `branch_labels = ("music",)`), creating 8 `music_*` tables strictly when `music` is enabled; UI cover art cached strictly under `<data_dir>/cache/music/artwork/`  
**Testing**: `pytest` + `pytest-asyncio` (unit + 120+ golden parser corpus + mocked-HTTP MusicBrainz contract + SQLite/PostgreSQL migration & full grab-to-import/isolation integration tests), `vitest` + Testing Library (frontend workspace tests)  
**Target Platform**: Linux server / Docker containers (single-domain `music`, multi-instance fleet, or combined `movies,audiobooks,tv,music`) + modern desktop/mobile browsers  
**Project Type**: Modular full-stack web application (FastAPI backend + lazy-loaded React SPA frontend)  
**Performance Goals**: Bulk Edit across 100 artists `< 2s` (`SC-005`); bounded `asyncio.to_thread()` audio probing (`Semaphore(4)`) keeping event loop non-blocking; configurable MusicBrainz rate limit (`1.0 req/sec` default, higher for local mirrors)  
**Constraints**: Zero direct BitTorrent/NNTP transfers (Principle I); strictly read-only audio inspection, zero embedded tag mutation, zero `.nfo`/artwork sidecars in Music library folders (Principle II); zero Music footprint when disabled and zero cross-domain Python/TS imports from `movies`/`audiobooks`/`tv` (Principles III & IV)  
**Scale/Scope**: Full vertical slice covering `FR-001`–`FR-011`, `SC-001`–`SC-005`, Clarifications Q1–Q5, 8 Music DB tables, ~30 `/api/v1/music/*` endpoints, 1 built-in metadata plugin (`musicbrainz`), 3 background tasks (`music.metadata_refresh`, `music.disk_sync`, RSS hook), 1 health check, and 11 lazy-loaded Music UI views

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified post-Phase 1 design.*

| Principle / Standard | Pre-Research | Post-Design | Verification Basis |
|----------------------|--------------|-------------|--------------------|
| **I. Strict Download Delegation** | PASS | PASS | Grabs delegate strictly to external Torrent/Usenet download clients under isolated `harvester-music` category; zero embedded transfer protocols. |
| **II. Strict File-Organization Boundary** | PASS | PASS | `audio_probe.py` opens files strictly read-only (`mutagen`, never calls `.save()`); Cover Art Archive bytes cache strictly in `<data_dir>/cache/music/artwork/`; companion allowlist rejects `.nfo`/`.opf`/`.json`/image extensions; zero external media server DB mutations. |
| **III. Composable Instance Isolation** | PASS | PASS | `MusicMediaModule` loaded solely when `"music" in enabled_media_types`; isolated Alembic branch `("music",)`; `MusicBrainzMetadataProviderPlugin` exposed solely via `get_builtin_plugins()`; zero imports from `media.movies`, `media.audiobooks`, or `media.tv`; zero routes/jobs/seeds/tables when disabled. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Lazy-loaded `frontend/src/workspaces/music/` chunk (emerald `#10b981`), isolated `music_root_folders`, `music_metadata_profiles`, `music_settings` (5 naming templates + companion allowlist), 11 Music quality definitions, 3 starter profiles, Music indexer categories (`3000`/`3010`/`3040`), and download category (`harvester-music`). |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | `MusicBrainzMetadataProviderPlugin` implements `MetadataProviderPlugin` with declarative `MusicBrainzConfig` (JSON Schema UI rendering), executes through `PluginExecutionGuard` (timeouts, circuit-breaking, structured errors), and enforces configurable rate limiting + custom mirror URL. |
| **VI. Non-Destructive, Deterministic Library File Operations** | PASS | PASS | Torrent hardlinks preserve byte-identical SHA-256 hashes; Usenet atomic moves; atomic all-or-nothing album upgrades stage & verify all incoming tracks before moving superseded tracks to Music recycle bin; safe non-destructive deletes & opt-in Root Folder moves. |
| **VII. Async-First Core, Strong Typing & Contract-First Testing** | PASS | PASS | Strict `mypy` + `ruff` + `tsc --noEmit`; `mutagen` probing offloaded via `asyncio.to_thread()` with bounded semaphore; Pydantic v2 OpenAPI 3.1 contracts; 120+ golden parser corpus (`>= 96%`), MusicBrainz HTTP contract tests, SQLite/Postgres migration + end-to-end grab-to-import + isolation tests. |
| **Security, Auth & Privacy** | PASS | PASS | RBAC enforced (`readonly` / `music`-scoped `curator` / `admin`); `.ics` feed uses `require_calendar_access("music")` with mandatory API-key log redaction; zero secrets leaked. |

**Gate Result**: **ALL PASS** — zero violations or exceptions required.

## Project Structure

### Documentation (this feature)

```text
specs/009-media-music/
├── plan.md                             # This file (/speckit-plan output)
├── research.md                         # Phase 0 architectural decisions
├── data-model.md                       # Phase 1 8-table schema & state machines
├── quickstart.md                       # Phase 1 runnable validation scenarios
├── contracts/
│   ├── music-api.md                    # /api/v1/music/* REST & RBAC contract
│   └── musicbrainz-provider.md         # Built-in zero-key MusicBrainz plugin contract
├── checklists/
│   └── requirements.md                 # Spec quality checklist (16/16 PASS)
└── tasks.md                            # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/                               # Minimal targeted core extensions (zero domain leaks)
│   ├── app.py                          # Wire MusicService, domain importer, fallback listener, RSS hook, scheduled jobs & health check strictly when "music" enabled
│   ├── decisions/defaults.py           # Expand music to 11 quality tiers + 3 starter profiles (preserving existing 4 IDs)
│   ├── indexers/models.py              # Update DEFAULT_MEDIA_CATEGORIES["music"] = ["3000", "3010", "3040"]
│   └── indexers/nab.py                 # Optional MusicBrainz ID param passthrough when music caps advertise it
└── media/music/                        # Self-contained Music Media Module (zero cross-domain imports)
    ├── __init__.py
    ├── module.py                       # MusicMediaModule(FoundationalMediaModule)
    ├── db_models.py                    # 8 SQLAlchemy 2.x ORM models (music_*)
    ├── migrations/
    │   └── music_0001_initial.py       # Isolated Alembic branch ("music",), SQLite + Postgres compatible
    ├── schemas.py                      # Pydantic v2 request/response DTOs
    ├── metadata_providers.py           # MusicBrainzMetadataProviderPlugin + Cover Art Archive + rate limiter
    ├── parser.py                       # MusicMediaParser (11 audio tiers, source, bit-depth, edition, multi-disc)
    ├── audio_probe.py                  # Strictly read-only mutagen audio & tag inspector (asyncio.to_thread)
    ├── matcher.py                      # Weighted AlbumRelease edition matcher + Q1 quality & Q2 completeness checks
    ├── monitoring.py                   # Metadata Profile evaluator + Q3 unowned retroactivity + Artist monitor policies
    ├── naming.py                       # 5 Music Naming Templates + Q4 single/multi-disc/VA precedence + dry-run preview
    ├── strategy.py                     # MusicImportStrategy (audio + allowlisted companion classification)
    ├── scanner.py                      # Two-step read-only Library Import Scanner (MB match + Q5 local tag-derived)
    ├── calendar.py                     # Music Release Calendar + RFC 5545 .ics generator
    ├── health.py                       # MusicHealthCheck (root folders + MusicBrainz provider readiness)
    ├── service.py                      # MusicService (artists, albums, search/grab, atomic import/upgrade, scan, organize, bulk edit, jobs)
    └── router.py                       # /api/v1/music/* FastAPI router with RBAC enforcement

frontend/src/workspaces/music/          # Lazy-loaded emerald (#10b981) Music workspace (zero cross-domain imports)
├── api.ts                              # Typed /api/v1/music/* API client
├── index.tsx                           # MusicWorkspace shell & tab routing
├── ArtistLibraryView.tsx               # Poster Grid + Table + filters + atomic Bulk Edit / Bulk Delete
├── ArtistDetailView.tsx                # Discography grouped by type + Refresh/Edit/Organize/Delete
├── AlbumDetailView.tsx                 # Per-disc tracklist + Release Edition selector + quality badges + Interactive Search + History
├── AddArtistView.tsx                   # Zero-key MusicBrainz Artist & Album search + add workflow
├── CalendarView.tsx                    # Upcoming/recent releases + .ics subscription link
├── WantedView.tsx                      # Missing Albums & Cutoff Unmet with batch search
├── LibraryImportView.tsx               # 2-step read-only scan + unmatched MB picker / opt-in local import
├── MusicQueueView.tsx                  # Activity queue + Manual Import modal (edition switch & partial override)
├── MusicSettingsView.tsx               # Root Folders, Metadata Profiles, Quality, 5 Naming Templates + live preview, Companion allowlist, MB mirror/rate limit
└── __tests__/
    └── MusicWorkspace.test.tsx         # Vitest workspace rendering & isolation tests

tests/
├── fixtures/
│   └── music_parser_corpus.json        # >= 120 real-world music release names (lossless, lossy, multi-disc, VA, scene, private)
├── unit/
│   ├── test_music_parser.py            # Golden corpus >= 96% accuracy + edge cases
│   ├── test_music_audio_probe.py       # Read-only mutagen probing (FLAC 16/24, MP3 CBR/VBR, M4A ALAC/AAC, corrupt) + zero byte mutation check
│   ├── test_music_matcher.py           # Weighted edition scoring + Q1 fake/bit-depth rules + Q2 completeness/partial override
│   ├── test_music_naming_monitoring.py # Q3 Metadata Profile retroactivity + Q4 single/multi-disc/VA naming + companion allowlist
├── contract/
│   └── test_musicbrainz_contract.py    # Plugin contract compliance, rate-limit enforcement, mirror URL switching, cover cache boundary
└── integration/
    ├── test_music_e2e.py               # Music-only mode: Add, Search/Grab, 12-track FLAC hardlink, 2-disc MP3, VA, fake/incomplete blocks, Manual Import partial override, atomic upgrade, 2-step Library Scan (incl. Q5 local opt-in), Organize, Calendar .ics, Wanted, Bulk Edit (<2s), Disk Sync
    └── test_music_isolation.py         # Disabled-mode 0% footprint + combined movies+audiobooks+tv+music 100% isolation + RBAC + SQLite/Postgres migration tests
```

**Structure Decision**: Reuse the established single-repo vertical-slice architecture (`src/media_harvester/media/<domain>/` + `frontend/src/workspaces/<domain>/`), keeping Music 100% self-contained with minimal opt-in lifecycle hooks in `core/app.py`, starter quality seeds in `core/decisions/defaults.py`, and Music category defaults in `core/indexers/models.py`.

## Complexity Tracking

No Constitution violations exist; no exceptions are required.
