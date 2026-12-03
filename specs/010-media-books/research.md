# Phase 0 Research: Books (eBooks) Media Module (`010-media-books`)

**Date**: 2026-12-02
**Branch**: `010-media-books`
**Spec**: [spec.md](spec.md)

## 1. Read-Only eBook & Comic Inspection (`ebook_probe.py`)

- **Decision**: Implement a strictly read-only inspection module `src/media_harvester/media/books/ebook_probe.py` executing all filesystem I/O inside `asyncio.to_thread()` (Constitution Principle VII), covering:
  - **EPUB / KEPUB (`.epub`, `.kepub`, `.kepub.epub`)**: Pure-Python `zipfile.ZipFile(..., "r")` + `defusedxml.ElementTree` (already in `pyproject.toml`) to verify archive integrity (`testzip()` on container/OPF), check `mimetype` (`application/epub+zip`), parse `META-INF/container.xml` -> `<rootfile full-path="...">`, and extract `<dc:title>`, `<dc:creator>`, `<dc:language>`, `<dc:publisher>`, `<dc:date>`, `<dc:identifier>` (ISBN-10/ISBN-13 normalization), and Calibre series `<meta>` tags strictly read-only. Never opens files for writing; never modifies ZIP contents.
  - **PDF (`.pdf`)**: Validate leading `%PDF-` magic header and non-empty file size, then inspect via `pypdf` (`pypdf>=5.0,<7`, pure-Python, zero native deps, typed with `py.typed`) in read-only mode (`PdfReader(path, strict=False)`) to verify readable document structure (catching truncated/corrupted PDFs and encrypted/unreadable PDFs cleanly), page count, and `/Info` + XMP metadata (`/Title`, `/Author`, `/Subject`, ISBN pattern extraction, language tag).
  - **MOBI / AZW3 / KF8 (`.mobi`, `.azw3`, `.prc`)**: Pure-Python read-only PalmDB + MOBI + EXTH binary header parser (`struct.unpack`) validating `BOOKMOBI` / `TEXtREAd` type/creator signature at byte offset 60, reading PalmDB record 0, full name offset/length, language code from MOBI header, and EXTH metadata records (`100` Author, `101` Publisher, `104` ISBN, `113`/`504` ASIN, `503` Updated Title, `524` Language). Zero native dependencies and strictly read-only.
  - **CBZ / CBR (`.cbz`, `.cbr`)**: For `.cbz`, `zipfile.ZipFile` structural check verifying valid ZIP archive with at least one image entry (`.jpg`, `.jpeg`, `.png`, `.webp`, `.gif`) and optional read-only `ComicInfo.xml` (`defusedxml`) extraction (`Title`, `Series`, `Number`, `Writer`, `LanguageISO`, `Year`, `PageCount`). For `.cbr`, read-only RAR4 (`Rar!\x1a\x07\x00`) / RAR5 (`Rar!\x1a\x07\x01\x00`) magic header and non-empty structural validation (zero native `unrar` binary requirement).
  - **FB2 / DJVU / TXT / RTF (`.fb2`, `.djvu`, `.txt`, `.rtf`)**: `.fb2` parsed read-only with `defusedxml` (`<title-info>` title, author, lang, series, ISBN); `.djvu` validated for `AT&TFORM` magic header; `.rtf` validated for `{\rtf` header; `.txt` validated as non-empty readable UTF-8/Latin-1 text.
- **Rationale**: Zero C extensions or external CLI tools required; 100% deterministic across Linux containers and dev environments; guarantees Principle II (strictly read-only, zero tag mutations) and Principle VII (non-blocking async I/O via `asyncio.to_thread()`).
- **Alternatives Considered**:
  - `ebooklib` / `calibre` CLI (`ebook-meta`): Rejected — `calibre` is a massive native dependency and violates our lightweight Python-native boundary; `ebooklib` is loosely typed and unmaintained for strict `mypy`.
  - Pure-regex PDF scanning without `pypdf`: Rejected — fails on compressed `/ObjStm` PDFs and cannot reliably detect truncated xref tables or corrupt streams.

## 2. Built-In Pluggable Book Metadata Providers (`metadata_providers.py`)

- **Decision**: Ship three built-in `MetadataProviderPlugin` classes registered ONLY via `BooksMediaModule.get_builtin_plugins()` when `books` is enabled (Principle III & V):
  1. **`OpenLibraryMetadataProviderPlugin`** (`plugin_id="books.openlibrary"`, default enabled, **zero API key required**):
     - Queries OpenLibrary Search API (`/search.json`, ISBN direct `/isbn/{isbn}.json`), Works API (`/works/{key}.json`), Editions API (`/works/{key}/editions.json`), and Authors API (`/authors/{key}.json`, `/authors/{key}/works.json`).
     - Supports configurable `base_url` (default `https://openlibrary.org`), `covers_base_url` (default `https://covers.openlibrary.org`), `priority` (default `10`), `rate_limit_per_second` (default `2.0`), and descriptive `User-Agent`.
  2. **`HardcoverMetadataProviderPlugin`** (`plugin_id="books.hardcover"`, optional, requires user-supplied `api_token` write-only secret):
     - Queries Hardcover GraphQL API (`https://api.hardcover.app/v1/graphql`) with Bearer token for search (by title, author, or ISBN), author bibliography, native series & position links, and edition ISBN/ASIN/language/page-count lists.
     - Configurable `base_url`, `api_token` (secret), `priority` (default `20`), and rate limit.
  3. **`GoogleBooksMetadataProviderPlugin`** (`plugin_id="books.googlebooks"`, optional, works with optional user-supplied `api_key` write-only secret):
     - Queries Google Books Volumes API (`https://www.googleapis.com/books/v1/volumes`) supporting `isbn:{isbn}`, `inauthor:`, `intitle:`, and direct volume lookup `/volumes/{id}`.
     - Configurable `base_url`, `api_key` (optional secret), `priority` (default `30`), and rate limit.
  - **Priority & Fallback Orchestration (Q1)**: `BooksService` resolves all enabled `books.*` metadata plugin instances sorted by ascending `priority` (default order: OpenLibrary -> Hardcover -> Google Books, customizable by operator). Queries invoke the highest-priority enabled provider through `PluginExecutionGuard`; on error, circuit-open, or empty result, automatically falls back to the next enabled provider.
  - **Cover Artwork Cache (Principle II)**: Downloaded cover thumbnails are stored exclusively inside `<data_dir>/cache/books/covers/<sha256>.jpg` and served via `/api/v1/books/artwork/{cache_key}`—NEVER written into user Books root folders.
  - **ISBN Normalization & Edition Deduplication**: Normalize ISBN-10 <-> ISBN-13 (stripping hyphens/spaces, validating check digits, converting 978-prefix ISBN-10 to canonical ISBN-13). Group duplicate editions by canonical ISBN-13 / ASIN / normalized `(title, language, publisher)` and score completeness (`cover` + `language` + `isbn13` + `publisher` + `page_count` + `publication_date`) so the richest edition wins automatically.
- **Rationale**: Satisfies FR-002 and Q1 while dogfooding the exact `MetadataProviderPlugin` contract and `PluginExecutionGuard` fault isolation.
- **Alternatives Considered**:
  - Single merged provider querying all three APIs concurrently on every search: Rejected in Q1 — slower, hits rate limits unnecessarily, and creates cross-catalog ID confusion; priority ordering with fallback is faster and deterministic.

## 3. Books Release Parser, Quality Definitions & Strict Language Filtering

- **Decision**:
  - **Quality Definitions (`core/decisions/defaults.py`)**: Expand the existing `books` starter definitions (currently 5 tiers) to cover the full FR-005 eBook & Comic format spectrum in `total_mb` sizing mode:
    - `txt_rtf` (`TXT/RTF`, rank 5), `djvu` (`DJVU`, rank 8), `pdf` (`PDF`, rank 10), `fb2` (`FB2`, rank 15), `mobi` (`MOBI`, rank 20), `azw3` (`AZW3`, rank 30), `kepub` (`KEPUB`, rank 35), `epub` (`EPUB`, rank 40), `cbr` (`CBR`, rank 45), `cbz` (`CBZ`, rank 50).
  - **Starter Quality Profiles (`core/decisions/defaults.py`)**: Seed 4 isolated Books profiles strictly when `books` is enabled:
    - `eBook Preferred` (default; cutoff `epub`, allowed: `pdf`, `mobi`, `azw3`, `kepub`, `epub`)
    - `Kindle Preferred` (cutoff `azw3`, allowed: `pdf`, `mobi`, `epub`, `azw3`)
    - `Comics/Graphic Novels` (cutoff `cbz`, allowed: `pdf`, `cbr`, `cbz`)
    - `Any eBook` (cutoff `epub`, allowed: all 10 book/comic tiers)
  - **`BooksMediaParser` (`media/books/parser.py`)**: Implements `MediaParser` (`parse_release()` & `matches_target()`):
    - **100% Audiobook Rejection (`SC-001`)**: Explicitly detects and marks audiobook-only releases (`\baudiobook\b`, `\bunabridged\b`, `\babridged\s+audio\b`, `\bm4b\b`, `\bmp3\b` without ebook format, `\bm4a\b`, `\bnarrated\s+by\b`, `\bread\s+by\b`, category `3030` without `7000`/`7020`) as `quality_id="audiobook_rejected"` / `extra_tokens["is_audiobook"] = True`, causing `matches_target()` to reject with explicit reason `"Audiobook release rejected by Books parser"`.
    - **Format, Retail/Scan, ISBN, Language & Omnibus Extraction**: Detects all 10+ formats (`EPUB`, `KEPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `DJVU`, `FB2`, `TXT`, `RTF`), `Retail` vs. `Scan`/`OCR` tags, ISBN-10/ISBN-13 tokens, explicit language markers (`[Spanish]`, `(ES)`, `[German]`, `(DE)`, `[French]`, `(FR)`, `[Italian]`, `(IT)`, `[Portuguese]`, `(PT)`, `[Russian]`, `(RU)`, `[Japanese]`, `(JP)`, `[English]`, `(EN)`, etc.) with `extra_tokens["language_explicit"]` boolean, and Omnibus/Collection/Box Set markers (`Omnibus`, `Box Set`, `Books 1-3`, `Trilogy`, `Complete Series`, `Anthology`, `Collection`) via `extra_tokens["is_omnibus"]`.
  - **Language Filtering in Decision Engine (`core/decisions/models.py` + `core/decisions/specifications.py`)**:
    - Add backward-compatible optional field `allowed_languages: list[str] = Field(default_factory=list)` to `DecisionContext` and a `LanguageAllowedSpecification` to `DEFAULT_SPECIFICATIONS` (no-op whenever `allowed_languages` is empty, preserving 100% compatibility with Movies/TV/Audiobooks/Music).
    - Per **Q3**: If `parsed.extra_tokens.get("language_explicit", False)` is `False` (untagged release), treat as compatible with the profile's default language; if `True` and `parsed.language` is not in normalized `allowed_languages`, emit `DecisionRejection(code="LANGUAGE_NOT_ALLOWED", message=f"Language {display_lang} not allowed by Books profile", severity="permanent")`.
- **Rationale**: Keeps language rejection first-class across Automatic Search, Interactive Search, and RSS Sync with dedicated `LANGUAGE_NOT_ALLOWED` rejection codes and zero leakage into other media domains.
- **Alternatives Considered**:
  - Encoding language rules as ad-hoc Release Profiles: Rejected — brittle, loses clean per-Author Book Metadata Profile linkage, and cannot produce canonical `"Language Spanish not allowed by Books profile"` messages consistently.

## 4. Multi-Format Bundle Policy, Upgrades & Embedded Metadata Validation (`Q2`, `Q5`)

- **Decision**:
  - Store Books-isolated import policy in `books_import_settings` (or extension fields in `books_naming_config` / `books_settings`): `multi_format_policy: Literal["import_best_format_only", "import_all_allowed_formats"] = "import_best_format_only"`.
  - **Validation Pipeline (`BooksService.import_completed_download`)**:
    1. Discover all candidate book files in download path via `BooksImportStrategy.classify_file()`, explicitly rejecting executables, junk/sidecars (`.opf`, `.nfo`, `.jpg`, `.png`, `.txt` clutter when eBook present), and audiobook audio files (`.m4b`, `.mp3`, `.m4a`, `.flac`, `.opus`).
    2. Check Omnibus/Box Set status from parsed grab/folder title: if tagged as Omnibus/Box Set and target Book is NOT flagged as an omnibus/collection (`is_omnibus`), block auto-import with `OMNIBUS_BUNDLE` warning for Manual Import.
    3. Run `probe_ebook_file()` strictly read-only on each candidate file via `asyncio.to_thread()`. If structural validation fails (`is_valid == False`), block auto-import with `CORRUPT_FILE` warning.
    4. Cross-check embedded metadata (Q5 & Q3):
       - If embedded language is present and NOT in Author's Book Metadata Profile `allowed_languages`, block auto-import with `LANGUAGE_MISMATCH` warning.
       - If embedded ISBN is present and contradicts all known ISBNs of the target Book (when Book has known ISBNs) OR embedded title/author clearly contradicts the target Book (normalized token similarity below threshold with zero author/title overlap), block auto-import with `METADATA_MISMATCH` warning.
       - If embedded metadata is absent (untagged PDF/CBZ/scan), proceed cleanly (Q5).
       - In Manual Import (`POST /api/v1/books/manual-import`), allow authorized users to pass `override_validation: bool = False`, optional `edition_id` switch, and target `book_id`; overrides are recorded in Books History with expected vs. probed details.
    5. Select files per `multi_format_policy` (Q2):
       - **`import_best_format_only` (default)**: Pick the single highest-ranked allowed format per the Book's Quality Profile; on upgrade, atomically stage the new file and move ALL prior tracked `BookFile` rows for that Book to the Books recycle bin.
       - **`import_all_allowed_formats`**: Deduplicate by format (keeping the best candidate per distinct allowed format), import all distinct allowed formats, and on upgrade replace ONLY existing tracked `BookFile` rows of the same format (moving replaced same-format files to recycle bin) while preserving distinct allowed formats on disk.
    6. Cutoff evaluation (`Wanted -> Cutoff Unmet` & `UpgradeCutoffSpecification`): Always evaluate a Book's current quality against the **highest-ranked owned `BookFile`** for that Book (Q2).
- **Rationale**: Cleanly implements Q2, Q3, and Q5 with deterministic, non-destructive hardlink/atomic-move semantics (Principle VI) and zero sidecar writes (Principle II).

## 5. Book Metadata Profiles & Re-Evaluation (`Q4`)

- **Decision**:
  - Dedicated table `books_metadata_profiles` seeded strictly when `books` is enabled with two starter profiles:
    - `Standard English` (`is_default=True`, `allowed_languages=["en"]`, `min_pages=30`, `skip_missing_isbn=False`, `skip_summaries=True`, `skip_box_sets=False`)
    - `All Editions` (`is_default=False`, `allowed_languages=[]` meaning any language, `min_pages=0`, `skip_missing_isbn=False`, `skip_summaries=False`, `skip_box_sets=False`)
  - Summary/study-guide filter detects keywords (`summary of`, `study guide`, `cliff notes`, `sparknotes`, `workbook for`, `analysis of`, `companion guide`, `trivia`) and `page_count < min_pages` (when `page_count` is known and `min_pages > 0`).
  - **Re-evaluation on Profile Change/Edit (Q4)**: Whenever an Author's `metadata_profile_id` changes OR a `BookMetadataProfile` is edited, immediately iterate over all **unowned** Books (`file_count == 0`) belonging to affected Authors:
    - Re-evaluate each book's qualifying editions against the updated profile.
    - Monitor newly qualifying unowned books (honoring author policy where applicable) and unmonitor newly excluded unowned books.
    - If a book's `selected_edition_id` no longer qualifies, automatically switch `selected_edition_id` to the highest-completeness qualifying edition (if one exists).
    - Leave all already-owned books (`file_count > 0`) completely untouched.
- **Rationale**: Directly mirrors Music's proven Q3 pattern while addressing eBook-specific edition language and study-guide noise.

## 6. Naming Templates, Flat Drop-In Mode & Two-Step Read-Only Library Scanner

- **Decision**:
  - **Books Naming Engine (`media/books/naming.py`)**:
    - Supports both hierarchical (`{Author Name}/{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})` + `{Book Title} - {Author Name}`) AND flat drop-in layouts (`flat_folder_mode` or empty `book_folder_format` / `author_folder_format`, e.g., placing `{Book Title} - {Author Name}.{Format}` directly into the Books Root Folder for Calibre auto-add / Kavita / Komga).
    - Supports all FR-009 tokens: `{Author Name}`, `{Author SortName}`, `{Book Title}`, `{Book Series}`, `{Book SeriesPosition}`, `{Release Year}`, `{Edition}`, `{ISBN}`, `{Format}`, `{Language}`, plus clean-title variants and optional conditional blocks that collapse empty series/position/edition segments without dangling separators or double slashes.
    - Sanitizes illegal filesystem characters safely and enforces Principle II forbidden-sidecar guardrails (`metadata.opf`, `.nfo`, `.json`, `.jpg`, `.jpeg`, `.png`, `.webp`).
  - **Two-Step Read-Only Library Scanner (`media/books/scanner.py`)**:
    - Step 1 (`POST /api/v1/books/library-import/scan`): Recursively discovers `.epub`, `.kepub`, `.azw3`, `.mobi`, `.pdf`, `.cbz`, `.cbr`, `.djvu`, `.fb2` files inside a Books Root Folder (intentionally excluding `.txt`/`.rtf` from recursive directory scans to prevent false positives on stray `README.txt` or license files, while keeping `.txt`/`.rtf` supported in the release parser and single-file download importer), runs `probe_ebook_file()` strictly read-only via `asyncio.to_thread()`, parses fallback Author/Series/Title/Year from folder/filename structure when embedded metadata is missing, queries the priority Book Metadata Provider (ISBN first, then Author + Title), and returns a preview without writing to disk or database. Unmatched files are explicitly flagged with `match_status="unmatched"`.
    - Step 2 (`POST /api/v1/books/library-import/commit`): Registers confirmed Author/Series/Book/Edition/BookFile rows (and supports explicit opt-in `allow_local_unmatched=True` to register cleanly tagged unmatched books as local metadata-derived records with `local_only=True` skipped by automated online refresh until linked), leaving every file untouched at its original path on disk until explicit Organize/Rename is requested.
  - **Periodic Books Disk Sync (`books_disk_sync`)**: Background job registered ONLY when `books` is enabled, scanning tracked `BookFile` paths in `asyncio.to_thread()` and pruning orphaned rows whose files vanished externally.
- **Rationale**: Matches established patterns from `007-media-audiobooks` and `009-media-music`, guaranteeing zero surprises and non-destructive onboarding.
