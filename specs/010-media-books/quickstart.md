# Quickstart Validation Guide: Books (eBooks) Media Module (`010-media-books`)

This guide defines the concrete runnable checks that prove Feature `010` works end-to-end across backend, plugins, migrations, isolation, and frontend.

## 1. Prerequisites & Environment Setup

```bash
uv sync --extra dev
cd frontend && npm ci && cd ..
```

Verify static analysis and existing tests remain green before and after changes:

```bash
uv run ruff check src tests examples
uv run mypy src tests examples
cd frontend && npx tsc --noEmit && cd ..
```

## 2. Unit & Golden Corpus Validation (`SC-001`, `SC-004`, `FR-004`, `FR-008`, `FR-009`)

Run Books unit tests covering:
- **120+ Golden Release Parser Corpus**: `>= 96%` accuracy across EPUB, KEPUB, AZW3, MOBI, PDF, CBZ, CBR, DJVU, FB2, retail/scan, language tags, ISBNs, and Omnibus/Box Set releases, plus **100% rejection** of Audiobook-only releases (`M4B`, `MP3 Audiobook`, `Unabridged`, `Narrated by`).
- **Read-Only eBook Probe**: Valid fixture `.epub` (OPF title/author/ISBN/language), valid `.pdf` (header + `/Info`), valid `.mobi`/`.azw3` (PalmDB/MOBI/EXTH headers), valid `.cbz` (ZIP + `ComicInfo.xml`), plus 100% blocking of corrupt/truncated `.epub`, fake `.pdf`, and empty files with byte-identical pre/post SHA-256 hashes.
- **Books Naming Engine**: Hierarchical series layout, standalone collapsing, flat drop-in mode, and illegal-character sanitization with zero sidecar allowances.
- **Book Metadata Deduplication & Profile Filtering**: ISBN-10/13 normalization, study-guide exclusion, minimum page count, and unowned-book re-evaluation (`Q4`).

```bash
uv run pytest tests/unit/books/ -v
```

## 3. Metadata Provider Plugin Contract Tests (`FR-002`, `Q1`)

Run mocked-HTTP contract tests validating all three built-in `MetadataProviderPlugin` implementations (`books.openlibrary`, `books.hardcover`, `books.googlebooks`), JSON Schema secret redaction (`api_token`, `api_key`), priority fallback ordering, rate limiting, and fault isolation:

```bash
uv run pytest tests/contract/test_books_metadata_providers.py -v
```

## 4. End-to-End Integration & Isolation Tests (`SC-002`–`SC-008`)

Run full async ASGI integration tests verifying:
- **Dedicated `HARVESTER_ENABLED_MEDIA_TYPES=books` E2E Flow**: Add Author/Book via mocked OpenLibrary -> Search mocked Torznab/Newznab -> Reject wrong-language candidates (`Language Spanish not allowed by Books profile`, `Q3`) -> Grab to mocked qBittorrent/SABnzbd (`harvester-books`) -> Read-only inspect real `.epub` fixture -> Hardlink/move import -> Verify byte-identical SHA-256 hash, zero `metadata.opf`/`cover.jpg`/`.nfo` sidecars, and zero external DB writes.
- **Multi-Format Bundle & Upgrade Flows (`Q2`, `SC-005`)**: Both `import_best_format_only` (PDF -> EPUB replaces all prior files via recycle bin) and `import_all_allowed_formats` (keeps distinct allowed formats, evaluates cutoff against highest-ranked owned format, replaces only same-format on upgrade).
- **Embedded Metadata Mismatch & Manual Override (`Q5`)**: Untagged PDF auto-imports cleanly; contradicting ISBN/language blocks auto-import and succeeds with audited Manual Import override.
- **Two-Step Read-Only Library Import Scanner & Disk Sync (`SC-006`)**: Zero files created/modified during Step 1 scan and Step 2 registration; externally removed file pruned cleanly on Disk Sync.
- **Calendar `.ics`, Wanted, Bulk Edit (`< 2s` for 100 authors, `SC-008`), & RBAC (`readonly`, `books` `curator`, `admin`)**.
- **Disabled-Mode Isolation (`SC-007`)**: Boot with `HARVESTER_ENABLED_MEDIA_TYPES=movies` -> `404` on `/api/v1/books/*`, zero `books_*` tables/jobs/plugins/profiles, zero settings leakage.
- **SQLite & Optional PostgreSQL Migrations (`books_0001_initial`)**.

```bash
uv run pytest tests/integration/test_books_e2e.py tests/integration/test_books_isolation.py -v
```

## 5. Dedicated Books Frontend Verification

```bash
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
ls -lh dist/assets/books-*.js
```

Expected: Zero TypeScript errors, all Vitest suites passing (including `frontend/src/workspaces/books/__tests__/`), and an isolated lazy-loaded `books-*.js` production chunk.

## 6. Interactive Smoke Boot (Dedicated Books Mode)

```bash
HARVESTER_ENABLED_MEDIA_TYPES=books HARVESTER_DATA_DIR=/tmp/harvester-books-smoke \
  uv run media-harvester serve --port 8765
```

Open `http://127.0.0.1:8765/books` to confirm only the terracotta **Books** workspace renders in navigation, OpenLibrary search works with zero API key, and `/api/v1/movies/*`, `/api/v1/tv/*`, `/api/v1/audiobooks/*`, and `/api/v1/music/*` return `404`.
