# Phase 0 Research: Movies Media Module (`006-media-movies`)

**Date**: 2026-12-01  
**Spec**: [spec.md](spec.md)

---

## R-001: Domain-Isolated Database Migrations for Movies (Constitution Principle III)

- **Decision**: Place Movies domain tables in an independent Alembic migration branch located at `src/media_harvester/media/movies/migrations/movies_0001_initial.py` (`branch_labels = ("movies",)`, `down_revision = None`) exposed via `MoviesMediaModule.get_migrations_path()`, while keeping Movies ORM classes in `src/media_harvester/media/movies/db_models.py` (inheriting from `core.db.base.Base`).
- **Rationale**: `core/db/migrate.py` already merges `module_registry.migration_paths()` into Alembic's `version_locations` and runs `command.upgrade(alembic_cfg, "heads")`. When `movies` is NOT in `HARVESTER_ENABLED_MEDIA_TYPES`, `MoviesMediaModule` is never imported, its migration path is never added, and zero Movies tables (`movies_root_folders`, `movie_collections`, `movies`, `movie_files`, `movie_import_exclusions`, `movies_metadata_cache`) are created in SQLite or PostgreSQL — achieving 100% database-level compliance with Principle III.
- **Alternatives considered**:
  - Adding Movies tables to core `0006_*.py`: Rejected because disabled Movies instances would still execute Movies DDL and create unused domain tables, violating Principle III ("Disabled media types MUST NOT ... run domain migrations").
  - Separate SQLite database file per domain: Rejected because PostgreSQL fleet deployments share a single schema/database per instance and Alembic already supports multi-head branch migrations cleanly.

---

## R-002: Built-In TMDB Metadata Provider Plugin (`core.metadata.tmdb`)

- **Decision**: Implement `TmdbMetadataProviderPlugin(MetadataProviderPlugin[TmdbConfig])` in `src/media_harvester/media/movies/tmdb.py` and register it **conditionally** only when `"movies"` is in `config.enabled_media_types_tuple` (via `MoviesMediaModule` / `core/app.py`, never unconditionally imported in `core/plugins/builtins.py`). It dogfoods `MetadataProviderPlugin` (Feature `002`), declares a Pydantic v2 `TmdbConfig` schema (`api_key: SecretStr` / `read_access_token: SecretStr`, `language: str = "en-US"`, `region: str = "US"`, `include_adult: bool = False`, `cache_ttl_hours: int = 24`, `base_url: str = "https://api.themoviedb.org/3"`, `image_base_url: str = "https://image.tmdb.org/t/p"`), uses `ctx.http_client` with `PluginExecutionGuard` timeout/circuit-breaker protection, and supports:
  - `search(config, ctx, query, media_type="movies")` -> TMDB `/search/movie` (and direct `imdb:tt...` / `tmdb:123` lookup via `/find/{id}` or `/movie/{id}`)
  - `get_by_id(config, ctx, external_id, media_type="movies")` -> TMDB `/movie/{id}?append_to_response=release_dates,alternative_titles,external_ids,credits` (extracting cinema/theatrical type `3`, digital type `4`, physical type `5` dates, certification for configured region, IMDB ID, alternate/original titles, collection reference, poster/backdrop paths)
  - `get_collection(config, ctx, collection_id)` -> TMDB `/collection/{id}` returning overview, artwork, and ordered `parts`
  - `test_connection(config, ctx)` -> TMDB `/configuration` health probe
- **Rationale**: Reusing `MetadataProviderPlugin`, `PluginInstanceService` (secret encryption + masking), and `PluginExecutionGuard` guarantees Principle V compliance and automatically renders the TMDB configuration form in Movies Settings without hardcoded frontend credential forms. Supporting both TMDB v3 `api_key` query param and v4 Bearer `read_access_token` matches real-world TMDB developer setups.
- **Alternatives considered**:
  - Adding a third-party `tmdbv3api` / `tmdbsimple` dependency: Rejected because those libraries are synchronous (`requests`-based), lack strict mypy typing, and bypass our `httpx.AsyncClient` + `PluginExecutionGuard` + mock transport contract testing harness.

---

## R-003: Purpose-Built Movies Release Parser & Golden Corpus (`SC-001`)

- **Decision**: Build a deterministic, zero-external-dependency, pure-Python `MoviesMediaParser` in `src/media_harvester/media/movies/parser.py` implementing the Feature `005` `MediaParser` protocol and backed by a JSON golden fixture suite (`tests/fixtures/movies_parser_golden.json`) containing **160+ real-world movie release titles**.
- **Rationale**:
  - `guessit` adds ~50+ transitive dependencies, slow cold-start regex compilation, and inconsistent *arr quality tier mapping (`WEBDL` vs `WEBRip`, `Remux`, `CAM`/`TS`/`WP`, `IMAX`/`Director's Cut`, anime movie dual-audio/group quirks).
  - A dedicated rule-ordered tokenizer/regex parser tuned to Radarr/TRaSH conventions gives sub-millisecond deterministic parsing (`<0.2ms/release`), 100% strict `mypy` typing, exact quality IDs matching `STARTER_QUALITY_DEFINITIONS["movies"]`, and complete extraction of:
    - Normalized title & release year (avoiding confusion with `2001`, `1917`, `2049`, `1080p`, `2160p`, `x264`, `x265`)
    - Embedded `{imdb-tt...}` / `[imdb-tt...]` / `{tmdb-...}` / `[tmdbid-...]` tags
    - Full video quality tier (`cam`, `telesync`, `workprint`, `telecine`, `dvd`, `sdtv`, `webrip_480p`, `webdl_480p`, `hdtv_720p`, `webrip_720p`, `webdl_720p`, `bluray_720p`, `hdtv_1080p`, `webrip_1080p`, `webdl_1080p`, `bluray_1080p`, `remux_1080p`, `webrip_2160p`, `webdl_2160p`, `bluray_2160p`, `remux_2160p`)
    - Video codec (`x264`, `x265`, `AV1`, `VC-1`, `MPEG2`, `XviD`), audio codec (`TrueHD Atmos`, `DTS-HD MA`, `DTS-X`, `EAC3`, `AC3`, `AAC`, `FLAC`, `Opus`) & channels (`7.1`, `5.1`, `2.0`)
    - Dynamic range (`DV HDR10+`, `DV HDR10`, `DV`, `HDR10+`, `HDR10`, `HDR`, `HLG`, `SDR`)
    - Edition tags (`Director's Cut`, `Extended`, `IMAX`, `Unrated`, `Remastered`, `Theatrical`, `Criterion`, `Special Edition`, `Final Cut`, `Ultimate Edition`, `Open Matte`, `Collectors Edition`)
    - Flags: `is_3d`, `is_hardcoded_subs`, `is_proper`, `is_repack`, `multi_part` (`CD1`/`CD2`/`Part 1`), languages, and release group (handling trailing `-GROUP`, `[Group]` anime fansub prefixes, and ignoring codec/quality tokens mistakenly parsed as groups).
- **Alternatives considered**:
  - Wrapping `guessit`: Rejected due to heavy dependency footprint, untyped API, and brittle overrides needed for *arr edition/HDR/Remux/CAM semantics.

---

## R-004: Read-Only Video Technical Metadata Probing (`FR-007`)

- **Decision**: Implement `VideoMediaInfoProber` in `src/media_harvester/media/movies/mediainfo.py` invoking `ffprobe -v quiet -print_format json -show_format -show_streams <path>` via `asyncio.to_thread` bounded by an `asyncio.Semaphore(4)` and a 15-second subprocess timeout. When `ffprobe` is unavailable on `PATH` (or returns non-zero on synthetic/empty files in unit tests), return a structured `VideoMediaInfoDTO(probe_status="unavailable" | "failed", ...)` without raising or blocking import, and surface a warning via `MoviesHealthCheck` when `ffprobe` is missing.
- **Rationale**:
  - `ffprobe` is already present in standard Linux/Docker media images (and verified at `/usr/sbin/ffprobe` on this host), requires zero extra Python packages or C-library bindings (`libmediainfo`), is strictly read-only (Constitution Principle II), and yields complete JSON for resolution (`width`/`height`), video codec, HDR/transfer characteristics (`smpte2084` -> `HDR10`, `arib-std-b67` -> `HLG`, `DOVI` side data -> `DV`), audio codec, channel layout (`5.1`/`7.1`/`2.0`), audio/subtitle ISO languages, and duration/runtime.
  - Injecting an optional `probe_fn` makes unit and integration tests deterministic and instantaneous.
- **Alternatives considered**:
  - `pymediainfo`: Requires `libmediainfo.so` native library (absent on host), adds an external dependency, and offers no advantage over `ffprobe` JSON output.

---

## R-005: Extending `ImportPipelineService` with Domain Import Context & Post-Import Hooks

- **Decision**: Add two lightweight, media-type-keyed extension hooks on `ImportPipelineService` (`core/importing/service.py`):
  1. `register_import_context_resolver(media_type, resolver)`: Called prior to path formatting and transfer during automated `handle_completed_download` (and optionally manual import when `media_item_id` is supplied). Returns a `DomainImportContext` with optional `root_folder: Path`, canonical `title`, `year`, `extra_tokens` (e.g., `ImdbId`, `TmdbId`, `Movie CleanTitle`, probed `MediaInfo VideoCodec`, `MediaInfo AudioCodec`, `MediaInfo AudioChannels`, `MediaInfo VideoDynamicRange`), and `companion_files: list[CompanionFileSpec]` (for Movies companion subtitles `.srt`/`.ass`/`.sub`/`.idx` preserving `.en.srt` / `.en.forced.srt` / `.es.sdh.ass` suffixes).
  2. `register_post_import_listener(media_type, listener)`: Invoked after `TrackedLibraryFile` and `MediaHistoryEvent` commit so `MoviesService` creates/replaces the `MovieFile` row (storing probed `media_info_json` and imported companion subtitle paths) and transitions `Movie.status` to `downloaded` or `upgraded`.
- **Rationale**: Keeps Feature `005`'s `ImportPipelineService` and `SafeFileTransferEngine` 100% domain-agnostic while giving Movies (and future domains `007`–`010`) full control over multi-root-folder resolution, probed technical naming tokens, companion subtitle transfer through the exact same hardlink/move engine, and domain entity status updates.
- **Alternatives considered**:
  - Duplicating file transfer logic inside `MoviesService`: Rejected because it violates DRY and risks diverging from Feature `005`'s hardlink/recycle-bin/disk-space safety guarantees.

---

## R-006: Minimum Availability Calculation & Post-Cinema Fallback (Clarification Q2)

- **Decision**: Implement pure function `compute_movie_availability(movie, *, today, release_delay_days=90)` in `src/media_harvester/media/movies/availability.py`:
  - `announced` -> always available (`True`).
  - `in_cinemas` -> available if `in_cinemas_at <= today`, OR `digital_release_at <= today`, OR `physical_release_at <= today`, OR (`tmdb_status == "Released"` and `year < today.year`).
  - `released` -> available if `digital_release_at <= today` OR `physical_release_at <= today`; if both are `None`, available if (`in_cinemas_at is not None` and `in_cinemas_at + timedelta(days=release_delay_days) <= today`) OR (`in_cinemas_at is None` and `tmdb_status == "Released"` and `year is not None` and `year < today.year`).
  - Store `release_delay_days` (default `90`) in Movies scoped settings (`movies:availability.release_delay_days`).
- **Rationale**: Matches Clarification Q2 exactly, is 100% deterministic and unit-testable across boundary dates, and prevents both premature CAM grabs during theatrical runs and stuck catalog movies lacking explicit digital/physical dates.

---

## R-007: iCalendar (`.ics`) Feed Generation & Query API-Key Auth with Log Redaction (Clarification Q3)

- **Decision**:
  - Generate RFC 5545 compliant `text/calendar; charset=utf-8` output directly in a small, zero-dependency helper `src/media_harvester/media/movies/calendar.py` (proper CRLF `\r\n` line endings, RFC 5545 text escaping, `VEVENT` entries per movie milestone: cinema, digital, physical, with stable `UID` and `CATEGORIES`/`STATUS`).
  - Add a dedicated FastAPI dependency `get_calendar_principal` used **exclusively** on `GET /api/v1/movies/calendar.ics` that accepts `apikey` query parameter (in addition to `X-Api-Key` header and session auth) and enforces read access to `movies`.
  - Update HTTP request access logging middleware in `core/app.py` (and `core/logging.py`) to redact `apikey=<value>` query parameters from logged request URLs/paths so no secret ever appears in structured logs.
- **Rationale**: Zero new external dependencies, strict least-privilege scoping (query `apikey` accepted ONLY on the read-only `.ics` feed), and airtight secret redaction per Constitution Technical & Operational Standards.

---

## R-008: Local Artwork Caching Under `<data_dir>/media_cover/movies/` (Clarification Q5)

- **Decision**:
  - Store downloaded TMDB posters and backdrops strictly under `<data_dir>/media_cover/movies/{movies|collections}/{tmdb_id}/{poster|backdrop}.jpg` (never inside any user library root folder — Constitution Principle II).
  - Download/refresh lazily in `MoviesArtworkCache` when a movie or collection is added or refreshed (bounded async download via `ctx.http_client`, gracefully tolerating offline/mocked environments without failing the add/refresh).
  - Serve cached artwork via `GET /api/v1/movies/media-cover/{entity_type}/{tmdb_id}/{kind}` with `Cache-Control: public, max-age=86400`, path traversal protection, and `404` when absent; Add Movie search results return direct TMDB image URLs (with clean SVG placeholder fallback in React UI).
- **Rationale**: Satisfies Clarification Q5 and Principle II while ensuring instant library poster grid loads and zero disk bloat from unadded searches.

---

## R-009: Movies Frontend Workspace Architecture (`FR-011`)

- **Decision**: Expand `frontend/src/workspaces/movies/index.tsx` into a full, dedicated, lazy-loaded Movies workspace (`frontend/src/workspaces/movies/`) with distinct amber (`#f59e0b`) branding and Movies-native navigation tabs:
  - **Library** (Poster Grid, Table, Overview views; filter by status, monitored, quality profile, root folder, tag; sort; multi-select **Bulk Edit** toolbar & modal with opt-in "Move files" checkbox on Root Folder change)
  - **Movie Detail** (cached poster/backdrop hero, metadata summary, technical MediaInfo card, **Interactive Search** tab with Movies candidate table + Grab / Force Manual Grab, Files & Organize/Rename preview/apply, History, Edit, Refresh Metadata, Safe Delete modal with opt-in delete-files & exclusion checkboxes)
  - **Add Movie** (TMDB/IMDB search bar, poster previews with offline fallback, in-library badge, Add modal with Root Folder, Quality Profile, Minimum Availability, Monitored, Search on Add, Tags)
  - **Collections** (collection cards with owned/missing counts, monitor toggle, defaults editor, and "Add Missing Movies" action)
  - **Wanted** (sub-tabs: **Missing** and **Cutoff Unmet** with checkboxes, **Search Selected**, and **Search All**)
  - **Calendar** (Month / Week / Agenda toggle, color-coded cinema/digital/physical milestones, and copyable/downloadable iCalendar `.ics` feed URL)
  - **Activity** (Movies Queue, Movies History, Movies Blocklist — reusing shared Feature `003`–`005` panels scoped to `movies`)
  - **Settings** (isolated Movies Settings sub-tabs: Media Management [Movies Root Folders + Naming Templates + Companion Subtitles + Import Settings], Profiles [Quality Profiles & Custom Formats & Release Profiles], Quality Definitions [MB/min], Indexers, Download Clients, Metadata Provider [TMDB dynamic plugin form + availability delay], and Library Import Scanner [2-step preview & confirm])
- **Rationale**: Delivers full Radarr-parity Movies UX inside the lazy-loaded `movies` chunk so disabled-Movies deployments ship zero Movies UI code to the browser (Constitution Principles III & IV).
