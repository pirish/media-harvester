# Phase 1 Data Model: Books (eBooks) Media Module (`010-media-books`)

**Date**: 2026-12-02
**Branch**: `010-media-books`
**Migration Revision**: `books_0001_initial` (`src/media_harvester/media/books/migrations/books_0001_initial.py`, branch label `books`)

All 8 tables below are prefixed `books_*` and created **strictly** when `books` is listed in `HARVESTER_ENABLED_MEDIA_TYPES` (Constitution Principle III). Dual-backend compatible across SQLite (WAL mode) and PostgreSQL 16+.

---

## Entity-Relationship Overview

```mermaid
erDiagram
    books_root_folders ||--o{ books_authors : "stores"
    books_metadata_profiles ||--o{ books_authors : "filters"
    books_authors ||--o{ books_books : "wrote"
    books_series ||--o{ books_books : "orders"
    books_books ||--o{ books_editions : "has_editions"
    books_books ||--o{ books_files : "owns_files"
    books_editions ||--o{ books_files : "matched_edition"
```

---

## Tables & Columns

### 1. `books_root_folders`
Dedicated root directories registered exclusively for Books storage (isolated from Movies/TV/Audiobooks/Music).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `path` | `String(1024)` | NOT NULL, UNIQUE | Normalized absolute directory path |
| `label` | `String(128)` | NOT NULL | Human-friendly label |
| `is_default` | `Boolean` | NOT NULL, default `False` | Default root folder on Add |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 2. `books_metadata_profiles`
Books-isolated metadata rules controlling allowed languages, minimum page count, and summary/study-guide filtering (`FR-003`, `Q4`).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `name` | `String(128)` | NOT NULL, UNIQUE | e.g., `Standard English`, `All Editions` |
| `is_default` | `Boolean` | NOT NULL, default `False` | Seeded default (`Standard English`) |
| `allowed_languages_json` | `Text` | NOT NULL, default `'["en"]'` | JSON list of ISO-639-1 codes (`[]` = all languages) |
| `min_pages` | `Integer` | NOT NULL, default `30` | Minimum edition page count (`0` = no minimum) |
| `skip_missing_isbn` | `Boolean` | NOT NULL, default `False` | Ignore editions lacking ISBN-10/ISBN-13 |
| `skip_summaries` | `Boolean` | NOT NULL, default `True` | Filter study guides, summaries, workbooks |
| `skip_box_sets` | `Boolean` | NOT NULL, default `False` | Filter omnibus/box-set works from auto-monitoring |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 3. `books_naming_config`
Singleton (per-domain) Books naming & import behavior settings (`FR-008`, `FR-009`, `Q2`).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | Singleton key `"books"` |
| `rename_books` | `Boolean` | NOT NULL, default `True` | Enable naming formatting on import |
| `flat_folder_mode` | `Boolean` | NOT NULL, default `False` | Place files directly in root folder (Calibre/Kavita drop-in) |
| `author_folder_format` | `String(512)` | NOT NULL | Default `"{Author Name}"` |
| `book_folder_format` | `String(512)` | NOT NULL | Default `"{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})"` |
| `book_file_format` | `String(512)` | NOT NULL | Default `"{Book Title} - {Author Name}"` |
| `illegal_char_replacement` | `String(16)` | NOT NULL, default `"-"` | Filesystem-safe sanitizer |
| `multi_format_policy` | `String(32)` | NOT NULL, default `"import_best_format_only"` | `"import_best_format_only"` \| `"import_all_allowed_formats"` (`Q2`) |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 4. `books_authors`
Tracked book authors (`Author` entity).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `external_ids_json` | `Text` | NOT NULL, default `'{}'` | JSON map: `openlibrary`, `hardcover`, `googlebooks` |
| `primary_provider` | `String(64)` | NOT NULL, default `"openlibrary"` | Source provider (`"local"` for unmatched opt-in) |
| `local_only` | `Boolean` | NOT NULL, default `False` | Skipped by automated online refresh until linked |
| `name` | `String(256)` | NOT NULL, INDEX | Display author name (e.g., `Frank Herbert`) |
| `sort_name` | `String(256)` | NOT NULL, INDEX | Sort key (e.g., `Herbert, Frank`) |
| `bio` | `Text` | NOT NULL, default `""` | Author biography |
| `cover_cache_key` | `String(128)` | NULLABLE | Internal `<data_dir>/cache/books/covers/` key (never in user library) |
| `monitored` | `Boolean` | NOT NULL, default `True` | Author-level monitoring |
| `monitor_policy` | `String(32)` | NOT NULL, default `"all_books"` | `all_books` \| `future_books` \| `specific_book` \| `series_books` \| `none` |
| `quality_profile_id` | `String(64)` | NOT NULL | References core `decision_quality_profiles.profile_id` (`media_type='books'`) |
| `metadata_profile_id` | `String(36)` | FK -> `books_metadata_profiles.id`, NOT NULL | Author's Book Metadata Profile |
| `root_folder_id` | `String(36)` | FK -> `books_root_folders.id`, NOT NULL | Assigned Books Root Folder |
| `folder_path` | `String(1024)` | NOT NULL | Computed target folder inside root folder |
| `tags_json` | `Text` | NOT NULL, default `'[]'` | JSON list of string tags |
| `last_refreshed_at` | `DateTime(tz)` | NULLABLE | Last metadata refresh timestamp |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 5. `books_series`
Book Series entity linking ordered multi-book sequences.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `author_id` | `String(36)` | FK -> `books_authors.id` ON DELETE CASCADE, INDEX | Primary author |
| `external_id` | `String(128)` | NULLABLE, INDEX | Provider series identifier |
| `title` | `String(256)` | NOT NULL, INDEX | Series name (e.g., `Dune Chronicles`) |
| `description` | `Text` | NOT NULL, default `""` | Series overview |
| `monitored` | `Boolean` | NOT NULL, default `True` | Series-level monitor toggle |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 6. `books_books`
Individual literary works (`Book` entity).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `author_id` | `String(36)` | FK -> `books_authors.id` ON DELETE CASCADE, NOT NULL, INDEX | Owning author |
| `series_id` | `String(36)` | FK -> `books_series.id` ON DELETE SET NULL, NULLABLE, INDEX | Optional series membership |
| `series_position` | `String(32)` | NULLABLE | Display position (`"1"`, `"1.5"`, `"2"`) |
| `series_position_num` | `Float` | NULLABLE, INDEX | Numeric sort order (`1.0`, `1.5`, `2.0`) |
| `external_ids_json` | `Text` | NOT NULL, default `'{}'` | JSON map: `openlibrary`, `hardcover`, `googlebooks` |
| `local_only` | `Boolean` | NOT NULL, default `False` | Opt-in local metadata-derived record |
| `title` | `String(512)` | NOT NULL, INDEX | Book title |
| `sort_title` | `String(512)` | NOT NULL | Normalized sort title |
| `overview` | `Text` | NOT NULL, default `""` | Synopsis |
| `release_date` | `Date` | NULLABLE, INDEX | Publication date (used by Calendar & Chronological view) |
| `release_year` | `Integer` | NULLABLE | Publication year |
| `is_omnibus` | `Boolean` | NOT NULL, default `False` | True when work itself is an omnibus/box-set edition |
| `cover_cache_key` | `String(128)` | NULLABLE | Internal UI cover cache key |
| `monitored` | `Boolean` | NOT NULL, default `True`, INDEX | Book-level monitor toggle |
| `selected_edition_id` | `String(36)` | NULLABLE | Active `books_editions.id` chosen by user/deduplicator |
| `tags_json` | `Text` | NOT NULL, default `'[]'` | Optional book-level tags |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |
| `updated_at` | `DateTime(tz)` | NOT NULL | UTC |

### 7. `books_editions`
Published editions of a Book (`BookEdition` entity), deduplicated by normalized ISBN-13 / ASIN.

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `book_id` | `String(36)` | FK -> `books_books.id` ON DELETE CASCADE, NOT NULL, INDEX | Parent book |
| `external_id` | `String(128)` | NULLABLE | Provider edition identifier |
| `isbn10` | `String(16)` | NULLABLE, INDEX | Normalized 10-char ISBN |
| `isbn13` | `String(16)` | NULLABLE, INDEX | Normalized 13-digit ISBN |
| `asin` | `String(16)` | NULLABLE, INDEX | Amazon ASIN |
| `title` | `String(512)` | NOT NULL | Edition title / subtitle |
| `edition_notes` | `String(256)` | NOT NULL, default `""` | e.g., `Deluxe Edition`, `2nd Revised` |
| `language` | `String(32)` | NOT NULL, default `"en"`, INDEX | Normalized ISO-639-1 code (`en`, `es`, `de`, `fr`, ...) |
| `publisher` | `String(256)` | NOT NULL, default `""` | Publisher name |
| `page_count` | `Integer` | NULLABLE | Page count (`>= 0`) |
| `publication_date` | `Date` | NULLABLE | Edition publication date |
| `format_type` | `String(64)` | NOT NULL, default `"ebook"` | `ebook` \| `hardcover` \| `paperback` \| `comic` \| `unknown` |
| `cover_cache_key` | `String(128)` | NULLABLE | Internal UI cover cache key |
| `completeness_score` | `Integer` | NOT NULL, default `0` | Deterministic score for best-edition selection |
| `created_at` | `DateTime(tz)` | NOT NULL | UTC |

### 8. `books_files`
Tracked digital book files residing in a Books Root Folder (`BookFile` entity).

| Column | Type | Constraints | Notes |
|---|---|---|---|
| `id` | `String(36)` | PK | UUIDv4 |
| `book_id` | `String(36)` | FK -> `books_books.id` ON DELETE CASCADE, NOT NULL, INDEX | Parent book |
| `edition_id` | `String(36)` | FK -> `books_editions.id` ON DELETE SET NULL, NULLABLE | Matched edition |
| `root_folder_id` | `String(36)` | FK -> `books_root_folders.id`, NOT NULL | Root folder holding file |
| `relative_path` | `String(1024)` | NOT NULL, UNIQUE (with `root_folder_id`) | Path relative to `root_folder.path` |
| `size_bytes` | `BigInteger` | NOT NULL | File size on disk |
| `format` | `String(16)` | NOT NULL, INDEX | `epub`, `kepub`, `azw3`, `mobi`, `pdf`, `cbz`, `cbr`, `djvu`, `fb2`, `txt`, `rtf` |
| `quality_id` | `String(64)` | NOT NULL | Canonical Books quality ID (`epub`, `pdf`, `cbz`, ...) |
| `quality_title` | `String(64)` | NOT NULL | Display quality title |
| `release_group` | `String(128)` | NULLABLE | Parsed release group if available |
| `embedded_metadata_json` | `Text` | NOT NULL, default `'{}'` | Read-only inspected snapshot (`title`, `author`, `isbn`, `language`, `page_count`, `valid`) |
| `imported_at` | `DateTime(tz)` | NOT NULL | UTC timestamp |

---

## Key Validation Rules & State Transitions

1. **Book Ownership & Status Derivation**:
   - `unreleased`: `release_date > today` and `file_count == 0`
   - `downloading`: active tracked download in `core/downloads` referencing `book_id`
   - `owned`: `file_count > 0` (cutoff evaluated against **highest-ranked** `BookFile.quality_id` per `Q2`)
   - `missing`: `monitored == True`, `file_count == 0`, and (`release_date is None` or `release_date <= today`)
   - `unmonitored`: `monitored == False` and `file_count == 0`
2. **Multi-Format Cardinality (`Q2`)**:
   - Under `import_best_format_only`: at most 1 active `BookFile` per `book_id`; upgrades stage the new file and move all existing `BookFile` files for that `book_id` to the Books recycle bin atomically.
   - Under `import_all_allowed_formats`: multiple `BookFile` rows with distinct `format` values may coexist per `book_id`; upgrades replace only existing `BookFile` rows matching the incoming `format`.
3. **Profile Re-Evaluation (`Q4`)**:
   - Changing `Author.metadata_profile_id` or editing a `BookMetadataProfile` updates ONLY books with `file_count == 0`, re-evaluating monitoring and `selected_edition_id` without touching any book with `file_count > 0`.
4. **Non-Destructive Deletion (`FR-012`)**:
   - Deleting an Author or Book with `delete_files=False` (default) removes DB rows only and leaves all disk files completely untouched. `delete_files=True` removes tracked files through the configured Books recycle bin.
5. **Primary Series Cardinality (v1)**:
   - Each `BookRow` links to at most one primary `BookSeriesRow` (`books_books.series_id`, `1:N` series-to-books) ordered by `series_position_num`, keeping Author Detail series grouping and `{Book Series}/{Book SeriesPosition}` naming deterministic without duplicate folder ambiguity.
