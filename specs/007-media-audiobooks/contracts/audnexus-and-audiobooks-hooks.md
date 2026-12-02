# Internal & Plugin Contracts: Audiobooks Media Module (`007-media-audiobooks`)

**Branch**: `007-media-audiobooks` | **Date**: 2026-12-02

---

## 1. Built-In Metadata Provider Plugin (`AudnexusMetadataProviderPlugin`)

- **Plugin ID**: `builtin.metadata.audnexus`
- **Category**: `"metadata"`
- **API Version**: `1` (`PLUGIN_API_VERSION`)
- **Exposure**: Returned strictly by `AudiobooksMediaModule.get_builtin_plugins()` (never imported or registered when `audiobooks` is disabled — Constitution Principle III).
- **Declarative Config Schema (`AudnexusConfig(PluginConfigSchema)`)**:
  - `audnexus_base_url: str = "https://api.audnex.us"`
  - `audible_region: Literal["us", "uk", "ca", "de", "au", "fr", "it", "es", "jp", "in"] = "us"`
  - `audible_base_url: str = ""` (optional override; defaults to `https://api.audible.{tld}` derived from `audible_region`)
  - `openlibrary_base_url: str = "https://openlibrary.org"`
  - `enable_openlibrary_fallback: bool = True`
  - `cache_ttl_hours: int = Field(default=24, ge=1, le=720)`
  - Zero mandatory API keys (`SecretStr` not needed unless future optional keys are added).
- **Contract Methods (`MetadataProviderPlugin[AudnexusConfig]`)**:
  - `test_connection(config, ctx) -> ConnectionTestResult`: Lightweight probe against Audnexus (falling back to OpenLibrary health check when fallback is enabled), reporting latency and active region.
  - `search(config, ctx, query, media_type) -> list[MetadataSearchResult]`:
    - ASIN pattern (`^B[0-9A-Z]{9}$` or 10-char ISBN/ASIN): direct `GET {audnexus_base_url}/books/{asin}?region={region}`.
    - Free-text title/author/narrator: `GET {audible_base}/1.0/catalog/products?keywords={query}&num_results=15&response_groups=contributors,media,product_desc,product_attrs,series,rating` → enrich top matched ASINs via Audnexus `/books/{asin}?region={region}`.
    - Fallback: on HTTP/network error, timeout, rate limit, or empty result (when `enable_openlibrary_fallback=True`), query `GET {openlibrary_base_url}/search.json?q={query}&limit=15`.
  - `get_by_id(config, ctx, external_id, media_type) -> dict[str, Any] | None`:
    - Prefix dispatch: `"author:{asin}"` → Audnexus `/authors/{asin}?region={region}`; `"ol:{work_key}"` → OpenLibrary `{work_key}.json`; raw ASIN → Audnexus `/books/{asin}?region={region}`.
  - `search_authors(config, ctx, name) -> list[dict[str, Any]]`: Audnexus `GET /authors?name={name}&region={region}` with OpenLibrary `/search/authors.json?q={name}` fallback.
- **Fault Isolation**: Every external call executes through `PluginExecutionGuard.execute(...)` (no open SQLite write transactions held across plugin calls!).

---

## 2. Core Pipeline Extension Hook (`ImportPipelineService.register_domain_importer`)

To support cohesive multi-file audio set imports, read-only aggregated duration validation, and atomic all-or-nothing upgrade replacements cleanly without leaking audiobook semantics into core:

```python
DomainCompletedDownloadImporter = Callable[
    [TrackedDownloadDTO],
    Awaitable[ImportResultDTO],
]
```

- `ImportPipelineService.register_domain_importer(media_type: MediaType, handler: DomainCompletedDownloadImporter) -> None`
- In `ImportPipelineService.handle_completed_download(tracked)`:
  - If `tracked.media_type` has a registered domain importer, delegate directly to that handler (which uses `ImportPipelineService`'s `SafeFileTransferEngine`, `NamingTemplateEngine`, `ImportSettings`, `record_history_event`, `_set_download_blocked_status`, `DownloadOrchestrationService`, and `EventBus`!).
  - Movies and all other domains continue using the existing core single-file pipeline unchanged.

---

## 3. Core Decision Engine Sizing Extension (`mb_per_hour`)

- `SizingMode = Literal["mb_per_minute", "mb_per_hour", "total_mb"]` in `src/media_harvester/core/decisions/models.py`.
- `SizeBoundsSpecification` (`core/decisions/specifications.py`) and `DecisionEngine._ranking_key` (`core/decisions/engine.py`):
  - When `qdef.sizing_mode == "mb_per_hour"`, `runtime = context.duration_minutes or qdef.fallback_runtime_minutes`; `multiplier = runtime / 60.0` (hours).
  - Starter Audiobooks `QualityDefSeed` rows in `core/decisions/defaults.py` use `"mb_per_hour"` with `fallback_runtime_minutes=600.0` (10 hours).
- `NamingTemplateEngine._format_token_value` (`core/importing/naming.py`):
  - Fix all-zeros padding check (`{PartNumber:00}`, `{PartNumber:000}`) to evaluate **before** `0(\d+)d?` regex so `{PartNumber:00}` formats width 2 (`01`..`99`) rather than width 0.

---

## 4. Read-Only Audio & Chapter Inspector (`AudioInspector`)

- Located at `src/media_harvester/media/audiobooks/audioinfo.py`.
- **Strictly Read-Only Invariant (Constitution Principle II)**:
  - Opens audio files via `mutagen.File(path, easy=False)` / `mutagen.mp4.MP4(path)` inside `asyncio.to_thread(...)`; NEVER opens files in write mode, NEVER calls `.save()`, NEVER writes sidecars.
  - Optional `ffprobe` read-only fallback (`ffprobe -v quiet -print_format json -show_chapters -show_format -- <path>`) via `asyncio.create_subprocess_exec` ONLY when `path.suffix.lower() in (".m4b", ".m4a")` and Mutagen detects 0 Nero `chpl` chapters, with bounded timeout (`5.0s`).
  - Returns `AudioFileProbe(path, format, codec, duration_seconds, bitrate_kbps, sample_rate_hz, channels, size_bytes, has_chapters, chapter_count, tag_hints)` and `AudioSetProbe(files, format, codec, total_size_bytes, total_duration_seconds, avg_bitrate_kbps, file_count, has_chapters, chapter_count, tag_hints)`.

---

## 5. Audiobooks Release Parser (`AudiobooksMediaParser`) & Strategy (`AudiobooksImportStrategy`)

- **`AudiobooksMediaParser(MediaParser)`** (`src/media_harvester/media/audiobooks/parser.py`):
  - Recognizes formats (`M4B`, `M4A`, `MP3`, `FLAC`, `OPUS`, `AAC`, `OGG`), bitrates (`64kbps`, `128kbps`, `192kbps`, `320kbps`, `Lossless`), chaptered flags (`Chaptered`, `Chapters`), abridgment (`Unabridged`, `Abridged`), narrator hints (`Read by ...`, `Narrated by ...`), series/book numbers, years, ASINs, and release groups.
  - Maps to canonical Audiobooks `quality_id`s (preserving Feature 005 backward-compatible IDs `m4b_hq` and `flac_audiobook`): `mp3_64`, `ogg_vorbis`, `mp3_128`, `aac_m4a`, `mp3_192`, `opus`, `mp3_320`, `m4b_hq` (`"M4B"`), `m4b_chaptered` (`"M4B-Chaptered"`), `flac_audiobook` (`"FLAC-Lossless"`).
  - **Custom Format Trait Mapping** (enabling existing `CustomFormatConditionType` evaluators without core enum changes):
    - `parsed.edition`: normalized abridgment & chapter traits (e.g. `"Unabridged Chaptered"`, `"Unabridged"`, `"Abridged"`, `"Full Cast Unabridged"`) so `edition` conditions match unabridged/abridged/chaptered/full-cast rules.
    - `parsed.codec`: primary audio format/codec (`"M4B"`, `"MP3"`, `"FLAC"`, `"OPUS"`, `"AAC"`, `"OGG"`) so `codec` conditions match format preferences.
    - `parsed.quality_modifier`: normalized bitrate tier (`"64kbps"`, `"128kbps"`, `"192kbps"`, `"320kbps"`, `"Lossless"`).
    - `parsed.extra_tokens`: structured keys `Narrator`, `Author`, `Series`, `SeriesPosition`, `ASIN`, `Abridged`, `Chaptered`, `Format`, while `release_title` regex conditions match narrator names and raw release markers directly.
  - Explicitly assigns `quality_id = "rejected_ebook"` (100% rejected by all profiles) for eBook-only releases (`EPUB`, `AZW3`, `MOBI`, `PDF`, `CBZ`, `CBR`, `KFX`, `FB2`, `DJVU`, `eBook`) and `quality_id = "rejected_music"` for clearly non-audiobook music albums (`Vinyl`, `WEB-FLAC` singles/EPs/discographies without audiobook markers).
  - `matches_target(...)` matches by ASIN first, then normalized book title + author overlap, rejecting mismatched editions when unmistakable.
- **`AudiobooksImportStrategy(ImportStrategy)`** (`src/media_harvester/media/audiobooks/strategy.py`):
  - Classifies valid audio extensions (`.m4b`, `.m4a`, `.mp3`, `.flac`, `.opus`, `.aac`, `.ogg`) as `"media"`, archives (`.zip`, `.rar`, `.7z`) as `"archive"`, executables as `"suspicious"`, and explicitly classifies all non-audio clutter (`.jpg`, `.png`, `.nfo`, `.txt`, `.cue`, `.opf`, `.json`, `.epub`, `.pdf`) as `"ignored"` so non-audio files are NEVER copied to user library folders.
  - Builds full Audiobooks naming tokens: `Author Name`, `Book Title`, `Series`, `Series Position`, `Release Year`, `Narrator`, `ASIN`, `PartNumber` (with auto-widened zero padding for 100+ parts), `Format`, `Quality Title`, `Release Group`.

---

## 6. RBAC Access Matrix

| Endpoint Group | `readonly` | `curator` (`audiobooks` scope) | `admin` |
|---|---|---|---|
| `GET` lookup, authors, library, detail, series, wanted, calendar, artwork, rename-preview, root-folders, preferences | Allowed | Allowed | Allowed |
| `GET /calendar.ics` (with session, `X-Api-Key`, or redacted `?apikey=`) | Allowed | Allowed | Allowed |
| `POST/PUT/DELETE` authors, library, edition select, refresh, search, interactive-search, grab, bulk-edit, bulk-delete, rename, import-scan, import-commit, manual-import | Denied (`403`) | Allowed | Allowed |
| `POST/DELETE /root-folders`, `PUT /preferences`, Audiobooks Metadata Provider plugin config | Denied (`403`) | Denied (`403`) | Allowed |
