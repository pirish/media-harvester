# Research & Architectural Decisions: Audiobooks Media Module (`007-media-audiobooks`)

**Date**: 2026-12-02 | **Spec**: [spec.md](spec.md)

## R-01: Read-Only Audio Header, Duration & Chapter Inspection

- **Decision**: Add `mutagen>=1.47,<2` as a pure-Python runtime dependency in `pyproject.toml` and implement `src/media_harvester/media/audiobooks/audioinfo.py` (`AudioInspector`) that opens audio files strictly read-only (`mutagen.File(path, easy=False)` / `mutagen.mp4.MP4(path)` without ever invoking `.save()`), executed inside `asyncio.to_thread(...)`. For MP4/M4B chapter detection, inspect both Nero `chpl` chapters (`mp4.chapters`) and QuickTime chapter track atoms, with an optional read-only `ffprobe -v quiet -print_format json -show_chapters -show_format` fallback via `asyncio.create_subprocess_exec` when `ffprobe` is installed on the host and Mutagen reports 0 Nero chapters.
- **Rationale**:
  - Satisfies **Constitution Principle II** (zero audio-tag mutation, zero sidecar creation) and **Principle VII** (blocking binary I/O bounded off the asyncio event loop).
  - Handles all target audiobook formats (`.m4b`, `.m4a`, `.mp3`, `.flac`, `.opus`, `.aac`, `.ogg`) natively in pure Python even in minimal containers without `ffprobe`, while still detecting QuickTime text-track chapters (`chap`/`trak`) whenever `ffprobe` is present.
  - Also extracts read-only embedded tag hints (`album`, `artist`, `albumartist`, `composer`/narrator, `date`, `title`) used exclusively as in-memory matching signals for the Library Import Scanner—never written back to files.
  - Corrupt files raise a typed `AudioProbeError` that transitions auto-import to `manual_import_required` with an actionable diagnostic warning instead of crashing the worker.
- **Alternatives Considered**:
  - *`ffprobe`-only*: Rejected because minimal container images or developer environments may omit `ffmpeg`/`ffprobe`, breaking core duration validation for `.mp3`/`.m4b` imports.
  - *Custom binary parsers for MP3/FLAC/OGG/OPUS/MP4*: Rejected due to high maintenance cost and edge cases (VBR Xing/LAME headers, ID3v2 unsynchronization, Ogg granule positions) that `mutagen` already handles battle-tested.

## R-02: Zero-Key Audiobook Metadata Provider (Audnexus + Audible Public Catalog + OpenLibrary Fallback)

- **Decision**: Implement `AudnexusMetadataProviderPlugin(MetadataProviderPlugin[AudnexusConfig])` in `src/media_harvester/media/audiobooks/metadata_provider.py`, registered conditionally via `AudiobooksMediaModule.get_builtin_plugins()` (never imported when `audiobooks` is disabled).
  - **Configuration (`AudnexusConfig`)**: `audnexus_base_url` (default `https://api.audnex.us`), `audible_region` (`us`, `uk`, `ca`, `de`, `au`, `fr`, `it`, `es`, `jp`, `in`; default `us`), `openlibrary_base_url` (default `https://openlibrary.org`), `enable_openlibrary_fallback` (default `True`), `cache_ttl_hours` (default `24`). Zero required API keys.
  - **Search & Enrichment Pipeline (Clarification Q5)**:
    1. If query matches ASIN pattern (`^B[0-9A-Z]{9}$` or `^[0-9]{10}$`), call Audnexus `GET /books/{asin}?region={region}` directly.
    2. Otherwise, query Audible's zero-key public catalog search (`GET https://api.audible.{tld}/1.0/catalog/products?keywords=...&response_groups=contributors,media,product_desc,product_attrs,series,rating&num_results=15`) and enrich top matched ASINs via Audnexus `GET /books/{asin}?region={region}` (bounded concurrency, cached locally in `audiobooks_metadata_cache`). For author searches, also support Audnexus `GET /authors?name=...&region={region}`.
    3. If Audible or Audnexus fails, times out, hits rate limits, or returns zero matches (and fallback is enabled), automatically query OpenLibrary (`GET /search.json?q=...`) and synthesize normalized `MetadataSearchResult` entries while recording a non-fatal degradation notice for `AudiobooksHealthCheck`.
  - **Artwork Caching**: Cover artwork for added/refreshed authors and audiobooks is cached strictly inside `<data_dir>/media_cover/audiobooks/<sha256>.<ext>` (Constitution Principle II) and served via `/api/v1/audiobooks/artwork/{kind}/{entity_id}` with `Cache-Control: public, max-age=86400`; unadded Add search previews pass external image URLs with UI placeholder fallback.
- **Rationale**: Combines Audible's rich free-text title/author/narrator catalog search with Audnexus's structured narrator, series, runtime, abridgment, and author metadata, while preserving resilience via OpenLibrary and zero-key UX. All HTTP calls execute through `PluginExecutionGuard` (timeouts, rate limits, circuit breaker) and support injected `httpx.AsyncBaseTransport` for deterministic mocked-HTTP contract and integration tests.
- **Alternatives Considered**:
  - *Audnexus-only*: Rejected because Audnexus has no free-text book title/narrator search endpoint (only ASIN and author name).
  - *OpenLibrary-only*: Rejected because OpenLibrary rarely includes audiobook narrators, ASINs, abridgment status, or runtime minutes needed for duration validation.

## R-03: Cohesive Multi-File Atomic Import, Natural Ordering, Duration Validation & Upgrade Replacement

- **Decision**: Add a clean, domain-agnostic extension hook `ImportPipelineService.register_domain_importer(media_type, handler)` in `src/media_harvester/core/importing/service.py` so cohesive multi-file asset domains (starting with `audiobooks`) can run domain-level validation and atomic file-set transfers while reusing `SafeFileTransferEngine`, `NamingTemplateEngine`, `ImportSettings`, `TrackedLibraryFile`, `MediaHistoryEvent`, and `DownloadOrchestrationService`.
  - **Natural Numeric & Disc+Track Sorting**: Implement `natural_sort_audio_paths(paths, root)` in `src/media_harvester/media/audiobooks/ordering.py` that tokenizes relative directory segments and filenames into `(disc_index, numeric_or_alpha_tuple)` so `CD01/Track 01.mp3` < `CD01/Track 02.mp3` < `CD01/Track 10.mp3` < `CD02/Track 01.mp3` and `2.mp3` < `10.mp3`.
  - **Flattened Multi-File Naming (Clarification Q2)**: Single-file audiobooks use `NamingConfig.file_format` (default `{Book Title}`); multi-file audiobooks use `AudiobooksPreferences.multi_file_format` (default `{Book Title} - Part {PartNumber:00}`) with automatic zero-padding width `max(template_width, len(str(total_parts)))` so 100+ part books widen cleanly to `001`..`120`. Also fix a pre-existing bug in `core/importing/naming.py` where `{Token:00}` matched `0(\d+)d?` with `width=0` before the all-zeros check.
  - **Duration Validation & Auditable Manual Override (Clarification Q4)**: Compare aggregated probed duration (`total_duration_seconds`) against selected edition's `duration_minutes * 60`. If `expected_seconds > 0` and `tolerance_percent > 0` and `abs(probed - expected) / expected * 100 > tolerance_percent`, abort before transferring any files, set download status to `manual_import_required` with warning `"Duration Mismatch / Possibly Abridged or Incomplete (probed Xm vs expected Ym, deviation Z% > T%)"`, and expose `POST /api/v1/audiobooks/manual-import` accepting `override_duration_mismatch: bool` and optional `edition_id` switch—recording `duration_override: {expected_seconds, probed_seconds, deviation_percent, tolerance_percent}` in `MediaHistoryEvent.details_json`. When expected duration is missing (`None` or `<= 0`), log an informational note and allow import.
  - **Atomic Folder Upgrade Replacement**: When upgrading an existing `AudiobookAsset` (e.g., 20-file `.mp3` → 1-file `.m4b`, or 1-file `.m4b` → 20-file `.mp3`), transfer the new file set into a staging directory under the destination root (or sibling temporary names), move ALL prior files in `existing_asset.files_manifest_json` atomically to the recycle bin (or safe delete if recycle bin is disabled), move staged files into their final paths, prune empty leftover directories, replace `TrackedLibraryFile` + `AudiobookAsset` rows in one DB transaction, and record an `upgraded` `MediaHistoryEvent`. On failure during staging, roll back staged files without touching the existing library asset.
  - **Non-Audio Filtering**: Non-audio download clutter (`.jpg`, `.png`, `.nfo`, `.txt`, `.cue`, `.opf`, `.json`, `.epub`, `.pdf`) is ignored during classification and NEVER copied into the library folder.
- **Rationale**: Eliminates hybrid half-MP3/half-M4B folders on upgrade, prevents silently importing abridged or truncated rips, and leaves Movies and Core single-file import paths completely untouched.
- **Alternatives Considered**:
  - *Handling multi-file upgrades inside `ImportPipelineService` loop*: Rejected because the loop currently processes one `TrackedLibraryFile` at a time and cannot perform whole-set duration aggregation or all-or-nothing file-set replacement without leaking audiobook semantics into core.

## R-04: Audiobooks Release Parser, `mb_per_hour` Quality Sizing & Starter Profiles

- **Decision**:
  - Extend `SizingMode` in `src/media_harvester/core/decisions/models.py` to `Literal["mb_per_minute", "mb_per_hour", "total_mb"]`, updating `SizeBoundsSpecification` (`core/decisions/specifications.py`) and `DecisionEngine._ranking_key` (`core/decisions/engine.py`) to compute `hours = (context.duration_minutes or qdef.fallback_runtime_minutes) / 60.0` when `sizing_mode == "mb_per_hour"`.
  - Update `STARTER_QUALITY_DEFINITIONS["audiobooks"]` and `STARTER_QUALITY_PROFILES["audiobooks"]` in `src/media_harvester/core/decisions/defaults.py` (seeded strictly when `audiobooks` is enabled):
    - **10 Quality Tiers (`mb_per_hour`, fallback 600 min = 10h, preserving Feature 005 backward-compatible IDs `m4b_hq` and `flac_audiobook`)**: `mp3_64` (rank 10), `ogg_vorbis` (rank 15), `mp3_128` (rank 20), `aac_m4a` (rank 25), `mp3_192` (rank 30), `opus` (rank 35), `mp3_320` (rank 40), `m4b_hq` (title `"M4B"`, rank 50), `m4b_chaptered` (title `"M4B-Chaptered"`, rank 60), `flac_audiobook` (title `"FLAC-Lossless"`, rank 70).
    - **4 Starter Quality Profiles**: `M4B Preferred` (default, cutoff `m4b_chaptered`, prefers `m4b_chaptered` → `m4b_hq` → `mp3_320` → `opus` → `aac_m4a` → `mp3_192` → `mp3_128`), `MP3/M4B Standard` (cutoff `m4b_hq`), `High Quality / Lossless` (cutoff `flac_audiobook`), `Any Audiobook` (all 10 tiers).
  - Implement `AudiobooksMediaParser(MediaParser)` in `src/media_harvester/media/audiobooks/parser.py`:
    - **Strict Non-Audiobook Rejection**: Immediately marks releases with eBook-only indicators (`EPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `KFX`, `FB2`, `DJVU`, `eBook`, `Retail eBook`) as `quality_id="rejected_ebook"` (excluded from all allowed profiles → 100% rejection) unless explicit multi-format audiobook markers are present (`M4B`, `Audiobook`, `Unabridged`, `Narrated by`), and rejects pure music indicators (`Vinyl`, `24bit-96kHz`, `WEB-FLAC` album single/EP/discography cues without audiobook markers) as `quality_id="rejected_music"`.
    - Extracts normalized title, author, narrator hints (`Read by ...`, `Narrated by ...`, `(Narrator)`), series & sequence (`Book 1`, `#02`, `Series 03`), year, ASIN (`B0...`), audio format, bitrate tier (`64kbps`/`128kbps`/`192kbps`/`320kbps`/`Lossless`), chaptered indicator (`Chaptered`, `Chapters`, `M4B`), abridged vs. unabridged flag, language, and release group—storing structured fields in `ParsedReleaseInfo.extra_tokens` and `edition` so Custom Formats (e.g., narrator match, chaptered M4B, unabridged) score cleanly.
- **Rationale**: Directly fulfills `FR-003`, `FR-004`, and `SC-001` (`>= 96%` accuracy on `>= 120` golden audiobook release names, `100%` eBook rejection) while keeping all quality tiers/profiles strictly isolated to `audiobooks`.

## R-05: Two-Step Read-Only Library Import Scanner & Book Boundary Grouping

- **Decision**: Implement `AudiobooksLibraryScanner` in `src/media_harvester/media/audiobooks/scanner.py` supporting:
  1. `POST /api/v1/audiobooks/import-scan` (read-only preview): walks the requested `AudiobooksRootFolder`, ignores already-tracked paths and non-audio files, and groups discovered audio files into candidate Audiobook entries using **Clarification Q3** boundary rules:
     - Identify all directories containing audio files (`.m4b`, `.m4a`, `.mp3`, `.flac`, `.opus`, `.aac`, `.ogg`).
     - If sibling subdirectories match disc/part patterns (`^(?:cd|disc|disk|part|pt|vol(?:ume)?)\s*\d+$`, case-insensitive) under a common parent book folder, collapse them upward into one cohesive multi-disc Audiobook candidate ordered naturally.
     - If a single leaf directory contains multiple `.m4b` files with distinct cleaned title stems (not matching `Part 01`/`Part 02` or `Disc 1`/`Disc 2` patterns), preview each `.m4b` as its own standalone Audiobook candidate.
     - Otherwise, treat the entire leaf directory as one Audiobook candidate with aggregated `total_duration_seconds`, `total_size_bytes`, `file_count`, `avg_bitrate_kbps`, `has_chapters`, `chapter_count`, and read-only embedded tag hints (`album`, `artist`, `composer`).
     - Propose metadata matches (via `AudnexusMetadataProviderPlugin` with folder/filename + read-only tag hints), confidence score (`high`, `medium`, `low`), and warnings without mutating disk or database.
  2. `POST /api/v1/audiobooks/import-commit`: commits user-selected items (honoring per-item metadata overrides and batch defaults `quality_profile_id`, `monitored`, `monitor_mode`) to `audiobook_authors`, `audiobooks`, `audiobook_editions`, `audiobook_assets`, and `tracked_library_files` while leaving all audio files untouched on disk until Organize/Rename is explicitly requested.
- **Rationale**: Mirrors Feature 006's proven non-destructive 2-step scanner UX while accurately handling real-world Audiobookshelf/Plex folder trees (`Author/Series/Book/Part 01.mp3`, `Author/Book/CD01/01.mp3`, and flat `Author/Book1.m4b` + `Author/Book2.m4b`).

## R-06: Independent Alembic Branch & Domain Persistence Schema

- **Decision**: Place all Audiobooks SQLAlchemy 2.x async ORM models in `src/media_harvester/media/audiobooks/db_models.py` and an independent Alembic migration branch at `src/media_harvester/media/audiobooks/migrations/audiobooks_0001_initial.py` (`revision = "audiobooks_0001_initial"`, `down_revision = None`, `branch_labels = ("audiobooks",)`), exposed exclusively via `AudiobooksMediaModule.get_migrations_path()`.
  - Tables: `audiobooks_root_folders`, `audiobook_authors`, `audiobooks`, `audiobook_editions`, `audiobook_assets`, `audiobooks_metadata_cache`, `audiobooks_preferences`.
  - Runs cleanly on both SQLite (WAL mode) and PostgreSQL 16+ via the dormant-head-preserving multi-branch migration engine already verified in Feature 006.
  - Zero cross-domain foreign keys; strictly zero tables created when `audiobooks` is disabled.
- **Rationale**: Enforces Constitution Principle III (composable instance isolation) and Principle VII (dual SQLite/PostgreSQL backend compatibility).

## R-07: Lazy-Loaded Violet-Accented React/TypeScript Audiobooks Workspace

- **Decision**: Replace the placeholder `frontend/src/workspaces/audiobooks/index.tsx` with a full lazy-loaded violet-accented (`#8b5cf6`) Audiobooks workspace composed of modular sub-views:
  - `AudiobooksLibraryView.tsx` (Author, Audiobook Grid, and Table views with filters for status, monitored, format, narrator, series, quality profile, root folder, tags, sorting, and atomic Bulk Edit / Bulk Delete with explicit opt-in file move/delete checkboxes)
  - `AuthorDetailView.tsx` (Author overview, monitor policy toggle `none`/`future`/`all`, author's books & series grouped cleanly)
  - `AudiobookDetailView.tsx` (Cover art served via local cached artwork endpoint, narrator/runtime/abridgment badges, Edition selector table, chapter & ordered file-set manifest inspector, Interactive Search with format/bitrate/chapter/abridgment/CF badges & Grab/Force Grab, History, Edit, Refresh Metadata, Organize/Rename preview & apply, Safe Delete)
  - `SeriesView.tsx` (Aggregated series cards/rows ordered by `series_position`, owned vs. missing progress bars, narrator credits, total listening hours owned)
  - `AddAudiobookView.tsx` (Search by Title, Author, Narrator, or ASIN; preview cover, author, narrator, runtime, abridgment, series; select Edition, Root Folder, Quality Profile, Monitor Mode `Selected Book Only`/`All Books`/`Future Releases Only`/`None`, Search on Add)
  - `CalendarView.tsx` (Month/Week/Agenda views showing upcoming audiobook release dates with cover, title, author, narrator, expected runtime, status color badges, plus Copy `.ics` Feed URL helper)
  - `WantedView.tsx` (Missing & Cutoff Unmet tabs with Search Selected and Search All)
  - `LibraryImportView.tsx` (2-step preview-and-confirm read-only existing library scanner showing grouped file counts, aggregated durations, chapter flags, match overrides, and batch import defaults)
  - `AudiobooksSettingsView.tsx` (Isolated Audiobooks settings tabs: Media Management with multiple Root Folders, folder/single-file/multi-file naming templates + live preview, duration tolerance %; Quality Profiles & Custom Formats; Quality Definitions in MB/hour; Indexers; Download Clients; Audnexus/OpenLibrary Metadata Provider)
  - Plus dedicated Queue/Activity (with Manual Import modal supporting `Override Duration Mismatch` + optional Edition switch), History, and Blocklist views scoped strictly to `media_type="audiobooks"`.
- **Rationale**: Satisfies Constitution Principle IV and `FR-012` while keeping the entire Audiobooks UI code-split in its own lazy Vite chunk (`dist/assets/audiobooks-*.js`), unloaded when `audiobooks` is disabled.

## R-08: Background Jobs, Health Checks & RBAC Enforcement

- **Decision**:
  - Hook `audiobooks_service.process_rss_candidates(...)` into the existing per-enabled-domain `audiobooks.rss_sync` task callback in `core/app.py` (mirroring `movies_service.process_rss_candidates(...)` so there is no duplicate task registration), and register 2 additional Audiobooks-only scheduled tasks strictly when `audiobooks` is enabled: `audiobooks.metadata_refresh` (every 24h, honoring author `monitor_new_books` policy) and `audiobooks.disk_sync` (every 6h, verifying tracked `files_manifest` integrity read-only).
  - Register `AudiobooksHealthCheck` strictly when `audiobooks` is enabled: checks accessible Audiobooks root folders, configured metadata provider reachability/fallback state, optional `ffprobe` availability (informational notice only), and enabled audiobook indexers/download clients.
  - Enforce RBAC consistently with Feature 006: `readonly` (GET browsing, previews, calendar), `audiobooks`-scoped `curator` & `admin` (add/edit/delete authors & books, edition selection, search/grab, manual import/override, scan/commit, organize/rename, bulk actions), `admin`-only (root folders CRUD, preferences/duration tolerance updates, metadata provider config). Read-only `.ics` calendar feed uses `get_calendar_principal` (accepting `?apikey=` with mandatory log redaction).
- **Rationale**: Complete operational parity with Movies (`006`) and strict Constitution Principles III, V, VI, VII compliance.
