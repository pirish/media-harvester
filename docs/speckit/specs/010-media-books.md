# Feature Specification: Books (eBooks) Media Module (Readarr eBook Parity)

**Feature Branch**: `010-media-books`  
**Milestone**: M3 — Reading Media  
**Status**: Ready for `/speckit.specify`  
**Dependencies**: `001`, `002`, `003`, `004`, `005`

---

## Overview

Deliver the dedicated **Books (eBooks)** module (`media_type="books"`) tailored specifically to digital books and reading libraries—strictly distinct from Audiobooks (`007`) so eBook formats, naming, root folders, quality profiles, and UI remain crisp and uncluttered. Models **Author -> Book -> Edition (ISBN/ASIN/Language) & Series**, integrates pluggable open book metadata providers (zero-key OpenLibrary + optional Hardcover/Google Books), validates actual eBook file metadata **read-only** (EPUB/AZW3/MOBI/PDF/CBZ), and organizes clean folders/files for downstream reading servers (Calibre, Kavita, Komga, Calibre-Web) without writing sidecar metadata or touching external databases.

---

## User Scenarios & Testing

### User Story 1 — Search, Add & Monitor Authors, Books & Series in Dedicated Books UI (Priority: P1)
As an eBook Reader, I want a dedicated Books workspace where I can search by Author, Book Title, or ISBN, inspect book covers, series position (e.g., *Book #2 of 5*), language, and editions, and choose whether to monitor a single book, an entire series, or an author's future releases.

**Independent Test**: Boot with `books` enabled, search an author and an ISBN via mocked OpenLibrary/Hardcover metadata plugin, add an author monitoring a specific book series with Quality Profile `eBook Preferred (EPUB > AZW3 > PDF)`, and verify series ordering and cover display in the Books UI.

**Acceptance Scenarios**:
1. **Given** a user searches by ISBN (`978-0441172719`), book title, or author name in the Books UI, **When** metadata returns matches, **Then** results display cover art (cached internally for UI), author, publication year, series name & position, and ISBN/edition info.
2. **Given** a user adds an author with monitoring policy (`All Books`, `Future Books`, `Specific Book Only`, `Series Books`, `None`), **Then** Books creates the Author, Books, Series links, and Edition records with exact requested monitoring flags.
3. **Given** an Author Detail view, **When** opened, **Then** books can be viewed grouped by **Series (ordered by book number)** or **Chronological Publication Date**, with clear edition/language badges and format status.

---

### User Story 2 — Search, Grab & Read-Only Metadata-Verified eBook Import (Priority: P1)
As an eBook Reader, I want Media Harvester to search Torrent and Usenet indexers (e.g., book categories `7020`/`7000`) for missing books, evaluate eBook format quality (`EPUB`, `AZW3`, `MOBI`, `KEPUB`, `PDF`, `CBZ/CBR`), verify downloaded eBook metadata **read-only** (embedded OPF/ISBN/title/author), and organize files cleanly into `{Author}/{Series}/{01} - {Book Title} ({Year})/{Book Title} - {Author}.epub` (or flat drop-in folder for downstream book managers).

**Independent Test**: Trigger automatic search for a missing book across mocked Torznab/Newznab indexers, grab an `.epub` candidate, simulate download completion with a real fixture `.epub` containing valid OPF metadata, and verify read-only metadata verification, clean file import, and zero sidecar or Calibre-DB mutations.

**Acceptance Scenarios**:
1. **Given** a monitored missing book, **When** search runs, **Then** indexers are queried with author + title (and ISBN if supported by indexer caps), and candidates are parsed for eBook format (`EPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `TXT`, `RTF`), language, and retail/scan indicators.
2. **Given** a completed download containing `Dune.epub` (or a folder containing `.epub` + `.mobi`), **When** the Books Importer runs, **Then** it inspects embedded eBook metadata read-only (EPUB OPF title/author/ISBN/language), selects the highest-ranked format per the Book's Quality Profile, validates it is not a corrupt/empty archive, and hardlinks/moves the eBook file(s) to the formatted Books root folder without generating `metadata.opf` or `cover.jpg` sidecars.
3. **Given** a book's Quality Profile prefers `EPUB` over `PDF` (`cutoff=EPUB`) and the user currently holds a `PDF`, **When** an `EPUB` release is discovered, **Then** Media Harvester automatically upgrades the book and preserves the old `PDF` in recycle bin if configured.

---

### User Story 3 — Dedicated Books Settings & Existing eBook Library Scan (Priority: P2)
As a User with an existing eBook directory, I want isolated Books settings (eBook quality profiles, language preferences, Books root folders, Books naming templates, Books download client categories) and a Library Scanner that reads embedded eBook metadata read-only to import existing files cleanly.

**Independent Test**: Scan a fixture eBook directory containing `.epub`, `.azw3`, and `.pdf` files, verify read-only metadata extraction and matching, and verify zero files are created or modified on disk during scan.

**Acceptance Scenarios**:
1. **Given** an existing directory of eBooks, **When** Library Import Scan runs, **Then** embedded ISBN/Title/Author tags are extracted read-only to propose matches cleanly without overwriting original files or writing sidecar files.

---

### User Story 4 — Books Calendar, Series Tracking & Language Filtering (Priority: P2)
As a Reader following favorite authors, I want a Books Release Calendar for upcoming book publications and strict language filtering so non-English editions (or editions outside my preferred language) are never mistakenly grabbed.

**Independent Test**: Configure preferred language `English`, feed candidates in English, German, and Spanish for the same book title, and verify Decision Engine approves English and rejects non-matching languages with clear rejection reasons.

**Acceptance Scenarios**:
1. **Given** a Books Quality/Language setting configured for `English`, **When** a Spanish release (`[Spanish]`, `ES`, or non-English edition metadata) appears in search results, **Then** it is automatically rejected with reason `"Language Spanish not allowed by Books profile"`.

---

## Edge Cases

- **Multi-format bundles in a single download**: Many book releases bundle `.epub`, `.mobi`, `.azw3`, and `.pdf` in one folder; importer supports configurable policy (`import_best_format_only` vs `import_all_allowed_formats`).
- **Anthologies / Omnibus / Box Sets**: Recognized via parser (`Omnibus`, `Box Set`, `Books 1-3`, `Complete Series`) so they are not erroneously imported as Book #1 alone; flagged for Manual Import or matched to Omnibus edition if present.
- **Corrupt / Malicious PDFs or ZIPs**: Basic structural validation verifies `.epub` is a valid ZIP with `mimetype` + `META-INF/container.xml` and `.pdf` begins with `%PDF-` header before import.
- **Strict Books vs. Audiobooks separation**: Books parser explicitly rejects audiobook-tagged releases (`Audiobook`, `Unabridged`, `M4B`, `MP3`, `Narrated by`) so Books instances never accidentally grab audio files (and vice versa in `007`).

---

## Requirements

### Functional Requirements
- **FR-001**: System MUST implement `BooksMediaModule` (`media_type="books"`) mounted under `/api/v1/books/*` and UI workspace `/books/*`, completely dormant when `books` is not enabled.
- **FR-002**: System MUST ship built-in pluggable **Book Metadata Providers** (at minimum zero-key **OpenLibrary**, plus optional **Hardcover** or **Google Books** plugin) supporting search by title, author, and ISBN-10/ISBN-13, series metadata, editions, and cover images (cached internally for UI display only).
- **FR-003**: System MUST ship a **Books Release Parser** recognizing eBook formats (`EPUB`, `KEPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `DJVU`, `FB2`), retail vs. scan tags, language codes, ISBNs, and explicitly rejecting audiobook formats.
- **FR-004**: System MUST seed Books-specific Quality Definitions and starter Quality Profiles (`eBook Preferred`, `Kindle Preferred`, `Comics/Graphic Novels`, `Any eBook`).
- **FR-005**: System MUST inspect embedded metadata of downloaded/scanned eBook files **read-only** (EPUB OPF XML, PDF info dict, MOBI/AZW3 headers) to verify title, author, ISBN, and format integrity prior to import.
- **FR-006**: System MUST support Books Naming Templates with tokens (`{Author Name}`, `{Author SortName}`, `{Book Title}`, `{Book Series}`, `{Book SeriesPosition}`, `{Release Year}`, `{Edition}`, `{ISBN}`, `{Format}`, `{Language}`) and MUST NOT write `metadata.opf`/`cover.jpg` sidecar files or mutate Calibre databases.
- **FR-007**: System MUST provide a dedicated Books UI: Author Library, Book/Shelf Grid, Author Detail (grouped by Series & Publication Date), Book Detail (editions, files, interactive search), Add Author/Book/ISBN, Books Calendar, Wanted (Missing & Cutoff Unmet), Books Queue, Books History, Books Blocklist, and isolated Books Settings.

### Key Entities
- **Author**: `id`, `external_ids_json`, `name`, `sort_name`, `bio`, `monitored`, `quality_profile_id`, `metadata_profile_id`, `root_folder_id`, `folder_path`, `tags`.
- **BookSeries**: `id`, `external_id`, `title`, `description`.
- **Book**: `id`, `author_id`, `series_id`, `series_position`, `title`, `release_date`, `monitored`, `selected_edition_id`.
- **BookEdition**: `id`, `book_id`, `isbn10`, `isbn13`, `asin`, `title`, `language`, `publisher`, `page_count`, `format_type`.
- **BookFile**: `id`, `book_id`, `edition_id`, `relative_path`, `size_bytes`, `format` (`epub`, `azw3`, `mobi`, `pdf`, `cbz`, `cbr`), `quality`, `embedded_metadata_json`, `imported_at`.

---

## Success Criteria

- **SC-001**: Books Release Parser achieves >= 96% accuracy on a 120+ item golden corpus and achieves 100% rejection of Audiobook-only releases (`M4B`, `MP3 Audiobook`).
- **SC-002**: End-to-end automated test passes in dedicated `HARVESTER_ENABLED_MEDIA_TYPES=books` mode: Add Book via OpenLibrary mock -> Search Torznab/Newznab -> Grab to mock qBittorrent/SABnzbd -> Verify EPUB OPF metadata read-only -> Hardlink/Move import with zero sidecar files written.
- **SC-003**: Language filter blocks wrong-language editions with explicit rejection reasons in Interactive Search.

---

## Out of Scope
- Audiobooks (strictly separated into `007-media-audiobooks`).
- Calibre Content Server / `calibredb` database writing, `.opf`/cover sidecar writing, DRM removal, or format conversion (strictly owned by downstream reading applications).
- Built-in eBook reader UI (handled by Kavita, Komga, Calibre-Web, KOReader).

---

## Technical Plan Hints (For `/speckit.plan`)

- **eBook Inspection**: Parse EPUB (`zipfile` + `defusedxml` on `META-INF/container.xml` and `.opf` — strictly read-only, zero heavy native deps), PDF (`pypdf` metadata reader), and MOBI/AZW3 header parser inside `asyncio.to_thread()`.
- **Metadata Deduplication**: OpenLibrary can contain duplicate works/editions; normalize ISBN-13/ISBN-10 and prefer editions with complete language, cover, and publisher fields in a configurable `BookMetadataProfile` (e.g., min pages, allowed languages, skip summaries/study guides).
