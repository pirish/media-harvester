# Phase 1 Interface Contracts: Books (eBooks) Media Module (`010-media-books`)

**Base Prefix**: `/api/v1/books` (mounted strictly when `books` is enabled in `HARVESTER_ENABLED_MEDIA_TYPES`; returns 404 when disabled).
**Schema Standard**: OpenAPI 3.1 auto-generated via FastAPI + Pydantic v2 strict models.

---

## 1. RBAC Access Control Matrix

| Role | Permitted Books Operations |
|---|---|
| `readonly` | All `GET` endpoints (Authors, Books, Series, Editions, Files, Calendar, `.ics`, Wanted, Artwork cache, Naming config, Metadata Profiles, Root Folders, Queue/History/Blocklist) and `POST /naming/preview` |
| `curator` (scoped to `books`) | Everything in `readonly` PLUS: Metadata lookup, Add/Edit/Delete Authors & Books, Toggle Monitoring, Switch Edition, Refresh Metadata, Automatic/Interactive Search & Grab, Manual Import (including audited overrides), Organize/Rename preview & apply, Library Import Scan & Commit, Bulk Edit/Delete, Metadata Profiles CRUD, Books Naming & Quality/Release Profiles |
| `admin` | Everything in `curator` PLUS: Books Root Folders CRUD (`POST`/`DELETE`), filesystem-sensitive Import Settings (`multi_format_policy`, `flat_folder_mode`, recycle bin), and Book Metadata Provider plugin instances (`PUT /api/v1/plugins/instances/{id}`) |

---

## 2. REST Endpoints (`/api/v1/books/*`)

### Metadata Discovery & Cover Artwork
- `GET /api/v1/books/lookup?q={query}&mode={auto|isbn|title|author}`
  - Queries enabled Book Metadata Providers in priority order (`OpenLibrary` -> `Hardcover` -> `Google Books`) with automatic fallback (`Q1`).
  - Auto-detects ISBN-10/ISBN-13 inputs; caches cover artwork internally in `<data_dir>/cache/books/covers/` and returns `cover_url: "/api/v1/books/artwork/{cache_key}"`.
- `GET /api/v1/books/artwork/{cache_key}`
  - Serves internally cached cover artwork bytes (`image/jpeg` / `image/png`) for UI display only (Constitution Principle II).

### Authors, Series, Books & Editions
- `GET /api/v1/books/authors` — List tracked authors with filters (`search`, `monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `tag`, `status`), sorting, and book/owned counts.
- `POST /api/v1/books/authors` — Add an Author (or specific Book/ISBN) with `root_folder_id`, `quality_profile_id`, `metadata_profile_id`, `monitor_policy` (`all_books` | `future_books` | `specific_book` | `series_books` | `none`), optional `selected_book_external_id` / `selected_series_id`, `search_on_add`, and `tags`.
- `GET /api/v1/books/authors/{author_id}` — Author Detail including bibliography grouped by `series` (ordered by `series_position_num`) AND flat chronological list (`books`), series progress summaries, and owned format badges.
- `PUT /api/v1/books/authors/{author_id}` — Update Author (`monitored`, `monitor_policy`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `move_files: bool = False`, `tags`). Reassigning `metadata_profile_id` triggers immediate unowned-book re-evaluation (`Q4`).
- `DELETE /api/v1/books/authors/{author_id}?delete_files=false` — Safe delete (`delete_files=False` leaves disk untouched; `True` moves tracked files via recycle bin).
- `POST /api/v1/books/authors/{author_id}/refresh` — Refresh Author bibliography, series, and editions from priority Metadata Provider (skipped for `local_only=True`).
- `GET /api/v1/books/books` — Book / Shelf Grid listing with filters (`author_id`, `series_id`, `status`, `monitored`, `format`, `language`, `search`).
- `GET /api/v1/books/books/{book_id}` — Book Detail including all deduplicated `BookEdition` records, `selected_edition_id`, tracked `BookFile` records (with read-only inspected metadata snapshot), and Book History.
- `PUT /api/v1/books/books/{book_id}` — Update Book (`monitored`, `selected_edition_id`, `is_omnibus`, `tags`).
- `DELETE /api/v1/books/books/{book_id}?delete_files=false` — Safe delete Book.
- `PUT /api/v1/books/series/{series_id}` — Toggle Series monitoring (cascading to unowned member books when requested).

### Bulk Operations
- `PUT /api/v1/books/authors/bulk` — Atomic Bulk Edit across `author_ids` (`quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `move_files`, `monitored`, `add_tags`, `remove_tags`).
- `DELETE /api/v1/books/authors/bulk` — Atomic Bulk Delete (`author_ids`, `delete_files: bool = False`).
- `PUT /api/v1/books/books/bulk` — Atomic Bulk Edit across `book_ids` (`monitored`, `tags`).

### Search, Grab & Manual Import
- `POST /api/v1/books/books/{book_id}/search` — Trigger Automatic Search for a single book (returns evaluated candidates & grab result if approved).
- `POST /api/v1/books/authors/{author_id}/search` — Trigger Automatic Search for all monitored missing/cutoff-unmet books by author.
- `POST /api/v1/books/series/{series_id}/search` — Trigger Automatic Search for all monitored missing/cutoff-unmet books in series.
- `GET /api/v1/books/books/{book_id}/releases` — Interactive Search returning ranked `EvaluatedCandidateDTO` list with explicit rejections (including `LANGUAGE_NOT_ALLOWED`, `AUDIOBOOK_REJECTED`, quality/size/custom-format breakdowns).
- `POST /api/v1/books/books/{book_id}/grab` — Delegate chosen release candidate to external download client under isolated category `harvester-books`.
- `POST /api/v1/books/manual-import` — Custom Books Manual Import (strips scaffold route in `BooksMediaModule.build_router()`): accepts `source_path`, `book_id`, optional `edition_id`, optional `tracked_download_id`, `override_validation: bool = False`, and `override_reason: str | None` (`Q5`), validates & imports cleanly, logging any override in History.

### Calendar & Wanted
- `GET /api/v1/books/calendar?start=YYYY-MM-DD&end=YYYY-MM-DD&monitored_only=true&include_unmonitored=false` — Books Release Calendar entries with cover, author, series/position, release date, and status.
- `GET /api/v1/books/calendar.ics?monitored_only=true` — Read-only RFC 5545 iCalendar feed (supports `?apikey=...` via `require_calendar_access("books")` with secret redaction).
- `GET /api/v1/books/wanted/missing` — Paginated monitored books with `file_count == 0` and released (or undated).
- `GET /api/v1/books/wanted/cutoff-unmet` — Paginated monitored owned books whose highest-ranked owned `BookFile` is below the Quality Profile cutoff (`Q2`).
- `POST /api/v1/books/wanted/search` — Batch automatic search for selected `book_ids` (or all eligible when `search_all=true`).

### Organize/Rename & Two-Step Read-Only Library Import Scanner
- `POST /api/v1/books/organize/preview` — Dry-run rename preview for `author_id` or `book_id` showing `current_path -> target_path` changes without touching disk.
- `POST /api/v1/books/organize/apply` — Execute previewed moves/renames safely on disk and update `BookFile.relative_path`.
- `POST /api/v1/books/library-import/scan` — Step 1 strictly read-only scan of a `root_folder_id` (or `path`), returning proposed Author/Book/Edition matches, read-only embedded metadata, detected format/size, and flagged `unmatched` files with zero disk/DB writes.
- `POST /api/v1/books/library-import/commit` — Step 2 confirm selected items (with optional match overrides and `allow_local_unmatched: bool = False`) registering DB rows while leaving all files untouched on disk.
- `POST /api/v1/books/disk-sync` — Trigger on-demand Books Disk Sync to prune orphaned `BookFile` rows.

### Isolated Books Settings (Metadata Profiles, Naming, Root Folders)
- `GET /api/v1/books/root-folders` / `POST /api/v1/books/root-folders` / `DELETE /api/v1/books/root-folders/{id}` — Isolated Books Root Folders with live disk free-space reporting.
- `GET /api/v1/books/metadata-profiles` / `POST /api/v1/books/metadata-profiles` / `PUT /api/v1/books/metadata-profiles/{id}` / `DELETE /api/v1/books/metadata-profiles/{id}` — CRUD for `BookMetadataProfile`; `PUT` triggers immediate unowned-book re-evaluation (`Q4`).
- `GET /api/v1/books/naming` / `PUT /api/v1/books/naming` — Read/update Books Naming Configuration + `multi_format_policy` (`Q2`) + `flat_folder_mode`.
- `POST /api/v1/books/naming/preview` — Custom Books live dry-run preview (strips scaffold route in `BooksMediaModule.build_router()`) returning rendered paths across standalone book, series book, and flat drop-in examples.

---

## 3. Built-In Book Metadata Provider Plugin Contracts

All three implement `MetadataProviderPlugin` (`category="metadata"`) and are exposed strictly via `BooksMediaModule.get_builtin_plugins()` when `books` is enabled:

1. **`books.openlibrary` (`OpenLibraryConfig`)**:
   - `base_url: str = "https://openlibrary.org"`
   - `covers_base_url: str = "https://covers.openlibrary.org"`
   - `priority: int = 10` (ge=1, le=100)
   - `rate_limit_per_second: float = 2.0` (gt=0.0, le=20.0)
   - `user_agent: str = "MediaHarvester/0.1.0 (https://github.com/pirish/media-harvester)"`
2. **`books.hardcover` (`HardcoverConfig`)**:
   - `base_url: str = "https://api.hardcover.app/v1/graphql"`
   - `api_token: str = Field(default="", json_schema_extra={"secret": True})` (write-only masked)
   - `priority: int = 20` (ge=1, le=100)
   - `rate_limit_per_second: float = 1.0` (gt=0.0, le=10.0)
3. **`books.googlebooks` (`GoogleBooksConfig`)**:
   - `base_url: str = "https://www.googleapis.com/books/v1"`
   - `api_key: str = Field(default="", json_schema_extra={"secret": True})` (optional write-only masked)
   - `priority: int = 30` (ge=1, le=100)
   - `rate_limit_per_second: float = 2.0` (gt=0.0, le=20.0)

---

## 4. Lazy-Loaded Frontend Workspace Contract (`frontend/src/workspaces/books/`)

- Registered in `frontend/src/workspaces/registry.ts` under `"books"` via dynamic `import("./books")` so zero Books JS is fetched or evaluated when `books` is disabled.
- Distinct terracotta visual accent (`#ea580c`) and dedicated views:
  - Author Library (Grid & Table + atomic Bulk Edit / Bulk Delete)
  - Book / Shelf Grid
  - Author Detail (toggleable **By Series** vs. **Chronological**, Refresh, Edit, Organize/Rename, Safe Delete)
  - Book Detail (Editions table + selector, Owned Book Files with read-only inspected metadata, Interactive Search with language/quality rejection badges, History)
  - Add Author / Book / ISBN (unified search with ISBN auto-detection, cover preview, monitor policy, Root Folder, Quality Profile, Book Metadata Profile)
  - Books Calendar (Month/Week/Agenda + `.ics` subscription URL)
  - Wanted (Missing & Cutoff Unmet + batch search)
  - Library Import Scanner (2-step read-only preview + confirm with local unmatched opt-in)
  - Books Queue / Activity (with Manual Import modal supporting validation override & edition switch), History, Blocklist
  - Isolated Books Settings (Root Folders, Book Metadata Profiles, Naming & Multi-Format Policy with live dry-run preview, Metadata Provider priority & API keys, Quality Definitions/Profiles, Release/Custom Format Profiles, Indexers, Download Clients)
