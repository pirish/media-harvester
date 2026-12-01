# Implementation Plan: Decision Engine, Quality Profiles & File Import Pipeline

**Branch**: `005-decision-engine-import-pipeline` | **Date**: 2026-12-01 | **Spec**: [spec.md](spec.md)  
**Input**: Feature specification from `/specs/005-decision-engine-import-pipeline/spec.md`

## Summary

Implement Media Harvester's shared—yet strictly per-media-type isolated—intelligence and safe file-import pipeline:

1. **Per-Media Quality Definitions, Quality Profiles, Custom Formats & Release Profiles** (`src/media_harvester/core/decisions/`): Isolated starter seeds per enabled media type, domain-aware sizing modes (`mb_per_minute` with fallback runtime vs `total_mb` per Clarification Q1), multi-condition Custom Format rules (`all required AND >=1 optional` per Clarification Q2), and `must_contain`/`must_not_contain`/`preferred` Release Profiles.
2. **Deterministic Release Decision Engine**: Composable `ReleaseSpecification` pipeline evaluating 500 candidates in <150ms (`SC-001`) with 100% deterministic multi-factor ranking, transparent human-readable rejections, inline Interactive Search enrichment + standalone evaluation endpoint + Force Manual Grab override (Clarification Q3), and `MediaParser` extension hooks for domain modules `006`–`010`.
3. **Safe Naming Template Engine & Non-Destructive File Transfer / Import Pipeline** (`src/media_harvester/core/importing/`): Safe zero-`eval` token/conditional-block naming grammar with 100% accurate dry-run preview (`SC-003`), `asyncio.to_thread` + bounded-semaphore I/O, torrent hardlink-first with `.mh_partial_*` staged cross-volume copy fallback (`SC-002`), usenet atomic move with empty-folder cleanup, pre-transfer disk-space/write-stability/collision/sample/archive/executable guards (`SC-004`), relative-path upgrade recycle bin with opt-in `0`-day-default retention (Clarification Q4), optional POSIX permissions, Manual Import, Library Rename / Organize, `ImportStrategy` extension hooks, `ImportPipelineHealthCheck`, and immutable per-media History audit log.
4. **Workspace UI & RBAC**: Lazy-loaded per-enabled-domain workspace UI panels (`QualityProfilesPanel.tsx`, `ImportPipelinePanel.tsx`, and enriched `InteractiveSearchPanel.tsx`) with `admin`-only writes for filesystem-sensitive Import Settings (Clarification Q5).

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict` + `ruff`), TypeScript 5.x + React 19 + Vite 6 (frontend)  
**Primary Dependencies**: Existing stack only — FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic, `aiosqlite`, `asyncpg`, `structlog`, TanStack Query, Vitest + Testing Library (**zero new external dependencies**)  
**Storage**: SQLite (WAL mode default) and PostgreSQL (optional `db_schema` isolation) via Alembic migration `0005_decision_engine_and_import.py` (revises `0004_download_clients`)  
**Testing**: `pytest` + `pytest-asyncio` (unit tests incl. 500-candidate benchmark & parser/naming/transfer fixtures, contract tests + OpenAPI 3.1 live parity, integration tests covering SQLite + optional PostgreSQL `0005` migration, RBAC, disabled-domain `404` isolation, and end-to-end grab → import → upgrade → rename), plus Vitest UI tests  
**Target Platform**: Linux / Docker containers and POSIX/cross-platform homelab servers  
**Project Type**: Full-stack web application (FastAPI async API + lazy-loaded React/TypeScript SPA)  
**Performance Goals**: `SC-001` — 500 release candidates evaluated and ranked deterministically in <150ms; bounded disk I/O semaphore (`HARVESTER_IMPORT_IO_CONCURRENCY=4`) preventing async event-loop blocking  
**Constraints**: Zero direct BitTorrent/NNTP transfers (Principle I); zero sidecar metadata files or embedded tag writes (Principle II); zero routes/UI/seeds/jobs for disabled domains (Principle III); hardlink-safe non-destructive transfers (Principle VI)  
**Scale/Scope**: 5 independent media domain namespaces (`movies`, `audiobooks`, `tv`, `music`, `books`), 8 new relational tables, 17 new per-domain API paths (26 HTTP operations) plus inline `/search` enrichment, 2 new backend packages, 2 new workspace UI panels + enriched Interactive Search

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Pre-Design | Post-Design | Verification |
|---|---|---|---|
| **I. Strict Download Delegation** | PASS | PASS | Evaluates `ReleaseCandidate` metadata and imports completed local files only; zero BitTorrent/NNTP downloading. |
| **II. Strict File-Organization Boundary** | PASS | PASS | `SafeFileTransferEngine` & `ImportStrategy` inspect read-only and transfer allowlisted media files only; zero `.nfo`/`.opf`/`.json`/artwork writes and zero embedded tag mutations (`SC-005`). |
| **III. Composable Instance Isolation** | PASS | PASS | All routes mounted strictly on enabled `FoundationalMediaModule` routers (`404` for disabled domains); starter Quality Definitions/Profiles/Naming/ImportSettings seeded only for enabled domains; recycle bin cleanup task registered only for enabled domains. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Every table, API route, and lazy-loaded workspace UI panel is scoped strictly by `media_type`; zero cross-media leakage. |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | `MediaParser` and `ImportStrategy` protocols exposed on `MediaModule` so domain modules `006`–`010` specialize parsing/importing without core edits; invalid custom regexes validated at save time and guarded at runtime. |
| **VI. Non-Destructive, Deterministic File Operations** | PASS | PASS | Torrent hardlink-first (`os.link` + `st_ino` preserved) with `.mh_partial_*` staged copy fallback; usenet atomic move + cross-fs copy-verify-delete; pre-transfer disk space & collision checks; relative-path recycle bin on upgrades with opt-in `0`-day default purge. |
| **VII. Async-First Core, Strong Typing & Contract Testing** | PASS | PASS | `mypy --strict`, `ruff`, Pydantic v2 + OpenAPI 3.1 parity test, `asyncio.to_thread` + semaphore for all filesystem I/O, unit + benchmark + contract + integration + Vitest suites. |

## Project Structure

### Documentation (this feature)

```text
specs/005-decision-engine-import-pipeline/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/
│   └── requirements.md
└── contracts/
    ├── openapi-decisions-import.yaml
    └── media-decision-import-hooks.md
```

### Source Code (repository root)

```text
src/media_harvester/
├── core/
│   ├── config.py                         # Add import_io_concurrency=4, import_stability_check_ms=50
│   ├── app.py                            # Wire DecisionProfileService, ImportPipelineService, ImportPipelineHealthCheck, completion listener & per-enabled-media recycle cleanup task
│   ├── api/
│   │   └── schemas.py                    # Add Feature 005 OpenAPI 3.1 Pydantic schemas + inline Search decision fields
│   ├── db/
│   │   ├── models.py                     # Add 8 ORM tables (QualityDefinition .. MediaHistoryEvent)
│   │   └── migrations/versions/
│   │       └── 0005_decision_engine_and_import.py
│   ├── downloads/
│   │   └── models.py                     # Add "manual_import_required" to TrackedDownloadStatus
│   ├── modules/
│   │   └── contracts.py                  # Add optional get_media_parser() / get_import_strategy() hooks
│   ├── decisions/                        # NEW package
│   │   ├── __init__.py
│   │   ├── models.py
│   │   ├── defaults.py
│   │   ├── parser.py
│   │   ├── specifications.py
│   │   ├── engine.py
│   │   └── service.py
│   └── importing/                        # NEW package
│       ├── __init__.py
│       ├── models.py
│       ├── naming.py
│       ├── strategy.py
│       ├── transfer.py
│       ├── health.py
│       └── service.py
└── media/
    └── _scaffold.py                      # Enrich /search inline + mount all Feature 005 per-media endpoints strictly on enabled domains

frontend/src/
├── api/client.ts                         # Typed Feature 005 API methods & DecisionResult types
├── components/
│   ├── InteractiveSearchPanel.tsx        # Decision Engine badges, scores, rejection reasons & Force Manual Grab
│   ├── QualityProfilesPanel.tsx          # NEW: Quality Definitions, Quality Profiles, Custom Formats & Release Profiles
│   └── ImportPipelinePanel.tsx           # NEW: Naming Templates + Preview, admin-only Import Settings, Manual Import, Library Rename & History
├── workspaces/WorkspaceShell.tsx         # Embed QualityProfilesPanel & ImportPipelinePanel per enabled workspace
└── DecisionsImport.test.tsx              # NEW: Vitest UI tests for Feature 005

tests/
├── unit/
│   ├── test_decision_engine.py           # Spec rules, Q1 sizing, Q2 CF logic, deterministic ranking & 500-candidate <150ms benchmark (SC-001)
│   ├── test_naming_template_engine.py    # Token parsing, optional collapsing blocks, sanitization & SC-003 preview parity
│   └── test_safe_file_transfer.py        # Hardlink inode preservation, cross-fs EXDEV staged copy + partial cleanup, usenet move, recycle bin, disk-space & collision guards (SC-002, SC-004, SC-005)
├── contract/
│   └── test_decisions_import_contract.py # MediaParser/ImportStrategy protocol compliance + OpenAPI 3.1 live schema parity
└── integration/
    ├── test_decision_profiles_api.py     # Per-media isolation, starter seeding, CRUD, inline search + Force Manual Grab, RBAC & 404 disabled domains
    └── test_import_pipeline_e2e.py       # Feature 004 download.completed -> hardlink/move import -> upgrade recycle bin -> Library Rename -> Manual Import -> Health Check -> History + SQLite & optional PostgreSQL 0005 migration
```

## Complexity Tracking

No Constitution violations or exceptions required. All 7 principles are satisfied natively with zero new external dependencies.
