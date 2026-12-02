# Implementation Plan: Audiobooks Media Module

**Branch**: `007-media-audiobooks` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/007-media-audiobooks/spec.md`

## Summary

Deliver the **Audiobooks Media Module** (`media_type="audiobooks"`) as a self-contained, first-class standalone media domain completing **Milestone 1 (Movies + Audiobooks Dual-Media MVP)**. The implementation adds:

1. An independent Alembic migration branch (`audiobooks_0001_initial`) and SQLAlchemy 2.x async domain schema modeling **Audiobook Author → Series → Audiobook → Audiobook Edition (Narrator, Duration, Abridgment, ASIN/ISBN) → Audiobook Asset (Cohesive Single-File or Multi-File Manifest)** plus isolated **Audiobooks Root Folders**, **Metadata Cache**, and **Audiobooks Preferences** (duration tolerance, multi-file naming format, default monitor mode).
2. A zero-key built-in **Audnexus + Audible Public Catalog + OpenLibrary Fallback** `MetadataProviderPlugin` exposed strictly when `audiobooks` is enabled, with local cover artwork caching strictly under `<data_dir>/media_cover/audiobooks/`.
3. An **Audiobooks Release Parser** (`>= 96%` accuracy on a `>= 120`-item golden corpus, `100%` eBook-only rejection), `mb_per_hour` quality sizing support in the shared Decision Engine, and 10 Audiobooks quality tiers + 4 starter Quality Profiles (`M4B Preferred`, `MP3/M4B Standard`, `High Quality / Lossless`, `Any Audiobook`).
4. Strictly read-only audio header & chapter inspection (`mutagen` in `asyncio.to_thread()` + optional `ffprobe` QuickTime chapter fallback), natural numeric + disc+track ordering, flattened sequential `{PartNumber:00}` naming (auto-widened for 100+ parts), expected-vs-probed duration validation (`±15%` default) with auditable Manual Import `Override Duration Mismatch`, atomic all-or-nothing upgrade replacement preventing hybrid folders, and a two-step read-only Library Import Scanner with Audiobookshelf-compatible book-boundary grouping.
5. Dedicated `/api/v1/audiobooks/*` REST + `.ics` endpoints, Audiobooks RSS candidate evaluation hooked into the existing `audiobooks.rss_sync` job plus 2 additional Audiobooks background jobs (`audiobooks.metadata_refresh`, `audiobooks.disk_sync`), `AudiobooksHealthCheck`, and a lazy-loaded violet-accented (`#8b5cf6`) React/TypeScript Audiobooks workspace.

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict`, `ruff`) & TypeScript 5.x / React 18+ / Vite (frontend SPA)

**Primary Dependencies**:
- Backend: FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic, `httpx`, `structlog`, `mutagen>=1.47,<2` (new pure-Python runtime dependency for strictly read-only audio header/duration/chapter inspection), optional host `ffprobe` fallback via `asyncio.create_subprocess_exec`
- Frontend: React, TypeScript, Vite, Vitest, Testing Library (reusing existing frontend workspace shell & shared client helpers)

**Storage**: Dual-backend SQLite (WAL mode default) & PostgreSQL 16+ via SQLAlchemy 2.x async + independent Alembic branch `audiobooks_0001_initial`; cached cover artwork strictly in `<data_dir>/media_cover/audiobooks/`

**Testing**: `pytest` + `pytest-asyncio` (unit tests with `>= 120`-item golden parser corpus, mocked-HTTP plugin contract tests, OpenAPI contract tests, ASGI end-to-end integration tests covering single `.m4b`, 10-file `.mp3`, duration-mismatch block & override, atomic upgrade, scanner, isolation, RBAC, and optional PostgreSQL migrations), `mypy --strict`, `ruff`, plus frontend `tsc --noEmit`, `vitest`, and Vite chunk build

**Target Platform**: Linux server / Docker containers (single-domain `audiobooks`, separate dedicated instances, or combined `movies,audiobooks` topologies)

**Project Type**: Full-stack modular web service (Python FastAPI backend + lazy-loaded React/TypeScript SPA)

**Performance Goals**:
- Audiobooks Release Parser evaluates 500 candidates in `< 150ms` (`>= 96%` golden corpus accuracy, `100%` eBook rejection)
- Bulk edit of up to 100 audiobooks completes atomically in `< 2s`
- Read-only audio probing and directory walking offloaded to bounded worker threads (`asyncio.to_thread`) so the event loop stays non-blocking

**Constraints**:
- Zero direct BitTorrent/NNTP transfers (Constitution Principle I)
- Strictly zero sidecar metadata/artwork writes (`metadata.json`, `metadata.opf`, `desc.txt`, `.nfo`, `cover.jpg`) and strictly zero embedded audio-tag mutations or FFmpeg transcoding/merging (Constitution Principle II)
- Zero footprint (no routes, no migrations, no plugins, no seeds, no jobs, no UI chunk loaded) when `audiobooks` is disabled (Constitution Principle III)
- No open SQLite write transactions held across `PluginExecutionGuard.execute(...)` calls (learned from Feature `006`)

**Scale/Scope**: Single-domain & combined homelab/fleet deployments managing hundreds to thousands of authors, series, and single/multi-file audiobooks (including 100+ part multi-disc releases)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Pre-Design Check | Post-Design Check | Verification Strategy |
|-----------|------------------|-------------------|----------------------|
| **I. Strict Download Delegation** | PASS — All grabs delegate to external Torrent (`qBittorrent`) or Usenet (`SABnzbd`) clients via `DownloadOrchestrationService` under `harvester-audiobooks`. | PASS — Confirmed in `contracts/openapi-audiobooks.yaml` (`/grab`, `/search`) and `research.md` R-03; zero direct payload downloads. | Integration tests assert grabs invoke mocked external clients and never fetch audio bytes over HTTP/BT/NNTP. |
| **II. Strict File-Organization Boundary** | PASS — Zero sidecar metadata/artwork writes and zero audio-tag mutations; read-only audio header inspection only. | PASS — `AudioInspector` (`research.md` R-01) opens audio files strictly read-only without `.save()`; non-audio download clutter classified as `"ignored"`; cached UI cover art strictly in `<data_dir>/media_cover/audiobooks/`. | Unit & integration tests assert mtime/sha256 immutability of source/hardlinked audio files and exact library folder file lists (zero `.json`/`.opf`/`.txt`/`.nfo`/`.jpg`). |
| **III. Composable Instance Isolation** | PASS — Independent Alembic branch, conditional built-in plugin exposure via `MediaModule.get_builtin_plugins()`, conditional jobs & health check, lazy-loaded UI workspace. | PASS — Verified in `data-model.md` (`audiobooks_0001_initial`), `contracts/audnexus-and-audiobooks-hooks.md`, and `quickstart.md` Scenarios A/B/C. | Isolation integration tests verify `movies`-only (zero audiobooks routes/plugins/jobs/tables), `audiobooks`-only, and combined `movies,audiobooks` modes. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS — Dedicated violet (`#8b5cf6`) Audiobooks workspace with Author → Series → Audiobook → Edition hierarchy and isolated root folders, MB/hour quality defs, naming, duration tolerance, and categories. | PASS — Confirmed across all 9 React sub-views (`research.md` R-07) and isolated `audiobooks_root_folders` / `audiobooks_preferences` tables (`data-model.md`). | Combined-mode integration & frontend tests assert editing Audiobooks settings never mutates Movies settings. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS — `AudnexusMetadataProviderPlugin` implements public `MetadataProviderPlugin` with Pydantic v2 `AudnexusConfig` and `PluginExecutionGuard` circuit-breaking. | PASS — Confirmed in `contracts/audnexus-and-audiobooks-hooks.md` §1; OpenLibrary fallback executes cleanly under guard with health warnings. | Mocked-HTTP contract tests cover ASIN lookup, Audible+Audnexus enrichment, OpenLibrary fallback, rate limits, and timeouts. |
| **VI. Non-Destructive, Deterministic File Ops** | PASS — Hardlink-first for torrents, atomic move for usenet, atomic stage-and-recycle-all upgrades, opt-in file delete/move, 2-step read-only Library Import Scanner. | PASS — Confirmed in `data-model.md` §3.3 (atomic staging + full manifest recycle) and `research.md` R-03/R-05. | Integration tests verify torrent hardlink preservation (same inode), usenet atomic move, MP3↔M4B zero-hybrid upgrade, and scanner zero-disk-mutation. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | PASS — Python 3.12+, `mypy --strict`, `ruff`, Pydantic v2 OpenAPI 3.1, `asyncio.to_thread` probing, golden parser corpus (`>= 120`), SQLite + optional PostgreSQL tests. | PASS — Full OpenAPI 3.1 contract in `contracts/openapi-audiobooks.yaml`, `mb_per_hour` typed in Pydantic v2, all tests planned in `quickstart.md`. | CI gate: `ruff`, `mypy --strict`, `pytest`, `tsc --noEmit`, `vitest`, `vite build`. |

## Project Structure

### Documentation (this feature)

```text
specs/007-media-audiobooks/
├── plan.md                                      # This file (/speckit-plan output)
├── research.md                                  # Phase 0 architectural decisions (R-01..R-08)
├── data-model.md                                # Phase 1 SQLAlchemy schema & state machines
├── quickstart.md                                # Phase 1 runnable validation & smoke guide
├── contracts/
│   ├── openapi-audiobooks.yaml                  # Phase 1 OpenAPI 3.1 contract (/api/v1/audiobooks/*)
│   └── audnexus-and-audiobooks-hooks.md         # Phase 1 plugin, importer, sizing & RBAC contracts
├── checklists/
│   └── requirements.md                          # Spec quality checklist (16/16 passed)
└── tasks.md                                     # Phase 2 output (/speckit-tasks — not created here)
```

### Source Code (repository root)

```text
pyproject.toml                                   # Add pure-Python `mutagen>=1.47,<2` + mypy override

src/media_harvester/
├── core/
│   ├── app.py                                   # Conditional AudiobooksService, jobs & AudiobooksHealthCheck wiring
│   ├── decisions/
│   │   ├── models.py                            # Add `"mb_per_hour"` to SizingMode
│   │   ├── specifications.py                    # Support `"mb_per_hour"` in SizeBoundsSpecification
│   │   ├── engine.py                            # Support `"mb_per_hour"` in DecisionEngine._ranking_key
│   │   └── defaults.py                          # Seed 10 MB/hour Audiobooks quality defs, 4 profiles & naming defaults
│   └── importing/
│       ├── naming.py                            # Fix `{Token:00}` all-zeros width precedence before `0(\d+)d?`
│       └── service.py                           # Add `register_domain_importer(media_type, handler)` hook
└── media/
    └── audiobooks/
        ├── __init__.py
        ├── module.py                            # AudiobooksMediaModule (migrations, parser, strategy, builtin plugin, router)
        ├── db_models.py                         # SQLAlchemy 2.x models (7 domain tables)
        ├── migrations/
        │   └── audiobooks_0001_initial.py       # Independent Alembic branch (`branch_labels=("audiobooks",)`)
        ├── schemas.py                           # Pydantic v2 request/response DTOs matching OpenAPI 3.1
        ├── metadata_provider.py                 # AudnexusMetadataProviderPlugin (Audnexus + Audible + OpenLibrary fallback)
        ├── parser.py                            # AudiobooksMediaParser (formats, bitrates, chapters, narrator, 100% eBook reject)
        ├── ordering.py                          # Natural numeric & disc+track sorting + multi-file part numbering
        ├── audioinfo.py                         # Strictly read-only Mutagen + optional ffprobe chapter inspector
        ├── strategy.py                          # AudiobooksImportStrategy (audio-only classification, naming tokens)
        ├── scanner.py                           # Two-step read-only Library Import Scanner (leaf/disc collapse + multi-M4B split)
        ├── calendar.py                          # Audiobooks calendar query & RFC 5545 `.ics` serializer
        ├── health.py                            # AudiobooksHealthCheck (root folders, metadata fallback, optional ffprobe)
        ├── service.py                           # AudiobooksService (CRUD, editions, search/grab, atomic import/upgrade, rename, bulk)
        └── router.py                            # FastAPI APIRouter mounted at `/api/v1/audiobooks`

frontend/src/workspaces/audiobooks/
├── index.tsx                                    # Lazy-loaded violet-accented Audiobooks workspace shell & tab router
├── AudiobooksLibraryView.tsx                    # Author / Grid / Table library + filters + atomic Bulk Edit/Delete
├── AuthorDetailView.tsx                         # Author detail, monitor policy (`none`/`future`/`all`), books & series
├── AudiobookDetailView.tsx                      # Editions/narrators selector, chapter & manifest inspector, interactive search, rename, delete
├── SeriesView.tsx                               # Series continuity, owned vs. missing progress, listening hours owned
├── AddAudiobookView.tsx                         # Search by Title/Author/Narrator/ASIN, monitor mode, edition/profile/root pickers
├── CalendarView.tsx                             # Month/Week/Agenda calendar + `.ics` subscription URL helper
├── WantedView.tsx                               # Missing & Cutoff Unmet tabs + batch search
├── LibraryImportView.tsx                        # Two-step read-only Library Import Scanner preview & commit
├── AudiobooksQueueView.tsx                      # Audiobooks Queue with Manual Import + `Override Duration Mismatch` modal
└── AudiobooksSettingsView.tsx                   # Isolated Audiobooks settings (root folders, naming, tolerance, profiles, metadata)

tests/
├── fixtures/
│   └── audiobooks_parser_corpus.json            # >= 120 golden real-world audiobook & eBook/music rejection test cases
├── unit/
│   ├── test_audiobooks_parser.py                # Golden corpus >=96% accuracy & 100% eBook rejection + mb_per_hour sizing
│   ├── test_audiobooks_audioinfo.py             # Read-only Mutagen + synthetic M4B/MP3 fixture probing & zero-mutation checks
│   └── test_audiobooks_ordering.py              # Natural numeric/disc sorting, `{PartNumber:00}` auto-widening & scanner grouping
├── contract/
│   ├── test_audnexus_provider_contract.py       # Mocked-HTTP Audnexus + Audible + OpenLibrary fallback & guard contracts
│   └── test_audiobooks_openapi_contract.py      # OpenAPI 3.1 route/schema parity & disabled-mode 404 verification
└── integration/
    ├── test_audiobooks_vertical_slice.py        # End-to-end M4B + 10-MP3 import, duration block/override, atomic upgrade, scanner, series, calendar, bulk, RBAC
    └── test_audiobooks_isolation.py             # Combined movies+audiobooks & dedicated single-mode isolation + optional PostgreSQL branch tests

frontend/src/workspaces/audiobooks/__tests__/
└── AudiobooksWorkspace.test.tsx                 # Vitest + Testing Library coverage for workspace rendering, views & isolation
```

**Structure Decision**: Extends the existing monorepo layout (`src/media_harvester/media/<domain>/` + `frontend/src/workspaces/<domain>/` + `tests/{unit,contract,integration}/`) established by Features `001`–`006`, keeping all Audiobooks code isolated in its domain package while adding minimal, domain-agnostic core capabilities (`mb_per_hour` sizing, `register_domain_importer` hook, and `{Token:00}` formatting fix).

## Complexity Tracking

No Constitution violations exist; all seven principles pass cleanly both pre-design and post-design.

| Design Choice | Why Needed | Simpler Alternative Rejected Because |
|---------------|------------|--------------------------------------|
| `ImportPipelineService.register_domain_importer` hook | Audiobooks require whole-set duration aggregation, tolerance blocking/override, and atomic all-or-nothing multi-file upgrade replacement (e.g., 20 MP3s ↔ 1 M4B). | Extending core's per-file loop with audiobook conditionals would leak domain logic into core and risk breaking Movies/future domains. |
| `mutagen>=1.47,<2` pure-Python runtime dependency | Reliable, strictly read-only duration, codec, bitrate, Nero `chpl` chapter, and embedded tag inspection across MP3/M4B/M4A/FLAC/OPUS/OGG without requiring `ffmpeg` in minimal containers. | Requiring `ffprobe` exclusively would break duration validation in slim containers lacking native binaries; hand-rolling VBR MP3/MP4/FLAC/Ogg binary parsers would be brittle. |
