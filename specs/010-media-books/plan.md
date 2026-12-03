# Implementation Plan: Books (eBooks) Media Module (`010-media-books`)

**Branch**: `010-media-books` | **Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/010-media-books/spec.md`

## Summary

Deliver the self-contained **Books (eBooks) Media Module** (`media_type="books"`, terracotta `#ea580c` workspace) achieving Readarr eBook parity while preserving strict architectural separation from Audiobooks (`007`) and all other domains. The module introduces 8 isolated `books_*` relational tables (`books_0001_initial`), three pluggable `MetadataProviderPlugin` integrations (zero-key **OpenLibrary** default + optional **Hardcover** and **Google Books** queried in configurable priority order with automatic fallback), a Books Release Parser with 100% Audiobook rejection and first-class language filtering in the Decision Engine, a strictly read-only eBook & comic structural/metadata probe (`EPUB`/`KEPUB`, `PDF`, `MOBI`/`AZW3`, `CBZ`/`CBR`, `FB2`/`DJVU`/`TXT`/`RTF`) executed in `asyncio.to_thread()`, configurable multi-format bundle & upgrade semantics (`import_best_format_only` vs. `import_all_allowed_formats`), hierarchical & flat drop-in naming templates, two-step read-only Library Import Scanner, Calendar (`.ics`), Wanted queues, atomic Bulk Edit, and a lazy-loaded React/TypeScript Books workspace.

## Technical Context

**Language/Version**: Python 3.12+ (backend, `mypy --strict`, `ruff`), TypeScript 5.x + React 18 + Vite (frontend, `tsc --noEmit`)
**Primary Dependencies**: FastAPI, Pydantic v2, SQLAlchemy 2.x async, Alembic, `httpx`, `defusedxml` (already installed, EPUB OPF / FB2 / ComicInfo XML), `pypdf>=5.0,<7` (new pure-Python zero-native-dep read-only PDF structural & `/Info`/XMP reader), stdlib `zipfile`/`struct` (EPUB/CBZ/MOBI/AZW3/CBR read-only headers)
**Storage**: SQLite (WAL mode default) and PostgreSQL 16+ via SQLAlchemy 2.x async + isolated Alembic branch `books_0001_initial` (8 `books_*` tables); cover artwork cached exclusively in `<data_dir>/cache/books/covers/`
**Testing**: `pytest` + `pytest-asyncio` (unit + 120+ golden parser corpus + mocked-HTTP plugin contract tests + async ASGI SQLite/PostgreSQL E2E & disabled-mode isolation tests); Vitest + React Testing Library (frontend workspace tests)
**Target Platform**: Linux server / Docker / Kubernetes (Helm chart compatible) + modern web browsers
**Project Type**: Modular full-stack web service (Python FastAPI backend + Vite React/TypeScript SPA)
**Performance Goals**: Local curation workflows (search-to-add, series bibliography view, Interactive Search evaluation, atomic Bulk Edit across 100 authors) `< 2s`; read-only file probing non-blocking via `asyncio.to_thread()`
**Constraints**: Zero direct BitTorrent/NNTP transfers; zero `.opf`/`.nfo`/`.json`/`cover.jpg` sidecar writes in user Books folders; zero embedded tag mutations; zero DRM removal/format conversion; zero external Calibre/Kavita/Komga DB writes; zero runtime/DB/UI footprint when `books` is disabled
**Scale/Scope**: Complete vertical slice replacing `src/media_harvester/media/books/module.py` and `frontend/src/workspaces/books/index.tsx` scaffolds across ~16 backend modules, 10 Books quality tiers / 4 starter profiles, 3 built-in metadata provider plugins, 10+ frontend views, and comprehensive test suites

## Constitution Check

*GATE: Evaluated before Phase 0 research and re-verified post-Phase 1 design.*

| Principle | Pre-Research | Post-Design | Verification Mechanism |
|---|---|---|---|
| **I. Strict Download Delegation (Zero Direct Transfers)** | PASS | PASS | All Books grabs delegate exclusively through `DownloadOrchestrationService` (`harvester-books` category) using validated `.torrent`/magnet/`.nzb` descriptors; zero BitTorrent/NNTP sockets or direct payload downloads. |
| **II. Strict File-Organization Boundary** | PASS | PASS | `ebook_probe.py` opens files strictly read-only (`"rb"` / `ZipFile(..., "r")`). `BooksImportStrategy` and `BooksNamingEngine` forbid `.opf`/`.nfo`/`.json`/`cover.jpg` sidecar writes; covers cache solely in `<data_dir>/cache/books/covers/`; zero embedded metadata edits, zero DRM removal/conversion, zero Calibre DB touches. |
| **III. Composable Instance Isolation & Scalability** | PASS | PASS | `BooksMediaModule`, its 3 built-in metadata plugins, `books_0001_initial` migration, `BooksService`, `BooksHealthCheck`, `books_disk_sync` job, starter profiles, and lazy `books-*.js` frontend chunk load **only** when `"books"` is enabled. |
| **IV. Dedicated Domain Interfaces & Isolated Settings** | PASS | PASS | Dedicated terracotta (`#ea580c`) `/books/*` workspace, `/api/v1/books/*` namespace, `books_root_folders`, `books_metadata_profiles`, `books_naming_config`, Books quality definitions/profiles, `7020`/`7000` indexer categories, `harvester-books` client category; zero cross-domain imports (explicitly isolated from `audiobooks`). |
| **V. Plugin-First Extensibility & Fault Isolation** | PASS | PASS | `OpenLibraryMetadataProviderPlugin`, `HardcoverMetadataProviderPlugin`, and `GoogleBooksMetadataProviderPlugin` all implement `MetadataProviderPlugin` with Pydantic v2 declarative schemas, write-only masked secrets, rate limiting, and `PluginExecutionGuard` circuit breaking. |
| **VI. Non-Destructive, Deterministic Library File Operations** | PASS | PASS | Torrent hardlink default (cross-FS copy fallback), Usenet atomic move, recycle-bin-protected upgrades (`import_best_format_only` vs. `import_all_allowed_formats`), non-destructive delete (`delete_files=False` default), Remote Path Mapping reuse, and two-step read-only Library Import Scanner. |
| **VII. Pythonic Async-First Core, Strong Typing & Contract-First Testing** | PASS | PASS | Python 3.12+ strict typing (`mypy --strict`, `ruff`), `asyncio.to_thread()` for all `ebook_probe` & disk-scan I/O, OpenAPI 3.1 Pydantic v2 schemas, 120+ golden parser corpus (`>= 96%` accuracy, `100%` audiobook rejection), mocked-HTTP contract tests for all 3 providers, and SQLite/PostgreSQL E2E + isolation tests. |

**Gate Result**: **ALL 7 PRINCIPLES PASS** — zero violations, zero exceptions required.

## Project Structure

### Documentation (this feature)

```text
specs/010-media-books/
├── spec.md                     # Feature specification (clarified 5/5)
├── checklists/
│   └── requirements.md         # 16/16 Spec Quality Checklist
├── plan.md                     # This implementation plan
├── research.md                 # Phase 0 architectural & library decisions
├── data-model.md               # Phase 1 relational schema (8 books_* tables)
├── quickstart.md               # Phase 1 end-to-end validation guide
└── contracts/
    └── books-api.md            # Phase 1 REST, RBAC, plugin & UI contracts
```

### Source Code (repository root)

```text
pyproject.toml                                          # Add pure-Python pypdf>=5.0,<7

src/media_harvester/
├── core/
│   ├── app.py                                          # Wire BooksService, domain importer, fallback search, health check & disk-sync strictly when books enabled
│   └── decisions/
│       ├── defaults.py                                 # Expand books quality definitions (10 tiers), 4 starter profiles, naming & extensions
│       ├── models.py                                   # Add optional allowed_languages: list[str] to DecisionContext
│       └── specifications.py                           # Add backward-compatible LanguageAllowedSpecification (no-op when allowed_languages empty)
└── media/books/
    ├── __init__.py
    ├── module.py                                       # BooksMediaModule (migrations, parser, strategy, 3 builtin metadata plugins, custom router)
    ├── db_models.py                                    # 8 SQLAlchemy 2.x async ORM models (books_*)
    ├── migrations/
    │   └── books_0001_initial.py                       # Isolated Alembic migration branch (SQLite + PostgreSQL)
    ├── schemas.py                                      # Strict Pydantic v2 API request/response DTOs
    ├── metadata_providers.py                           # OpenLibrary (zero-key), Hardcover, Google Books MetadataProviderPlugins + ISBN dedup
    ├── parser.py                                       # BooksMediaParser (10+ ebook/comic formats, retail/scan, language, ISBN, omnibus, 100% audiobook rejection)
    ├── ebook_probe.py                                  # Strictly read-only EPUB/KEPUB, PDF, MOBI/AZW3, CBZ/CBR, FB2/DJVU/TXT/RTF probe in asyncio.to_thread()
    ├── naming.py                                       # Hierarchical & flat drop-in Books naming engine + live preview + forbidden sidecar guardrails
    ├── monitoring.py                                   # BookMetadataProfile evaluation, edition scoring & unowned-book re-evaluation (Q4)
    ├── strategy.py                                     # BooksImportStrategy (ebook classification, audiobook & sidecar exclusion)
    ├── scanner.py                                      # Two-step read-only Library Import Scanner (Step 1 preview, Step 2 non-destructive commit)
    ├── calendar.py                                     # RFC 5545 Books Calendar `.ics` generator
    ├── health.py                                       # BooksHealthCheck (root folders, metadata provider health, naming/import readiness)
    ├── service.py                                      # BooksService (orchestration, priority fallback lookup, search/grab, verified import, upgrades, bulk edit, disk sync)
    └── router.py                                       # FastAPI `/api/v1/books/*` endpoints with strict RBAC enforcement

frontend/src/workspaces/books/
├── index.tsx                                           # Lazy-loaded terracotta Books workspace shell & sub-navigation
├── api.ts                                              # Typed Books API client & interfaces
├── AuthorLibraryView.tsx                               # Author Grid & Table with filtering, sorting, atomic Bulk Edit / Bulk Delete
├── BookShelfView.tsx                                   # Book / Shelf Grid view with format, language & status badges
├── AuthorDetailView.tsx                                # Bibliography toggleable By Series (ordered) vs. Chronological + Refresh/Edit/Organize/Delete
├── BookDetailView.tsx                                  # Edition selector, owned files (read-only inspected metadata), Interactive Search, History
├── AddBookView.tsx                                     # Unified Author / Book / ISBN search with monitor policy, Root Folder & Profile pickers
├── CalendarView.tsx                                    # Books Release Calendar + `.ics` subscription panel
├── WantedView.tsx                                      # Missing & Cutoff Unmet books with batch search
├── LibraryImportView.tsx                               # 2-step read-only Library Import Scanner with manual match & local opt-in
├── BooksQueueView.tsx                                  # Books Queue (with Manual Import override modal), History & Blocklist
├── BooksSettingsView.tsx                               # Isolated Root Folders, Book Metadata Profiles, Naming/Multi-Format Policy + preview, Metadata Providers, Profiles
└── __tests__/
    └── BooksWorkspace.test.tsx                         # Vitest + RTL workspace & isolation tests

tests/
├── unit/books/
│   ├── test_books_parser_corpus.py                     # 120+ golden corpus (>=96% accuracy) + 100% audiobook rejection
│   ├── test_books_probe.py                             # Read-only EPUB/PDF/MOBI/AZW3/CBZ/corrupt fixtures + SHA-256 immutability check
│   ├── test_books_naming.py                            # Hierarchical, standalone collapse, flat drop-in, sanitization & sidecar guardrails
│   └── test_books_monitoring.py                        # ISBN normalization/dedup, BookMetadataProfile filtering & unowned re-evaluation (Q4)
├── contract/
│   └── test_books_metadata_providers.py                # Mocked HTTP contracts for OpenLibrary, Hardcover, Google Books + secret redaction + fallback
└── integration/
    ├── test_books_e2e.py                               # Full Books-only E2E: lookup -> search -> language reject -> grab -> probe -> import -> upgrades (Q2/Q5) -> scanner -> calendar -> bulk edit -> RBAC
    └── test_books_isolation.py                         # Zero-footprint disabled mode, zero cross-media settings leakage, SQLite + optional PostgreSQL migrations
```

**Structure Decision**: Extends the existing monorepo domain-module layout (`src/media_harvester/media/<domain>/` + `frontend/src/workspaces/<domain>/` + `tests/{unit,contract,integration}/`), identical to Features `006`–`009`. Every Books file lives strictly under `media/books/` and `workspaces/books/` except minimal, backward-compatible core hooks (`core/app.py` conditional bootstrap, `core/decisions/defaults.py` Books seeds, and optional `allowed_languages` on `DecisionContext` / `LanguageAllowedSpecification`).

## Complexity Tracking

No Constitution violations or complexity exceptions are required. All design choices strictly uphold Principles I–VII using established platform abstractions.
